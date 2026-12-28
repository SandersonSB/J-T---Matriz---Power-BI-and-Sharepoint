"""SLA Clientes · Consulta sobre a conclusão do sistema.

Fluxo (1 filtro fixo — Tipo de horário = Data de finalização):
  por dia na janela 3 meses (d-1):
    remessa marcada → tipo horário → datas → Consultar → Exportar → Central → baixar
  dias seguintes: só troca datas (Limpar + remonta se erro).
"""

from __future__ import annotations

import json
import os
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from src.reports.base import BaseReport
from src.reports.sla_clientes.acoes import DownloadInfraError, _pausa_502_s
from src.reports.sla_clientes.armazenamento import ArmazenamentoSla, calcular_janela
from src.reports.sla_clientes.conclusao_sistema.acoes import (
    TIPO_HORARIO_FINALIZACAO,
    AcoesConclusaoSistema,
)
from src.reports.sla_clientes.conclusao_sistema.campos import COLUNAS_GRADE

FILTRO_ID = "data_finalizacao"
FILTRO_NOME = "Conclusão do sistema — Data de finalização"
# Coluna usada na auditoria (≠ "Data" do AgingReport)
COLUNA_DATA = "Data de finalização"


class SlaClientesConclusaoSistema(BaseReport):
    TEMA = "SLA Clientes"
    SUBTEMA = "monitoramento_conclusao_sistema"

    def __init__(self, name: str, data_dir: Path | str) -> None:
        super().__init__(name=name, data_dir=data_dir)
        self.output_dir = self.data_dir / "sla_clientes" / "conclusao_sistema"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.store = ArmazenamentoSla(self.output_dir)
        self._acoes: AcoesConclusaoSistema | None = None
        self._checkpoint_path = self.output_dir / "execucao_checkpoint.json"
        self._dias_desde_ping = 0
        self._tela_aberta = False

    def _log(self, step: str, status: str, message: str = "") -> None:
        print(f"[conclusao_sistema] {step}={status} {message}".strip(), flush=True)
        logger = getattr(self, "_run_logger", None) or getattr(self, "logger", None)
        if logger is not None:
            try:
                logger.log(
                    report=self.name, step=step, status=status, message=message
                )
            except Exception:  # noqa: BLE001
                pass

    def prepare(self) -> None:
        super().prepare()
        assert self.driver is not None
        self._acoes = AcoesConclusaoSistema(self.driver, log=self._log)
        self._acoes.configurar_download_dir(self.store.staging_dir)
        # Não abre JMS aqui: se a janela já estiver completa, download só audita disco.
        self._tela_aberta = False

    def _garantir_tela(self) -> None:
        if self._tela_aberta:
            return
        assert self._acoes is not None
        self._acoes.driver = self.driver
        self._acoes._central.driver = self.driver  # noqa: SLF001
        self._acoes.configurar_download_dir(self.store.staging_dir)
        self._acoes.abrir_tela()
        self._tela_aberta = True

    def _salvar_checkpoint(self, estado: dict[str, Any]) -> None:
        estado = dict(estado)
        estado["atualizado_em"] = datetime.now().isoformat(timespec="seconds")
        self._checkpoint_path.write_text(
            json.dumps(estado, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _registrar_vazio(self, dia: date, motivo: str) -> Path:
        import openpyxl

        destino = self.store.caminho_dia(FILTRO_ID, dia, ext="xlsx")
        destino.parent.mkdir(parents=True, exist_ok=True)
        if destino.exists():
            destino.unlink()
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "sheet0"
        for col, nome in enumerate(COLUNAS_GRADE, start=1):
            ws.cell(1, col, nome)
        wb.save(destino)
        wb.close()
        self.store._escrever_marcador_data_ok(  # noqa: SLF001
            destino, dia, linhas=0, coluna=COLUNA_DATA
        )
        Path(str(destino) + ".vazio.txt").write_text(
            f"sem_dados\ndia={dia.isoformat()}\nmotivo={motivo}\n"
            f"tipo_horario={TIPO_HORARIO_FINALIZACAO}\n"
            f"coluna={COLUNA_DATA}\n",
            encoding="utf-8",
        )
        return destino

    def _ping_sessao(self) -> bool:
        if self.login is None:
            return False
        try:
            ok = self.login.esta_logado()
        except Exception:  # noqa: BLE001
            ok = False
        if ok:
            return False
        self._log("sessao", "running", "Sessão caiu — relogando")
        self.login.garantir_sessao()
        self.driver = self.login.obter_driver()
        self._tela_aberta = False
        self._garantir_tela()
        self._dias_desde_ping = 0
        self._log("sessao", "ok", "Sessão ok — tela reaberta")
        return True

    def _baixar_um(self, dia: date, *, filtro_ja_montado: bool = False) -> dict[str, Any]:
        assert self._acoes is not None
        self._garantir_tela()
        try:
            max_ciclo = max(1, int(os.getenv("SLA_CICLO_TENTATIVAS", "3") or "3"))
        except ValueError:
            max_ciclo = 3

        ultimo: Exception | None = None
        # Mesmo processo do taxa: 1º dia monta filtro; dias seguintes só datas.
        usar_somente_datas = filtro_ja_montado
        primeira_export: datetime | None = None
        for ciclo in range(1, max_ciclo + 1):
            try:
                self._acoes.garantir_url()
                if ciclo > 1:
                    self._log(
                        "filtro",
                        "running",
                        f"{FILTRO_NOME} | {dia.isoformat()} — ciclo {ciclo}/{max_ciclo}: "
                        "Limpar e remontar filtro",
                    )
                    self._acoes.limpar()
                    time.sleep(1.0)
                    usar_somente_datas = False

                if usar_somente_datas:
                    aplicado = self._acoes.trocar_apenas_datas(dia)
                    self._log(
                        "filtro",
                        "ok",
                        f"{FILTRO_NOME} | {dia.isoformat()} — só datas",
                    )
                else:
                    aplicado = self._acoes.aplicar_filtro(dia)

                tem = self._acoes.consultar()
                if not tem:
                    destino = self._registrar_vazio(dia, "grid_vazia_apos_consultar")
                    self._log(
                        "filtro",
                        "ok",
                        f"{FILTRO_NOME} | {dia.isoformat()} — grade vazia; "
                        f"xlsx só cabeçalhos ({destino.name})",
                    )
                    return {
                        "filtro": FILTRO_ID,
                        "dia": dia.isoformat(),
                        "aplicado": aplicado,
                        "sem_dados": True,
                        "arquivo": str(destino),
                        "ciclos": ciclo,
                        "somente_datas": bool(usar_somente_datas),
                    }

                # Snapshot Central ANTES do Export — igual taxa (não pega dia anterior)
                linhas_antes = self._acoes.snapshot_central()
                exportado_em = self._acoes.exportar()
                if primeira_export is None:
                    primeira_export = exportado_em
                arquivo = self._acoes.aguardar_e_baixar(
                    staging=self.store.staging_dir,
                    exportado_em=exportado_em,
                    linhas_antes=linhas_antes,
                    aceitar_desde=primeira_export,
                )
                self.store.validar_arquivo_baixado(arquivo)
                destino = self.store.registrar_download(
                    FILTRO_ID, dia, arquivo, coluna=COLUNA_DATA
                )
                # registrar_download já valida coluna == dia (senão apaga e raise)
                self._log(
                    "validacao",
                    "ok",
                    f"[{COLUNA_DATA}] {FILTRO_NOME} | {dia.isoformat()} — "
                    f"coluna {COLUNA_DATA} confere com o nome do arquivo",
                )
                self._log(
                    "filtro",
                    "ok",
                    f"{FILTRO_NOME} | {dia.isoformat()} → {destino.name}",
                )
                return {
                    "filtro": FILTRO_ID,
                    "dia": dia.isoformat(),
                    "aplicado": aplicado,
                    "sem_dados": False,
                    "arquivo": str(destino),
                    "ciclos": ciclo,
                    "somente_datas": bool(usar_somente_datas),
                }
            except Exception as exc:  # noqa: BLE001
                ultimo = exc
                infra = isinstance(exc, DownloadInfraError) or "502" in str(exc)
                self._log(
                    "filtro",
                    "error",
                    f"Ciclo {ciclo}/{max_ciclo} falhou: {type(exc).__name__}: {exc}",
                )
                try:
                    self._acoes.voltar_aba_jms()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    self._acoes.fechar_central_downloads()
                except Exception:  # noqa: BLE001
                    pass
                if ciclo < max_ciclo:
                    pausa = _pausa_502_s() if infra else 1.0
                    if infra:
                        self._log(
                            "filtro",
                            "running",
                            f"502/infra: pausa {pausa:.0f}s e remonta",
                        )
                    time.sleep(pausa)
                    usar_somente_datas = False
        assert ultimo is not None
        raise ultimo

    def download(self) -> dict[str, Any]:
        assert self._acoes is not None
        agora = datetime.now()
        t0 = time.time()
        janela = calcular_janela(agora)
        self._log(
            "plano",
            "ok",
            f"Janela {janela.inicio.isoformat()} → {janela.fim.isoformat()} "
            f"({len(list(janela.dias()))} dias) | filtro={FILTRO_ID} | "
            f"tipo_horario={TIPO_HORARIO_FINALIZACAO}",
        )

        # backup só desta pasta (não usa FILTROS_SLA do Aging)
        movidos = self._backup_expirados_local(
            agora=agora, janela_dias=set(janela.dias())
        )

        self._log(
            "filtro",
            "running",
            f"{FILTRO_NOME} — antes de baixar: auditoria coluna "
            f"'{COLUNA_DATA}' nos arquivos já salvos",
        )
        invalidos = self.store.auditar_e_remover_data_errada(
            FILTRO_ID,
            log=self._log,
            nome_log=FILTRO_NOME,
            coluna=COLUNA_DATA,
        )
        if invalidos:
            self._log(
                "validacao",
                "error",
                f"[{COLUNA_DATA}] {FILTRO_NOME} — {len(invalidos)} arquivo(s) "
                "com data errada saíram da pasta; entram de novo na fila",
            )

        faltando = self.store.dias_faltando_janela(FILTRO_ID, agora=agora)
        try:
            max_dias = int(os.getenv("SLA_MAX_DIAS_POR_FILTRO", "0") or "0")
        except ValueError:
            max_dias = 0
        if max_dias > 0:
            faltando = sorted(faltando, reverse=True)[:max_dias]
            self._log("plano", "ok", f"DEV: SLA_MAX_DIAS_POR_FILTRO={max_dias}")
        else:
            faltando = sorted(faltando)

        self._log(
            "plano",
            "ok",
            f"Faltam {len(faltando)} dia(s) para {FILTRO_ID}",
        )
        if not faltando:
            self._log(
                "plano",
                "ok",
                "Janela completa nesta etapa — sem abrir JMS (só disco)",
            )

        execucoes: list[dict[str, Any]] = []
        sem_dados: list[dict[str, Any]] = []
        erros: list[dict[str, Any]] = []
        checkpoint: dict[str, Any] = {
            "tema": self.TEMA,
            "subtema": self.SUBTEMA,
            "filtro": FILTRO_ID,
            "tipo_horario": TIPO_HORARIO_FINALIZACAO,
            "coluna_auditoria": COLUNA_DATA,
            "janela": {
                "inicio": janela.inicio.isoformat(),
                "fim_d1": janela.fim.isoformat(),
            },
            "faltando": [d.isoformat() for d in faltando],
            "execucoes": execucoes,
            "sem_dados": sem_dados,
            "erros": erros,
            "backup_movidos": movidos,
        }
        self._salvar_checkpoint(checkpoint)

        filtro_montado = False
        ping_a_cada = 5
        try:
            ping_a_cada = max(1, int(os.getenv("SLA_PING_SESSAO_A_CADA", "5") or "5"))
        except ValueError:
            ping_a_cada = 5

        for i, dia in enumerate(faltando, start=1):
            self._dias_desde_ping += 1
            if self._dias_desde_ping >= ping_a_cada:
                if self._ping_sessao():
                    filtro_montado = False
                self._dias_desde_ping = 0

            self._log(
                "filtro",
                "running",
                f"{FILTRO_NOME} | {dia.isoformat()} ({i}/{len(faltando)})",
            )
            try:
                item = self._baixar_um(dia, filtro_ja_montado=filtro_montado)
                filtro_montado = True
                if item.get("sem_dados"):
                    sem_dados.append(item)
                else:
                    execucoes.append(item)
            except Exception as exc:  # noqa: BLE001
                filtro_montado = False
                erros.append(
                    {
                        "filtro": FILTRO_ID,
                        "dia": dia.isoformat(),
                        "erro": f"{type(exc).__name__}: {exc}",
                    }
                )
                self._log(
                    "filtro",
                    "error",
                    f"{FILTRO_NOME} | {dia.isoformat()} — {type(exc).__name__}: {exc}",
                )

            checkpoint["execucoes"] = execucoes
            checkpoint["sem_dados"] = sem_dados
            checkpoint["erros"] = erros
            checkpoint["em_andamento"] = {
                "i": i,
                "total": len(faltando),
                "dia": dia.isoformat(),
            }
            self._salvar_checkpoint(checkpoint)

        # Verificação forte: reauditoria + loop até completar (como a taxa)
        if max_dias <= 0:
            self._completar_faltantes(
                agora=agora,
                execucoes=execucoes,
                sem_dados=sem_dados,
                erros=erros,
                checkpoint=checkpoint,
                t0=t0,
            )
        else:
            self._log(
                "verificacao",
                "ok",
                "(DEV max_dias: sem verificação da janela inteira)",
            )

        elapsed = time.time() - t0
        return {
            "tema": self.TEMA,
            "subtema": self.SUBTEMA,
            "filtro": FILTRO_ID,
            "tipo_horario": TIPO_HORARIO_FINALIZACAO,
            "coluna_auditoria": COLUNA_DATA,
            "janela": {
                "inicio": janela.inicio.isoformat(),
                "fim_d1": janela.fim.isoformat(),
            },
            "execucoes": execucoes,
            "sem_dados": sem_dados,
            "erros": erros,
            "backup_movidos": movidos,
            "faltando_final": [
                d.isoformat()
                for d in self.store.dias_faltando_janela(FILTRO_ID, agora=agora)
            ],
            "elapsed_s": round(elapsed, 1),
            "resumo": {
                "baixados": len(execucoes),
                "sem_dados": len(sem_dados),
                "erros": len(erros),
            },
        }

    def _completar_faltantes(
        self,
        *,
        agora: datetime,
        execucoes: list[dict[str, Any]],
        sem_dados: list[dict[str, Any]],
        erros: list[dict[str, Any]],
        checkpoint: dict[str, Any],
        t0: float,
    ) -> None:
        """Reauditoria 'data de registro' + rebaixa até a janela fechar."""
        try:
            pausa_s = max(
                0.0, float(os.getenv("SLA_VERIFICACAO_PAUSA_S", "15") or "15")
            )
        except ValueError:
            pausa_s = 15.0

        janela = calcular_janela(agora)
        necessarios = len(janela.dias())
        filtro_montado = False
        rodada = 0
        sem_progresso = 0

        while True:
            self._log(
                "verificacao",
                "running",
                f"{FILTRO_NOME} — reauditoria coluna '{COLUNA_DATA}' "
                "antes de completar faltantes",
            )
            invalidos = self.store.auditar_e_remover_data_errada(
                FILTRO_ID,
                log=self._log,
                nome_log=FILTRO_NOME,
                coluna=COLUNA_DATA,
            )
            if invalidos:
                self._log(
                    "validacao",
                    "error",
                    f"[{COLUNA_DATA}] {FILTRO_NOME} — verificação removeu "
                    f"{len(invalidos)} xlsx com data ≠ nome (rebaixa)",
                )

            faltando = self.store.dias_faltando_janela(FILTRO_ID, agora=agora)
            if not faltando:
                self._log(
                    "verificacao",
                    "ok",
                    f"{FILTRO_NOME} — verificação OK / completo "
                    f"({necessarios}/{necessarios} dias, {rodada} rodada(s))",
                )
                return

            rodada += 1
            faltando_antes = len(faltando)
            self._log(
                "verificacao",
                "running",
                f"{FILTRO_NOME} — rodada {rodada}: faltam "
                f"{faltando_antes}/{necessarios} "
                f"(ex.: {', '.join(d.isoformat() for d in faltando[:6])})",
            )

            if self._ping_sessao():
                filtro_montado = False

            for di, dia in enumerate(faltando, start=1):
                if dia not in set(
                    self.store.dias_faltando_janela(FILTRO_ID, agora=agora)
                ):
                    continue
                checkpoint["em_andamento"] = {
                    "fase": "verificacao",
                    "rodada": rodada,
                    "dia": dia.isoformat(),
                    "dia_idx": di,
                    "dias_n": faltando_antes,
                }
                self._salvar_checkpoint(checkpoint)
                try:
                    item = self._baixar_um(dia, filtro_ja_montado=filtro_montado)
                    filtro_montado = True
                    sem_progresso = 0
                    if item.get("sem_dados"):
                        sem_dados.append(item)
                    else:
                        execucoes.append(item)
                except Exception as exc:  # noqa: BLE001
                    filtro_montado = False
                    erros.append(
                        {
                            "filtro": FILTRO_ID,
                            "dia": dia.isoformat(),
                            "fase": "verificacao",
                            "rodada": rodada,
                            "erro": f"{type(exc).__name__}: {exc}",
                        }
                    )
                    self._log(
                        "verificacao",
                        "error",
                        f"{type(exc).__name__}: {exc} — tenta de novo até completar",
                    )
                checkpoint["em_andamento"] = None
                self._salvar_checkpoint(checkpoint)

            faltando_depois = len(
                self.store.dias_faltando_janela(FILTRO_ID, agora=agora)
            )
            if faltando_depois == 0:
                continue
            if faltando_depois >= faltando_antes:
                sem_progresso += 1
                espera = pausa_s * min(sem_progresso, 6)
                self._log(
                    "verificacao",
                    "running",
                    f"{FILTRO_NOME} — sem progresso (ainda {faltando_depois}); "
                    f"pausa {espera:.0f}s",
                )
                filtro_montado = False
                time.sleep(espera)
            else:
                sem_progresso = 0
                self._log(
                    "verificacao",
                    "ok",
                    f"{FILTRO_NOME} — progresso "
                    f"{faltando_antes} → {faltando_depois} faltando",
                )

    def _backup_expirados_local(
        self, *, agora: datetime, janela_dias: set[date]
    ) -> list[dict]:
        import shutil

        movidos: list[dict] = []
        presentes = self.store.dias_presentes(FILTRO_ID)
        for dia, caminho in list(presentes.items()):
            if dia in janela_dias:
                continue
            dest = self.store.pasta_backup(FILTRO_ID) / caminho.name
            if dest.exists():
                dest.unlink()
            shutil.move(str(caminho), str(dest))
            movidos.append(
                {
                    "filtro": FILTRO_ID,
                    "dia": dia.isoformat(),
                    "de": str(caminho),
                    "para": str(dest),
                }
            )
        return movidos

    def save(self, payload: Any) -> Path:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        alvo = self.output_dir / f"execucao_{ts}.json"
        alvo.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        atual = self.output_dir / "execucao_atual.json"
        atual.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self._log(
            "save",
            "ok",
            f"baixados={((payload or {}).get('resumo') or {}).get('baixados')} "
            f"sem_dados={((payload or {}).get('resumo') or {}).get('sem_dados')} "
            f"erros={((payload or {}).get('resumo') or {}).get('erros')} → {alvo.name}",
        )
        return alvo

