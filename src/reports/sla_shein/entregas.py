"""Consulta das bipagens — assinatura, SHEIN, estação inferior.

O dia inteiro não devolve a grade. Cada fatia é a maior janela que ainda
cabe em 200 mil. O export fica na Central e pode levar até 3 horas: a
primeira fatia é só pedida, os outros relatórios seguem, e no fim a mesma
URL abre a Central e baixa o horário gravado. A linha da Central fica
gravada no pendente. Reiniciar relê essa linha e baixa. Se a Central
abrir e a linha não estiver lá, consulta de novo a fatia gravada e exporta.
Processando por 30 minutos conta como travado: o mesmo filtro é consultado
de novo. Se a linha concluir e o arquivo ainda não foi baixado, baixa e segue.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from datetime import date, datetime, time as hora, timedelta
from pathlib import Path
from typing import Any

from src.reports.base import BaseReport, ReiniciarSessao
from src.reports.sla_clientes.campos import CampoNaoEncontrado
from src.reports.sla_shein.colunas import (
    ABA_ENTREGAS,
    COLUNAS_ENTREGAS,
    LIMITE_GRID_BIPAGEM,
    PERTO_DO_TETO_BIPAGEM,
)
from src.reports.sla_shein.comum import (
    backup_fora_da_janela,
    bruto_do_dia,
    dias_para_baixar,
    dias_pedidos,
    modelo,
    religar_sessao,
    salvar_checkpoint,
    salvar_execucao,
)
from src.reports.sla_shein.navegador import TelaShein, fim_apos_estouro
from src.reports.sla_shein.plano import PREFIXO_ENTREGAS, arquivo_local, pasta_local
from src.reports.sla_shein.transformar import gravar_modelo, validar_dia

URL = (
    "https://jmsbr.jtjms-br.com/app/operatingPlatformIndex/scanQueryConstantlyNew"
    "?title=Consulta%20das%20bipagens%20%28tempo%20real%29&moduleCode=&fineUrl="
)


def _arquivo_pendente(data_dir: Path) -> Path:
    return pasta_local(data_dir, PREFIXO_ENTREGAS) / "pendente.json"


def bipagens_aguardando(data_dir: Path, dia: date) -> bool:
    """Sem o xlsx fechado do dia, o atalho espera. Não falha o depósito.

    A primeira passada só pede uma fatia e sai. Os dias 06 e 07, por exemplo,
    ainda não têm arquivo nem fatias.json quando o SharePoint roda. Isso não
    é relatório faltando: Gestão e Handover seguem, e as bipagens entram
    quando o dia fechar.
    """
    return not arquivo_local(data_dir, PREFIXO_ENTREGAS, dia).is_file()


class SlaSheinEntregas(BaseReport):
    def __init__(self, name: str, data_dir: Path | str) -> None:
        super().__init__(name=name, data_dir=data_dir)
        self.output_dir = pasta_local(self.data_dir, PREFIXO_ENTREGAS)
        self._tela: TelaShein | None = None
        self._filtros_prontos = False
        self._ultima_consulta: datetime | None = None

    def _log(self, step: str, status: str, message: str = "") -> None:
        print(f"[{PREFIXO_ENTREGAS}] {step}={status} {message}".strip(), flush=True)
        logger = getattr(self, "_run_logger", None)
        if logger is not None:
            try:
                logger.log(report=self.name, step=step, status=status, message=message)
            except Exception:  # noqa: BLE001
                pass

    def prepare(self) -> None:
        super().prepare()
        assert self.driver is not None
        self._tela = TelaShein(self.driver, log=self._log)

    def _garantir_tela(self) -> TelaShein:
        assert self._tela is not None
        if self._filtros_prontos:
            return self._tela
        self._tela.abrir_aba(URL, PREFIXO_ENTREGAS)
        self._tela.escolher("Tipo de bipagem", "assinatura de encomenda")
        self._tela.escolher("Origem do Pedido", "SHEIN")
        self._tela.marcar_checkbox("Consultar estação de nível inferior")
        self._filtros_prontos = True
        self._log("filtro", "ok", "assinatura + SHEIN + estação inferior")
        return self._tela

    def _nome_central(self) -> str:
        return os.getenv("SHEIN_CENTRAL_ENTREGAS", "assinatura de encomenda")

    def _pasta_backup(self, dia: date) -> Path:
        pasta = self.output_dir / "backup" / dia.isoformat()
        pasta.mkdir(parents=True, exist_ok=True)
        return pasta

    def _fatias_gravadas(self, dia: date) -> list[dict[str, Any]]:
        arquivo = self._pasta_backup(dia) / "fatias.json"
        if not arquivo.is_file():
            return []
        try:
            dados = json.loads(arquivo.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
        return [item for item in (dados.get("fatias") or []) if isinstance(item, dict)]

    def _anotar_fatia(
        self,
        dia: date,
        inicio: datetime,
        fim: datetime,
        total: int,
        arquivo: Path | None,
        hora_central: str = "",
    ) -> None:
        pasta = self._pasta_backup(dia)
        agora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        registro = {
            "inicio": inicio.strftime("%Y-%m-%d %H:%M:%S"),
            "fim": fim.strftime("%Y-%m-%d %H:%M:%S"),
            "total": total,
            "baixado_em": agora,
            "arquivo": str(arquivo) if arquivo else "",
        }
        if hora_central:
            registro["hora_central"] = hora_central
        fatias = self._fatias_gravadas(dia)
        fatias.append(registro)
        (pasta / "fatias.json").write_text(
            json.dumps({"dia": dia.isoformat(), "fatias": fatias}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        with (pasta / "horarios.txt").open("a", encoding="utf-8") as saida:
            saida.write(
                f"{inicio:%d/%m/%Y} {inicio:%H:%M:%S}–{fim:%H:%M:%S} "
                f"total={total} baixado em {agora}\n"
            )
        self._log(
            "fatia",
            "ok",
            f"gravado {inicio:%H:%M:%S}–{fim:%H:%M:%S} total={total} em {agora}",
        )

    def _cursor(self, dia: date) -> datetime:
        fatias = self._fatias_gravadas(dia)
        if not fatias:
            return datetime.combine(dia, hora.min)
        return datetime.strptime(fatias[-1]["fim"], "%Y-%m-%d %H:%M:%S") + timedelta(seconds=1)

    def _dia_coberto(self, dia: date) -> bool:
        return self._cursor(dia) > datetime.combine(dia, hora(23, 59, 59))

    def _ler_pendente(self) -> dict[str, Any] | None:
        arquivo = _arquivo_pendente(self.data_dir)
        if not arquivo.is_file():
            return None
        try:
            dados = json.loads(arquivo.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        return dados if isinstance(dados, dict) else None

    def _gravar_pendente(
        self,
        dia: date,
        inicio: datetime,
        fim: datetime,
        total: int,
        exportado_em: datetime,
    ) -> None:
        corpo = {
            "dia": dia.isoformat(),
            "inicio": inicio.strftime("%Y-%m-%d %H:%M:%S"),
            "fim": fim.strftime("%Y-%m-%d %H:%M:%S"),
            "total": total,
            "exportado_em": exportado_em.strftime("%Y-%m-%d %H:%M:%S"),
            "nome_central": self._nome_central(),
            "status": "exportando",
        }
        self._salvar_pendente(corpo)
        self._log(
            "pendente",
            "ok",
            f"{dia:%d/%m} {inicio:%H:%M:%S}–{fim:%H:%M:%S} "
            f"pedido em {exportado_em:%H:%M:%S}; os outros relatórios seguem",
        )

    def _salvar_pendente(self, corpo: dict[str, Any]) -> None:
        corpo["atualizado_em"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _arquivo_pendente(self.data_dir).write_text(
            json.dumps(corpo, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _abrir_para_central(self) -> TelaShein:
        """Volta na URL das bipagens. A página recarrega, então os filtros são refeitos depois."""
        assert self._tela is not None
        self._filtros_prontos = False
        self._tela.abrir_aba(URL, PREFIXO_ENTREGAS)
        return self._tela

    @staticmethod
    def _hora_proxima(
        linhas: list[dict[str, Any]],
        exportado_em: str,
        ignorar: set[str] | None = None,
    ) -> dict[str, Any] | None:
        """Só aceita linha criada neste pedido. Linha anterior ao Confirmar não entra."""
        try:
            marco = datetime.strptime(exportado_em, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
        ignorar = ignorar or set()
        melhor: dict[str, Any] | None = None
        melhor_delta = 10**9
        for linha in linhas:
            hora_txt = str(linha.get("hora") or "")
            if hora_txt in ignorar:
                continue
            try:
                hora = datetime.strptime(hora_txt, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            # 20s cobrem diferença de relógio. Linha de minutos antes é de outro pedido.
            if hora < marco - timedelta(seconds=20):
                continue
            delta = (hora - marco).total_seconds()
            if delta > 180:
                continue
            if abs(delta) < melhor_delta:
                melhor = linha
                melhor_delta = abs(delta)
        return melhor

    def _horas_ja_baixadas(self, pendente: dict[str, Any]) -> set[str]:
        try:
            dia = date.fromisoformat(str(pendente.get("dia") or ""))
        except ValueError:
            return set()
        return self._horas_vistas(dia)

    def _linha_cabe_no_pedido(self, linha: dict[str, Any] | None, pendente: dict[str, Any]) -> bool:
        if not linha or not linha.get("hora"):
            return False
        hora = str(linha.get("hora") or "")
        if hora in self._horas_ja_baixadas(pendente):
            return False
        return self._hora_proxima([linha], str(pendente.get("exportado_em") or "")) is not None

    def _soltar_linha_de_outro_pedido(self, pendente: dict[str, Any]) -> dict[str, Any]:
        linha = pendente.get("linha") if isinstance(pendente.get("linha"), dict) else None
        if linha and not self._linha_cabe_no_pedido(linha, pendente):
            self._log(
                "central",
                "running",
                f"A linha {linha.get('hora')} é anterior a este pedido "
                f"({pendente.get('exportado_em')}). Não espero nela.",
            )
            pendente.pop("linha", None)
            self._salvar_pendente(pendente)
        return pendente

    def _aplicar_leitura(self, linhas: list[dict[str, Any]]) -> str:
        """Grava a tela lida. Se a linha pendente mudou para Concluído, baixa essa."""
        pendente = self._ler_pendente()
        if not pendente:
            return "sem_linha"
        pendente["central"] = linhas
        pendente = self._soltar_linha_de_outro_pedido(pendente)
        gravada = pendente.get("linha") if isinstance(pendente.get("linha"), dict) else {}
        hora = str((gravada or {}).get("hora") or "")
        atual = next((linha for linha in linhas if str(linha.get("hora") or "") == hora), None) if hora else None
        if atual is None:
            atual = self._hora_proxima(
                linhas,
                str(pendente.get("exportado_em") or ""),
                self._horas_ja_baixadas(pendente),
            )
        if atual is None:
            self._salvar_pendente(pendente)
            if hora:
                self._log(
                    "central",
                    "running",
                    f"A linha {hora} não está na Central. "
                    f"A fatia {pendente.get('inicio')}–{pendente.get('fim')} "
                    "vai ser consultada de novo.",
                )
                return "linha_sumiu"
            self._log("central", "running", "A linha do pedido ainda não apareceu. Não baixei outra.")
            return "sem_linha"
        antes = str((gravada or {}).get("resultado") or "")
        pendente["linha"] = atual
        self._salvar_pendente(pendente)
        self._log(
            "central",
            "ok",
            f"Central relida {atual.get('hora')} {atual.get('resultado')} "
            f"(gravado antes: {antes or 'nenhum'})",
        )
        if str(atual.get("resultado") or "") != "Concluído":
            if self._processando_travado(atual):
                self._log(
                    "central",
                    "running",
                    f"A linha {atual.get('hora')} está {atual.get('resultado')} "
                    f"há mais de {int(self._travado_s() // 60)} min. "
                    "Considero que não vai concluir. Consulto de novo o mesmo filtro.",
                )
                return "processando_travado"
            return "igual"
        if antes == "Concluído":
            self._log("central", "running", "A linha já estava concluída e o arquivo ainda não entrou")
        else:
            self._log("central", "ok", f"A linha mudou de {antes or 'nova'} para Concluído. Baixando essa.")
        return self._baixar_linha_gravada(pendente, atual)

    def _gravar_linha_do_pedido(self) -> str:
        """Depois do Confirmar, grava a linha da Central. Reinício volta nessa linha."""
        pendente = self._ler_pendente()
        if not pendente:
            return "sem_linha"
        tela = self._abrir_para_central()
        dia = date.fromisoformat(str(pendente["dia"]))
        tela.configurar_download(bruto_do_dia(self.output_dir, dia))
        nome = str(pendente.get("nome_central") or self._nome_central())
        for tentativa in range(1, 5):
            linhas = tela.ler_central(nome)
            if not tela.central_leitura_ok:
                self._log(
                    "central",
                    "running",
                    f"A Central não abriu para gravar a linha ({tentativa}/4). Reabro a URL.",
                )
                try:
                    tela = self._rebobinar()
                except CampoNaoEncontrado as exc:
                    self._log("central", "running", f"{exc} A URL ainda não montou.")
                tela.configurar_download(bruto_do_dia(self.output_dir, dia))
                time.sleep(3)
                continue
            pendente = self._soltar_linha_de_outro_pedido(pendente)
            linha = self._hora_proxima(
                linhas,
                str(pendente.get("exportado_em") or ""),
                self._horas_ja_baixadas(pendente),
            )
            if linha is None:
                self._log(
                    "central",
                    "running",
                    f"A linha do pedido ainda não apareceu ({tentativa}/4). O pedido já está gravado.",
                )
                time.sleep(3)
                continue
            pendente["linha"] = linha
            pendente["central"] = linhas
            self._salvar_pendente(pendente)
            self._log(
                "pendente",
                "ok",
                f"Linha gravada {linha.get('hora')} {linha.get('resultado')}. "
                "Se reiniciar, volto a baixar esta consulta.",
            )
            if str(linha.get("resultado") or "") == "Concluído":
                return self._baixar_linha_gravada(pendente, linha)
            return "gravou"
        self._log(
            "pendente",
            "running",
            "A linha ainda não foi gravada. O pedido fica no pendente.json para a próxima leitura.",
        )
        return "sem_linha"

    def _fotografar(self) -> str:
        """Uma leitura: abre a URL, clica em Consultar e fecha. Não fica esperando."""
        pendente = self._ler_pendente()
        if not pendente:
            return "sem_linha"
        tela = self._abrir_para_central()
        dia = date.fromisoformat(str(pendente["dia"]))
        tela.configurar_download(bruto_do_dia(self.output_dir, dia))
        linhas = tela.ler_central(str(pendente.get("nome_central") or self._nome_central()))
        if not tela.central_leitura_ok:
            self._log(
                "central",
                "running",
                "A Central não abriu. O pedido continua gravado para baixar nesta consulta.",
            )
            return "central_fechada"
        return self._aplicar_leitura(linhas)

    def _baixar_linha_gravada(self, pendente: dict[str, Any], linha: dict[str, Any]) -> str:
        dia = date.fromisoformat(str(pendente["dia"]))
        inicio = datetime.strptime(str(pendente["inicio"]), "%Y-%m-%d %H:%M:%S")
        fim = datetime.strptime(str(pendente["fim"]), "%Y-%m-%d %H:%M:%S")
        tela = self._abrir_para_central()
        tela.configurar_download(bruto_do_dia(self.output_dir, dia))
        hora_central = str(linha.get("hora") or "")
        baixado = None
        for tentativa in range(1, 5):
            if tentativa > 1:
                self._log(
                    "central",
                    "running",
                    f"Situação: linha {hora_central} concluída sem arquivo. "
                    f"Abro a Central de novo ({tentativa}/4). Não abro outro relatório.",
                )
                tela = self._abrir_para_central()
                tela.configurar_download(bruto_do_dia(self.output_dir, dia))
                time.sleep(4)
            baixado = tela.baixar_linha_central(
                str(pendente.get("nome_central") or self._nome_central()),
                hora_central,
            )
            if baixado is not None:
                break
            self._log(
                "central",
                "running",
                f"A linha {hora_central} está concluída, mas o botão Baixar não foi encontrado.",
            )
        if baixado is None:
            raise RuntimeError(
                f"A linha {hora_central} está concluída, mas o botão Baixar não foi encontrado. "
                "Este horário não foi gravado. Não é grade vazia."
            )
        guardado = self._guardar_fatia(dia, baixado)
        self._anotar_fatia(
            dia,
            inicio,
            fim,
            int(pendente.get("total") or 0),
            guardado,
            hora_central,
        )
        self._lembrar_hora_central(dia, hora_central)
        self._limpar_pendente()
        return "baixou"

    def _esperar_linha(self) -> bool:
        """Fica na Central já aberta. Só clica em Consultar de novo. Não volta para os outros relatórios."""
        try:
            espera = max(60.0, float(os.getenv("SHEIN_CENTRAL_ESPERA_S", "10800") or "10800"))
        except ValueError:
            espera = 10800.0
        limite = time.time() + espera
        tela = self._abrir_para_central()
        pendente = self._ler_pendente() or {}
        dia = date.fromisoformat(str(pendente["dia"])) if pendente.get("dia") else None
        if dia is not None:
            tela.configurar_download(bruto_do_dia(self.output_dir, dia))
        self._log(
            "central",
            "running",
            "Fico nesta Central até o arquivo entrar. Não abro outro relatório.",
        )
        try:
            while self._ler_pendente() and time.time() < limite:
                nome = str((self._ler_pendente() or {}).get("nome_central") or self._nome_central())
                linhas = tela.ler_central(nome, manter=True)
                if not tela.central_leitura_ok or not tela.central_aberta():
                    self._log(
                        "central",
                        "running",
                        "A Central não abriu. Reabro a URL das bipagens e consulto de novo.",
                    )
                    try:
                        tela = self._rebobinar()
                    except CampoNaoEncontrado as exc:
                        self._log(
                            "central",
                            "running",
                            f"{exc} A URL ainda não montou. Espero e abro de novo.",
                        )
                    if dia is not None:
                        tela.configurar_download(bruto_do_dia(self.output_dir, dia))
                    time.sleep(5)
                    continue
                try:
                    leitura = self._aplicar_leitura(linhas)
                except RuntimeError as exc:
                    self._log(
                        "central",
                        "running",
                        f"{exc} Continuo nesta Central.",
                    )
                    leitura = "igual"
                if leitura == "baixou":
                    return True
                if leitura in {"linha_sumiu", "processando_travado"}:
                    self._refazer_fatia_ausente()
                    if not self._ler_pendente():
                        return True
                    continue
                if leitura == "sem_linha" and self._export_fantasma():
                    self._descartar_export_fantasma(
                        "a Central abriu e não mostrou a linha do pedido"
                    )
                    return False
                falta = max(0, int(limite - time.time()))
                self._log(
                    "central",
                    "running",
                    f"Ainda não mudou. Continuo nesta tela e consulto de novo. "
                    f"Até {falta // 60} min.",
                )
                time.sleep(60)
        finally:
            try:
                tela._central.fechar_central_downloads()  # noqa: SLF001
            except Exception:
                pass
        return not bool(self._ler_pendente())

    def _limpar_pendente(self) -> None:
        arquivo = _arquivo_pendente(self.data_dir)
        if arquivo.is_file():
            arquivo.unlink()

    def _esquecer_pendente_se_ja_baixou(self) -> bool:
        """A fatia já está em fatias.json. O aviso antigo não manda procurar de novo."""
        pendente = self._ler_pendente()
        if not pendente:
            return False
        try:
            dia = date.fromisoformat(str(pendente.get("dia") or ""))
        except ValueError:
            return False
        inicio = str(pendente.get("inicio") or "")
        fim = str(pendente.get("fim") or "")
        ja = any(
            str(item.get("inicio") or "") == inicio and str(item.get("fim") or "") == fim
            for item in self._fatias_gravadas(dia)
        )
        if not ja and not self._dia_coberto(dia):
            return False
        self._limpar_pendente()
        hora = f"{inicio[11:19]}–{fim[11:19]}" if len(inicio) >= 19 and len(fim) >= 19 else f"{inicio}–{fim}"
        self._log(
            "pendente",
            "ok",
            f"{dia:%d/%m} {hora} já foi baixado. Não procuro de novo.",
        )
        return True

    @staticmethod
    def _travado_s() -> float:
        """Processando além disso não vai concluir. O filtro é consultado de novo."""
        try:
            return max(60.0, float(os.getenv("SHEIN_CENTRAL_PROCESSANDO_S", "1800") or "1800"))
        except ValueError:
            return 1800.0

    def _processando_travado(self, linha: dict[str, Any] | None) -> bool:
        if not linha:
            return False
        if str(linha.get("resultado") or "") not in {"Processando", "Na fila"}:
            return False
        try:
            hora = datetime.strptime(str(linha.get("hora") or ""), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return False
        return (datetime.now() - hora).total_seconds() >= self._travado_s()

    @staticmethod
    def _fantasma_s() -> float:
        """Tempo máximo sem a linha aparecer na Central após o export."""
        try:
            return max(30.0, float(os.getenv("SHEIN_CENTRAL_FANTASMA_S", "360") or "360"))
        except ValueError:
            return 360.0

    def _export_fantasma(self, pendente: dict[str, Any] | None = None) -> bool:
        """True quando o toast confirmou, mas a Central nunca criou a linha do pedido."""
        corpo = pendente if pendente is not None else self._ler_pendente()
        if not corpo:
            return False
        linha = corpo.get("linha") if isinstance(corpo.get("linha"), dict) else None
        if self._linha_cabe_no_pedido(linha, corpo):
            return False
        try:
            exportado = datetime.strptime(
                str(corpo.get("exportado_em") or ""), "%Y-%m-%d %H:%M:%S"
            )
        except ValueError:
            return True
        return (datetime.now() - exportado).total_seconds() >= self._fantasma_s()

    def _descartar_export_fantasma(self, motivo: str) -> None:
        pendente = self._ler_pendente() or {}
        self._log(
            "central",
            "error",
            f"Export fantasma {pendente.get('inicio')}–{pendente.get('fim')} "
            f"(pedido {pendente.get('exportado_em')}): {motivo}. "
            "Apago o pendente e peço a fatia de novo.",
        )
        self._limpar_pendente()

    def _aguardar_linha_aparecer(self) -> bool:
        """Confirma que a Central criou a linha do export. Sem isso o robô fica 3h no vazio."""
        pendente = self._ler_pendente()
        if not pendente:
            return False
        pendente = self._soltar_linha_de_outro_pedido(pendente)
        if self._linha_cabe_no_pedido(
            pendente.get("linha") if isinstance(pendente.get("linha"), dict) else None,
            pendente,
        ):
            return True
        try:
            exportado = datetime.strptime(
                str(pendente.get("exportado_em") or ""), "%Y-%m-%d %H:%M:%S"
            )
        except ValueError:
            exportado = datetime.now()
        limite = exportado.timestamp() + self._fantasma_s()
        tela = self._abrir_para_central()
        dia = date.fromisoformat(str(pendente["dia"]))
        tela.configurar_download(bruto_do_dia(self.output_dir, dia))
        nome = str(pendente.get("nome_central") or self._nome_central())
        self._log(
            "central",
            "running",
            f"Conferindo se a Central criou a linha do export "
            f"(até {int(self._fantasma_s())}s).",
        )
        try:
            while time.time() < limite:
                linhas = tela.ler_central(nome, manter=True)
                estado = self._aplicar_leitura(linhas)
                if estado == "baixou":
                    return True
                atual = self._ler_pendente() or {}
                if self._linha_cabe_no_pedido(
                    atual.get("linha") if isinstance(atual.get("linha"), dict) else None,
                    atual,
                ):
                    return True
                time.sleep(15)
        finally:
            try:
                tela._central.fechar_central_downloads()  # noqa: SLF001
            except Exception:
                pass
        if self._export_fantasma():
            self._descartar_export_fantasma(
                "a Central não mostrou linha nova depois do Confirmar"
            )
            return False
        return bool(self._ler_pendente())

    def _guardar_fatia(self, dia: date, origem: Path) -> Path:
        backup = self._pasta_backup(dia)
        alvo = backup / origem.name
        if alvo.exists():
            alvo = backup / f"{origem.stem}-{int(time.time())}{origem.suffix}"
        shutil.move(str(origem), alvo)
        return alvo

    def _intervalo_consulta(self) -> float:
        try:
            return max(0.0, float(os.getenv("SHEIN_INTERVALO_CONSULTA_S", "660") or "660"))
        except ValueError:
            return 660.0

    def _esperar_intervalo(self) -> None:
        """Não segura a próxima fatia no relógio. A Central é quem diz se o arquivo saiu.

        O intervalo longo continua só quando a consulta falhou e o JMS pediu para esperar.
        """
        if self._ultima_consulta is None:
            return
        falta = self._intervalo_consulta() - (datetime.now() - self._ultima_consulta).total_seconds()
        if falta > 1:
            self._log(
                "consulta",
                "ok",
                "A Central mede o arquivo. Consulto o próximo horário sem esperar o relógio.",
            )

    def _rebobinar(self) -> TelaShein:
        """Abre a URL de novo e refaz assinatura, SHEIN e a estação inferior."""
        self._filtros_prontos = False
        self._log(
            "consulta",
            "running",
            "Reabrindo a URL e refazendo os filtros, com o horário de novo.",
        )
        return self._garantir_tela()

    def _ponto_inicial(self, cursor: datetime, fim_dia: datetime) -> datetime:
        """Oito horas: 00:00–08:00 e, em seguida, o bloco seguinte."""
        ponto = cursor + timedelta(hours=8)
        if ponto > fim_dia:
            ponto = fim_dia
        return ponto.replace(microsecond=0)

    def _consultar_janela(self, tela: TelaShein, inicio: datetime, fim: datetime) -> int:
        self._esperar_intervalo()
        tela.definir_periodo(inicio, fim, modo="horario")
        tela.marcar_checkbox("Consultar estação de nível inferior")
        total = tela.consultar(tentativas=1, persistir_ocupado_s=20)
        self._ultima_consulta = datetime.now()
        return total

    def _medir(
        self,
        tela: TelaShein,
        cursor: datetime,
        fim_dia: datetime,
        *,
        insistir: bool = False,
    ) -> tuple[datetime, int]:
        """Oito horas. No aviso de ocupado, diminui 1 hora e consulta de novo."""
        ponto = self._ponto_inicial(cursor, fim_dia)
        modos = 0
        encolheu = 0
        try:
            espera = max(60.0, float(os.getenv("SHEIN_CENTRAL_ESPERA_S", "10800") or "10800"))
        except ValueError:
            espera = 10800.0
        limite = time.time() + espera
        while encolheu < 4:
            if ponto <= cursor:
                break
            total = self._consultar_janela(tela, cursor, ponto)
            if total == -3:
                menor = (ponto - timedelta(hours=1)).replace(microsecond=0)
                if menor <= cursor or ponto - cursor <= timedelta(hours=1):
                    raise ReiniciarSessao(
                        f"请求繁忙 continuou em {cursor:%H:%M:%S}–{ponto:%H:%M:%S} "
                        "mesmo com 1 hora. Este horário não foi gravado. "
                        "Não é grade vazia."
                    )
                self._log(
                    "consulta",
                    "running",
                    f"请求繁忙 em {cursor:%H:%M:%S}–{ponto:%H:%M:%S}. "
                    f"Diminuo 1 hora e consulto até {menor:%H:%M:%S}.",
                )
                ponto = menor
                self._ultima_consulta = None
                self._rebobinar()
                continue
            if total == -2 or total == -1:
                modos += 1
                if time.time() >= limite or modos > 6:
                    raise ReiniciarSessao(
                        f"Consulta falhou em {cursor:%H:%M:%S}–{ponto:%H:%M:%S}. "
                        "Este horário não foi gravado. Não é grade vazia."
                    )
                pausa = self._intervalo_consulta()
                self._log(
                    "consulta",
                    "running",
                    f"Consulta falhou em {cursor:%H:%M:%S}–{ponto:%H:%M:%S}. "
                    f"Espero {int(pausa // 60)} minutos, reabro a URL e tento de novo.",
                )
                time.sleep(pausa)
                self._ultima_consulta = datetime.now()
                self._rebobinar()
                continue
            modos = 0
            if 0 < total <= LIMITE_GRID_BIPAGEM:
                if total >= PERTO_DO_TETO_BIPAGEM and ponto - cursor > timedelta(hours=1):
                    menor = (ponto - timedelta(hours=1)).replace(microsecond=0)
                    self._log(
                        "fatia",
                        "running",
                        f"{cursor:%H:%M:%S}–{ponto:%H:%M:%S} deu {total}, "
                        f"perto de {LIMITE_GRID_BIPAGEM}. "
                        f"Tiro 1 hora e consulto até {menor:%H:%M:%S}.",
                    )
                    ponto = menor
                    self._rebobinar()
                    continue
                return ponto, total
            if total == 0:
                zeros = 1
                falhou = False
                while zeros < 5:
                    time.sleep(3)
                    total = self._consultar_janela(tela, cursor, ponto)
                    if total != 0:
                        falhou = True
                        break
                    zeros += 1
                    self._log(
                        "consulta",
                        "running",
                        f"{cursor:%H:%M:%S}–{ponto:%H:%M:%S} veio vazio, consulta {zeros}/5",
                    )
                if falhou:
                    continue
                self._log(
                    "consulta",
                    "ok",
                    f"{cursor:%H:%M:%S}–{ponto:%H:%M:%S} vazio nas 5 consultas. O horário fica zerado.",
                )
                return ponto, 0
            recuo = fim_apos_estouro(
                cursor, ponto, total if total > 0 else LIMITE_GRID_BIPAGEM + 1, LIMITE_GRID_BIPAGEM
            )
            self._log(
                "fatia",
                "running",
                f"{cursor:%H:%M:%S}–{ponto:%H:%M:%S} passou de {LIMITE_GRID_BIPAGEM}. "
                f"Reabro a URL e consulto até {recuo:%H:%M:%S}.",
            )
            if recuo <= cursor or recuo >= ponto:
                recuo = cursor + (ponto - cursor) / 2
            ponto = recuo.replace(microsecond=0)
            encolheu += 1
            self._rebobinar()
        raise RuntimeError(f"{cursor:%H:%M:%S} passou de {LIMITE_GRID_BIPAGEM} e o recuo não coube")

    def _partes(self, dia: date) -> list[Path]:
        partes: list[Path] = []
        for item in self._fatias_gravadas(dia):
            texto = str(item.get("arquivo") or "")
            if texto and Path(texto).is_file():
                partes.append(Path(texto))
        return partes

    def _fechar_dia(self, dia: date) -> dict[str, Any]:
        destino = arquivo_local(self.data_dir, PREFIXO_ENTREGAS, dia)
        partes = self._partes(dia)
        resumo = gravar_modelo(partes, destino, COLUNAS_ENTREGAS, ABA_ENTREGAS)
        colunas, aba, coluna_data = modelo(PREFIXO_ENTREGAS)
        erros = validar_dia(destino, dia, colunas, aba, coluna_data)
        if erros:
            if destino.is_file():
                destino.unlink()
            raise RuntimeError(" | ".join(erros))
        self._log("dia", "ok", f"{dia:%d/%m} {resumo['linhas']} linhas em {destino.name}")
        return {"dia": dia.isoformat(), "sem_dados": resumo["linhas"] == 0, **resumo}

    def _arquivo_vistas(self, dia: date) -> Path:
        return self._pasta_backup(dia) / "central_vistas.json"

    def _horas_vistas(self, dia: date) -> set[str]:
        horas = {
            str(item.get("hora_central") or "")
            for item in self._fatias_gravadas(dia)
            if item.get("hora_central")
        }
        arquivo = self._arquivo_vistas(dia)
        if arquivo.is_file():
            try:
                dados = json.loads(arquivo.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                dados = []
            horas.update(str(item) for item in dados if item)
        return horas

    def _lembrar_hora_central(self, dia: date, hora_central: str) -> None:
        if not hora_central:
            return
        horas = sorted(self._horas_vistas(dia) | {hora_central})
        self._arquivo_vistas(dia).write_text(
            json.dumps(horas, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _faixa_do_arquivo(self, caminho: Path) -> tuple[datetime, datetime, int] | None:
        import pandas as pd

        try:
            folhas = pd.read_excel(caminho, sheet_name=None, engine="calamine")
        except Exception:  # noqa: BLE001
            folhas = pd.read_excel(caminho, sheet_name=None, engine="openpyxl")
        for df in folhas.values():
            if "Tempo de digitalização" not in getattr(df, "columns", []):
                continue
            datas = pd.to_datetime(df["Tempo de digitalização"], errors="coerce").dropna()
            if datas.empty:
                continue
            inicio = datas.min().to_pydatetime().replace(microsecond=0)
            fim = datas.max().to_pydatetime().replace(microsecond=0)
            return inicio, fim, int(datas.shape[0])
        return None

    def _guardar_fora(self, dia: date, origem: Path) -> Path:
        pasta = self._pasta_backup(dia) / "central_fora"
        pasta.mkdir(parents=True, exist_ok=True)
        alvo = pasta / origem.name
        if alvo.exists():
            alvo = pasta / f"{origem.stem}-{int(time.time())}{origem.suffix}"
        shutil.move(str(origem), alvo)
        return alvo

    def _recolher_da_central(self, dia: date) -> bool:
        """Antes de consultar de novo, baixa o que a Central já concluiu e continua o horário."""
        tela = self._abrir_para_central()
        tela.configurar_download(bruto_do_dia(self.output_dir, dia))
        self._log("central", "running", "Consultando a Central antes de pedir outra fatia.")
        linhas: list[dict[str, Any]] = []
        abriu = False
        for tentativa in range(1, 4):
            linhas = tela.ler_central(self._nome_central())
            if tela.central_leitura_ok:
                abriu = True
                break
            self._log(
                "central",
                "running",
                f"A Central não abriu ({tentativa}/3). Reabro a URL e leio de novo. Não consulto outra fatia.",
            )
            try:
                tela = self._rebobinar()
            except CampoNaoEncontrado as exc:
                self._log("central", "running", f"{exc} A URL ainda não montou.")
            tela.configurar_download(bruto_do_dia(self.output_dir, dia))
            time.sleep(3)
        if not abriu:
            raise RuntimeError(
                "A Central não abriu. As linhas prontas não foram lidas e outra fatia não foi pedida."
            )
        if not linhas:
            self._log("central", "running", "A Central não mostrou linha de assinatura de encomenda.")
            return False
        self._log(
            "central",
            "ok",
            "Central: "
            + " | ".join(
                f"{item.get('hora')} {item.get('resultado')}" for item in linhas[:8]
            ),
        )
        vistas = self._horas_vistas(dia)
        cursor = self._cursor(dia)
        adotou = False
        prontas = sorted(
            (
                item
                for item in linhas
                if item.get("resultado") == "Concluído" and item.get("hora")
            ),
            key=lambda item: str(item.get("hora")),
        )
        for linha in prontas:
            hora_central = str(linha.get("hora") or "")
            if hora_central in vistas:
                continue
            if str(linha.get("operacao") or "") == "Descarregado":
                self._lembrar_hora_central(dia, hora_central)
                self._log(
                    "central",
                    "ok",
                    f"A linha {hora_central} já foi descarregada. Não abro a Central de novo por ela.",
                )
                continue
            if str(linha.get("operacao") or "") != "Baixar":
                self._log(
                    "central",
                    "running",
                    f"A linha {hora_central} está concluída e ainda não mostra Baixar.",
                )
                continue
            baixado = tela.baixar_linha_central(self._nome_central(), hora_central)
            if baixado is None:
                self._log(
                    "central",
                    "running",
                    f"A linha {hora_central} está concluída, mas o botão Baixar não foi encontrado.",
                )
                continue
            faixa = self._faixa_do_arquivo(baixado)
            if faixa is None:
                self._lembrar_hora_central(dia, hora_central)
                self._guardar_fora(dia, baixado)
                self._log(
                    "central",
                    "running",
                    f"A linha {hora_central} não tem horário de bipagem. O dia não avançou.",
                )
                continue
            inicio_arq, fim_arq, total = faixa
            if fim_arq <= cursor or inicio_arq.date() != dia or fim_arq.date() != dia:
                self._lembrar_hora_central(dia, hora_central)
                baixado.unlink(missing_ok=True)
                self._log(
                    "central",
                    "ok",
                    f"A linha {hora_central} ({inicio_arq:%d/%m %H:%M:%S}–{fim_arq:%H:%M:%S}) "
                    "já está nas fatias.",
                )
                continue
            if inicio_arq < cursor - timedelta(minutes=3) or inicio_arq > cursor + timedelta(minutes=3):
                self._lembrar_hora_central(dia, hora_central)
                guardado = self._guardar_fora(dia, baixado)
                self._log(
                    "central",
                    "running",
                    f"A linha {hora_central} começa em {inicio_arq:%H:%M:%S} e o que falta "
                    f"começa em {cursor:%H:%M:%S}. Não usei {guardado.name} para pular horário.",
                )
                continue
            fim = min(fim_arq, datetime.combine(dia, hora(23, 59, 59)))
            guardado = self._guardar_fatia(dia, baixado)
            self._anotar_fatia(dia, cursor, fim, total, guardado, hora_central)
            self._lembrar_hora_central(dia, hora_central)
            self._log(
                "central",
                "ok",
                f"Peguei da Central a linha {hora_central}: {cursor:%H:%M:%S}–{fim:%H:%M:%S}.",
            )
            adotou = True
            cursor = self._cursor(dia)
            vistas.add(hora_central)
        return adotou

    def _central_bloqueia(self, tela: TelaShein) -> str:
        if self._ler_pendente():
            return ""
        for linha in tela.ler_central(self._nome_central()):
            if linha.get("resultado") not in {"Processando", "Na fila"}:
                continue
            if self._processando_travado(linha):
                self._log(
                    "central",
                    "running",
                    f"A linha {linha.get('hora')} está {linha.get('resultado')} "
                    f"há mais de {int(self._travado_s() // 60)} min. "
                    "Não seguro o próximo filtro por ela.",
                )
                continue
            texto = str(linha.get("texto") or "")
            self._log(
                "central",
                "running",
                "Já existe tarefa em andamento que não é uma fatia gravada. "
                "Não consultei e não exportei outra. " + texto[:160],
            )
            return texto
        return ""

    def _refazer_fatia_ausente(self) -> None:
        """Linha sumiu ou ficou Processando 30 min. Baixa o que já concluiu, senão consulta de novo."""
        pendente = self._ler_pendente()
        if not pendente:
            return
        dia = date.fromisoformat(str(pendente["dia"]))
        inicio = datetime.strptime(str(pendente["inicio"]), "%Y-%m-%d %H:%M:%S")
        fim = datetime.strptime(str(pendente["fim"]), "%Y-%m-%d %H:%M:%S")
        self._recolher_da_central(dia)
        if self._dia_coberto(dia) or any(
            str(item.get("inicio") or "") == inicio.strftime("%Y-%m-%d %H:%M:%S")
            and str(item.get("fim") or "") == fim.strftime("%Y-%m-%d %H:%M:%S")
            for item in self._fatias_gravadas(dia)
        ):
            self._limpar_pendente()
            self._log(
                "central",
                "ok",
                f"A fatia {dia:%d/%m} {inicio:%H:%M:%S}–{fim:%H:%M:%S} já entrou. Sigo.",
            )
            return
        self._log(
            "fatia",
            "running",
            f"Consulto de novo o mesmo filtro "
            f"{dia:%d/%m} {inicio:%H:%M:%S}–{fim:%H:%M:%S} e exporto.",
        )
        self._limpar_pendente()
        self._filtros_prontos = False
        tela = self._garantir_tela()
        tela.configurar_download(bruto_do_dia(self.output_dir, dia))
        fim_medido, total = self._medir(tela, inicio, fim, insistir=True)
        if total < 0:
            raise RuntimeError(
                f"Consulta sem total em {inicio:%H:%M:%S}–{fim_medido:%H:%M:%S}. "
                "Esse horário não foi gravado."
            )
        if total == 0:
            self._anotar_fatia(dia, inicio, fim_medido, 0, None)
            return
        exportado = tela.solicitar_exportacao(self._nome_central())
        self._gravar_pendente(dia, inicio, fim_medido, total, exportado)
        self._gravar_linha_do_pedido()

    def _pedir_proxima(
        self,
        dia: date,
        *,
        insistir: bool = False,
        tentativas_fantasma: int = 0,
    ) -> dict[str, Any]:
        """Olha a Central primeiro. Só consulta o próximo horário se ele ainda não foi baixado."""
        assert self._tela is not None
        self._recolher_da_central(dia)
        if self._dia_coberto(dia):
            return self._fechar_dia(dia)
        self._filtros_prontos = False
        self._tela.abrir_aba(URL, PREFIXO_ENTREGAS)
        bloqueio = self._central_bloqueia(self._tela)
        if bloqueio:
            return {"dia": dia.isoformat(), "status": "central_ocupada", "linha": bloqueio[:180]}
        tela = self._garantir_tela()
        if self._dia_coberto(dia):
            return self._fechar_dia(dia)
        bruto = bruto_do_dia(self.output_dir, dia)
        tela.configurar_download(bruto)
        cursor = self._cursor(dia)
        fim_dia = datetime.combine(dia, hora(23, 59, 59))
        self._log("fatia", "running", f"{dia:%d/%m} próximo horário desde {cursor:%H:%M:%S}")
        fim, total = self._medir(tela, cursor, fim_dia, insistir=insistir)
        if total < 0:
            raise RuntimeError(
                f"Consulta sem total em {cursor:%H:%M:%S}–{fim:%H:%M:%S}. Esse horário não foi gravado."
            )
        if total == 0:
            self._anotar_fatia(dia, cursor, fim, 0, None)
            if self._dia_coberto(dia):
                return self._fechar_dia(dia)
            return self._pedir_proxima(
                dia, insistir=insistir, tentativas_fantasma=tentativas_fantasma
            )
        info = tela.amostra_grade()
        avisos = " ".join(str(item) for item in (info.get("avisos") or []))
        if "encomenda" in avisos.casefold() and "consulta por" in avisos.casefold():
            raise RuntimeError(f"A grade não é do período: {avisos[:180]}")
        exportado = tela.solicitar_exportacao(self._nome_central())
        self._gravar_pendente(dia, cursor, fim, total, exportado)
        if self._gravar_linha_do_pedido() == "baixou" and self._dia_coberto(dia):
            return self._fechar_dia(dia)
        if not insistir:
            salvar_checkpoint(
                self.output_dir,
                {
                    "prefixo": PREFIXO_ENTREGAS,
                    "status": "exportando",
                    "dia": dia.isoformat(),
                    "inicio": cursor.strftime("%Y-%m-%d %H:%M:%S"),
                    "fim": fim.strftime("%Y-%m-%d %H:%M:%S"),
                },
            )
            return {
                "dia": dia.isoformat(),
                "status": "exportando",
                "inicio": cursor.strftime("%Y-%m-%d %H:%M:%S"),
                "fim": fim.strftime("%Y-%m-%d %H:%M:%S"),
                "total": total,
            }
        if not self._aguardar_linha_aparecer():
            if tentativas_fantasma >= 2:
                raise RuntimeError(
                    f"Export de {cursor:%H:%M:%S}–{fim:%H:%M:%S} não criou linha na Central "
                    f"após {tentativas_fantasma + 1} tentativas."
                )
            self._log(
                "central",
                "running",
                f"Peço de novo a fatia {cursor:%H:%M:%S}–{fim:%H:%M:%S} "
                f"(tentativa {tentativas_fantasma + 2}).",
            )
            return self._pedir_proxima(
                dia,
                insistir=insistir,
                tentativas_fantasma=tentativas_fantasma + 1,
            )
        if self._fotografar() == "baixou" and self._dia_coberto(dia):
            return self._fechar_dia(dia)
        if not self._ler_pendente() and self._dia_coberto(dia):
            return self._fechar_dia(dia)
        if not self._ler_pendente():
            return self._pedir_proxima(
                dia, insistir=insistir, tentativas_fantasma=tentativas_fantasma
            )
        salvar_checkpoint(
            self.output_dir,
            {
                "prefixo": PREFIXO_ENTREGAS,
                "status": "exportando",
                "dia": dia.isoformat(),
                "inicio": cursor.strftime("%Y-%m-%d %H:%M:%S"),
                "fim": fim.strftime("%Y-%m-%d %H:%M:%S"),
            },
        )
        return {
            "dia": dia.isoformat(),
            "status": "exportando",
            "inicio": cursor.strftime("%Y-%m-%d %H:%M:%S"),
            "fim": fim.strftime("%Y-%m-%d %H:%M:%S"),
            "total": total,
        }

    def _fechar_o_que_der(self, dia: date, *, esperar: bool) -> dict[str, Any]:
        self._esquecer_pendente_se_ja_baixou()
        if self._dia_coberto(dia):
            return self._fechar_dia(dia)
        if self._ler_pendente():
            if not esperar:
                self._fotografar()
                if self._ler_pendente():
                    pendente = self._ler_pendente() or {}
                    linha = pendente.get("linha") if isinstance(pendente.get("linha"), dict) else {}
                    return {
                        "dia": dia.isoformat(),
                        "status": "exportando",
                        "inicio": pendente.get("inicio"),
                        "fim": pendente.get("fim"),
                        "central": (linha or {}).get("resultado") or "sem linha nova",
                    }
            elif not self._esperar_linha():
                if self._ler_pendente():
                    raise RuntimeError(
                        "A linha gravada na Central não mudou para Concluído. "
                        "O horário permanece no pendente.json para a próxima abertura."
                    )
                # Export fantasma: pendente já limpo — segue e pede a fatia de novo.
            if self._dia_coberto(dia):
                return self._fechar_dia(dia)
        if not esperar:
            return self._pedir_proxima(dia)
        while not self._dia_coberto(dia):
            if not self._ler_pendente():
                pedido = self._pedir_proxima(dia, insistir=True)
                if pedido.get("status") == "central_ocupada":
                    raise RuntimeError(
                        "A Central ainda processa uma tarefa que não é fatia gravada. "
                        "O horário que falta não foi pedido."
                    )
                if pedido.get("linhas") is not None or pedido.get("sem_dados") is not None:
                    return pedido
            if self._ler_pendente() and not self._esperar_linha():
                if self._ler_pendente():
                    raise RuntimeError(
                        "A linha gravada na Central não mudou para Concluído. "
                        "O horário permanece no pendente.json para a próxima abertura."
                    )
                continue
        return self._fechar_dia(dia)

    def download(self) -> dict[str, Any]:
        """Pede no máximo uma fatia e devolve a vez. Não espera as 3 horas."""
        religar_sessao(self)
        backup_fora_da_janela(self.data_dir, PREFIXO_ENTREGAS, self._log)
        self._esquecer_pendente_se_ja_baixou()
        if self._ler_pendente():
            pendente = self._ler_pendente() or {}
            self._log(
                "pendente",
                "running",
                f"Relendo a Central do horário {pendente.get('inicio')}–{pendente.get('fim')}",
            )
            try:
                foto = self._fotografar()
            except RuntimeError as exc:
                self._log("central", "running", str(exc))
                foto = "sem_linha"
            if foto == "central_fechada":
                self._log(
                    "pendente",
                    "running",
                    "A Central não abriu. O pedido segue gravado e os outros relatórios seguem.",
                )
                return {"status": "exportando", "pendente": pendente}
            if foto != "baixou":
                if foto in {"linha_sumiu", "processando_travado"}:
                    self._refazer_fatia_ausente()
                    pendente = self._ler_pendente()
                    if pendente:
                        return {"status": "exportando", "pendente": pendente}
                elif foto == "sem_linha" and self._export_fantasma():
                    self._descartar_export_fantasma(
                        "a Central abriu e não mostrou a linha do pedido"
                    )
                else:
                    pendente = self._ler_pendente() or pendente
                    linha = (
                        pendente.get("linha")
                        if isinstance(pendente.get("linha"), dict)
                        else {}
                    )
                    resultado = str((linha or {}).get("resultado") or "")
                    if foto == "sem_linha":
                        resultado = ""
                    if resultado == "Concluído":
                        self._log(
                            "pendente",
                            "running",
                            "Situação: a Central já concluiu e o arquivo não entrou. "
                            "Fico nesta tela até baixar. Não abro outro relatório.",
                        )
                        if not self._esperar_linha() or self._ler_pendente():
                            raise RuntimeError(
                                "A linha está Concluído e o arquivo não entrou. "
                                "Este horário não foi gravado. Não é grade vazia."
                            )
                    else:
                        self._log(
                            "pendente",
                            "ok",
                            "Situação: a Central ainda processa "
                            f"{resultado or 'a linha gravada'}. "
                            "Gestão, Handover e o SLA Clientes seguem. "
                            "A coleta volta nesta linha no fim.",
                        )
                        return {"status": "exportando", "pendente": pendente}
                pendente = self._ler_pendente()
                if pendente:
                    dia = date.fromisoformat(str(pendente["dia"]))
                    if self._dia_coberto(dia):
                        return self._fechar_dia(dia)
                    return self._pedir_proxima(dia)
        dias = dias_para_baixar(self.data_dir, PREFIXO_ENTREGAS) or [
            dia
            for dia in dias_pedidos(PREFIXO_ENTREGAS)
            if not self._dia_coberto(dia)
        ]
        if not dias:
            self._log("plano", "ok", "Nenhum horário pendente nas bipagens")
            return {"status": "ok", "dias": []}
        dia = dias[0]
        salvar_checkpoint(
            self.output_dir,
            {"prefixo": PREFIXO_ENTREGAS, "status": "pedindo", "dia": dia.isoformat()},
        )
        return self._fechar_o_que_der(dia, esperar=False)

    def colher(self) -> dict[str, Any]:
        """Única volta: os outros relatórios já acabaram. Espera a fatia e fecha o dia para o SharePoint."""
        religar_sessao(self)
        self._filtros_prontos = False
        self._esquecer_pendente_se_ja_baixou()
        dias = [
            dia
            for dia in dias_pedidos(PREFIXO_ENTREGAS)
            if not arquivo_local(self.data_dir, PREFIXO_ENTREGAS, dia).is_file()
            or not self._dia_coberto(dia)
        ]
        pendente = self._ler_pendente()
        if pendente and not dias:
            dias = [date.fromisoformat(str(pendente["dia"]))]
        if not dias and not pendente:
            self._log("colher", "ok", "Bipagens sem horário pendente")
            return {"status": "ok"}
        saida: list[dict[str, Any]] = []
        for dia in dias:
            if arquivo_local(self.data_dir, PREFIXO_ENTREGAS, dia).is_file() and self._dia_coberto(dia):
                continue
            while not self._dia_coberto(dia):
                try:
                    item = self._fechar_o_que_der(dia, esperar=True)
                except (CampoNaoEncontrado, RuntimeError) as exc:
                    texto = str(exc).casefold()
                    if isinstance(exc, RuntimeError) and "botão" not in texto and "central não abriu" not in texto:
                        raise
                    self._log(
                        "consulta",
                        "running",
                        f"{exc} A tela não montou. Reabro a URL e continuo em {dia:%d/%m}.",
                    )
                    try:
                        self._rebobinar()
                    except CampoNaoEncontrado as de_novo:
                        self._log(
                            "consulta",
                            "running",
                            f"{de_novo} A URL ainda não montou. Espero e abro de novo.",
                        )
                    time.sleep(5)
                    continue
                saida.append(item)
                if self._dia_coberto(dia):
                    break
                self._log(
                    "consulta",
                    "running",
                    f"{dia:%d/%m} ainda não fechou. Sigo no próximo horário.",
                )
                time.sleep(2)
        return {"status": "ok", "itens": saida}

    def save(self, payload: Any) -> Path:
        alvo = salvar_execucao(self.output_dir, payload)
        self._log("save", "ok", f"→ {alvo.name}")
        return alvo


class SlaSheinEntregasColher(SlaSheinEntregas):
    """Roda depois do SLA Clientes. Só volta na tela para pegar o que a Central gerou."""

    def download(self) -> dict[str, Any]:
        return self.colher()
