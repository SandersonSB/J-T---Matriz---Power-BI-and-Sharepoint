from __future__ import annotations

import json
import os
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from src.reports.base import BaseReport
from src.reports.sla_clientes.acoes import (
    AcoesAgingDetalhes,
    DownloadInfraError,
    _pausa_502_s,
)
from src.reports.sla_clientes.armazenamento import ArmazenamentoSla, calcular_janela
from src.reports.sla_clientes.campos import CampoNaoEncontrado
from src.reports.sla_clientes.filtros import FILTROS_SLA, FiltroSla, filtro_por_id


class SlaClientesTaxaCumprimentoPrazo(BaseReport):
    """Tema: SLA Clientes · Subtema: Taxa de cumprimento de prazo.

    Fluxo (aba Detalhes) — **um filtro por vez, janela completa**:
      login (1x) → backup expirados
      para cada filtro:
        monta filtro 1x; nos dias seguintes só troca data
        Consultar → (se grade vazia: xlsx só com cabeçalhos e segue)
                 → Exportar → Central → Baixar → valida xlsx
        checkpoint em disco a cada dia
        ping de sessão a cada N dias
        **verificação**: confere janela × pasta; rebaixa até 100% completo
          (não passa ao próximo filtro enquanto faltar dia)
        **coluna Data**: xlsx só pode ter a data do nome; senão apaga e rebaixa
      verificação final de todos os filtros
    """

    requires_login = True

    TEMA = "SLA Clientes"
    SUBTEMA = "Taxa de cumprimento de prazo"
    URL = AcoesAgingDetalhes.URL

    def __init__(self, name: str, data_dir: Path | str) -> None:
        super().__init__(name=name, data_dir=data_dir)
        self.output_dir = self.data_dir / "sla_clientes" / "taxa_cumprimento_prazo"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.store = ArmazenamentoSla(self.output_dir)
        self._acoes: AcoesAgingDetalhes | None = None
        self.resultado_execucao: dict[str, Any] | None = None
        self._checkpoint_path = self.output_dir / "execucao_checkpoint.json"
        self._dias_desde_ping = 0
        self._tela_aberta = False

    def _log(self, step: str, status: str, message: str = "") -> None:
        linha = f"[sla_clientes] {step}={status} {message}".strip()
        print(linha)
        logger = getattr(self, "_run_logger", None)
        if logger is not None:
            try:
                logger.log(
                    report=self.name,
                    step=step,
                    status=status,
                    message=message,
                )
            except Exception:  # noqa: BLE001
                pass

    def prepare(self) -> None:
        super().prepare()
        assert self.driver is not None
        self._acoes = AcoesAgingDetalhes(self.driver, log=self._log)
        self._acoes.configurar_download_dir(self.store.staging_dir)
        # Abre AgingReport só quando houver dia a baixar (_garantir_tela).
        self._tela_aberta = False

    def _garantir_tela(self) -> None:
        if self._tela_aberta:
            return
        assert self._acoes is not None
        self._acoes.driver = self.driver
        self._acoes.configurar_download_dir(self.store.staging_dir)
        self._acoes.abrir_tela()
        self._acoes.ir_aba_detalhes()
        self._tela_aberta = True

    def _ping_a_cada(self) -> int:
        try:
            return max(1, int(os.getenv("SLA_PING_SESSAO_A_CADA", "5") or "5"))
        except ValueError:
            return 5

    def _garantir_sessao_viva(self) -> bool:
        """Retorna True se precisou remontar tela (filtro deve ser reaplicado)."""
        if self.login is None:
            return False
        try:
            ok = self.login.esta_logado()
        except Exception:  # noqa: BLE001
            ok = False
        if ok:
            return False
        self._log("sessao", "running", "Sessão caiu — relogando e reabrindo tela")
        self.login.garantir_sessao()
        self.driver = self.login.obter_driver()
        self._tela_aberta = False
        self._garantir_tela()
        self._dias_desde_ping = 0
        self._log("sessao", "ok", "Sessão ok — tela Detalhes reaberta (remonta filtro)")
        return True

    def _salvar_checkpoint(self, estado: dict[str, Any]) -> None:
        """Checkpoint = progresso desta rodada gravado a cada dia (não só no final)."""
        estado = dict(estado)
        estado["atualizado_em"] = datetime.now().isoformat(timespec="seconds")
        self._checkpoint_path.write_text(
            json.dumps(estado, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def _fmt_eta(segundos: float) -> str:
        if segundos < 0 or segundos != segundos:  # NaN
            return "?"
        s = int(segundos)
        h, rem = divmod(s, 3600)
        m, sec = divmod(rem, 60)
        if h:
            return f"{h}h{m:02d}m"
        if m:
            return f"{m}m{sec:02d}s"
        return f"{sec}s"

    def download(self) -> dict[str, Any]:
        """Backup expirados + baixa faltantes: um filtro por vez, dias em sequência."""
        assert self._acoes is not None
        agora = datetime.now()
        t0 = time.time()
        janela = calcular_janela(agora)
        plano = self.store.plano_inteligente(agora=agora)
        self._log(
            "plano",
            "ok",
            f"Janela {plano['janela']['inicio']} → {plano['janela']['fim_d1']} "
            f"({plano['janela']['dias']} dias)",
        )

        movidos = self.store.aplicar_backup_expirados(agora=agora)
        if movidos:
            self._log(
                "backup",
                "ok",
                f"{len(movidos)} arquivo(s) movidos para backup_sla_clientes",
            )

        execucoes: list[dict[str, Any]] = []
        erros: list[dict[str, Any]] = []
        sem_dados: list[dict[str, Any]] = []

        ids_env = (os.getenv("SLA_FILTRO_IDS") or "").strip()
        if ids_env:
            ids = [x.strip() for x in ids_env.split(",") if x.strip()]
            filtros_rodada = [filtro_por_id(i) for i in ids]
            self._log("plano", "ok", f"DEV: SLA_FILTRO_IDS={ids_env} → {ids}")
        else:
            filtros_rodada = list(FILTROS_SLA)
            self._log(
                "plano",
                "ok",
                f"Produção: {len(filtros_rodada)} filtro(s) em sequência "
                f"({', '.join(f.id for f in filtros_rodada)})",
            )

        try:
            max_dias = int(os.getenv("SLA_MAX_DIAS_POR_FILTRO", "0") or "0")
        except ValueError:
            max_dias = 0
        if max_dias > 0:
            self._log(
                "plano",
                "ok",
                f"DEV: SLA_MAX_DIAS_POR_FILTRO={max_dias}",
            )

        # Pré-calcula total de dias nesta rodada (ETA)
        filas: list[tuple[FiltroSla, list[date]]] = []
        total_dias_rodada = 0
        for filtro in filtros_rodada:
            info = plano["filtros"][filtro.id]
            faltando = [date.fromisoformat(x) for x in info["faltando"]]
            if max_dias > 0:
                faltando_ord = sorted(faltando, reverse=True)[:max_dias]
            else:
                faltando_ord = sorted(faltando)
            filas.append((filtro, faltando_ord))
            total_dias_rodada += len(faltando_ord)

        self._log(
            "plano",
            "ok",
            f"Total a baixar nesta rodada: {total_dias_rodada} dia(s) "
            f"(ping sessão a cada {self._ping_a_cada()})",
        )
        if total_dias_rodada == 0:
            self._log(
                "plano",
                "ok",
                "Nada na fila inicial — AgingReport só abre se a verificação exigir rebaixa",
            )

        feitos = 0
        checkpoint: dict[str, Any] = {
            "tema": self.TEMA,
            "subtema": self.SUBTEMA,
            "janela": {
                "inicio": janela.inicio.isoformat(),
                "fim_d1": janela.fim.isoformat(),
            },
            "total_dias_rodada": total_dias_rodada,
            "execucoes": execucoes,
            "sem_dados": sem_dados,
            "erros": erros,
            "backup_movidos": movidos,
            "em_andamento": None,
        }
        self._salvar_checkpoint(checkpoint)

        for fi, (filtro, faltando_ord) in enumerate(filas, start=1):
            self._log(
                "filtro",
                "running",
                f"[{fi}/{len(filas)}] {filtro.nome_log} — "
                "antes de baixar: auditoria coluna Data nos arquivos já salvos",
            )
            # Remove xlsx cuja coluna Data ≠ data do nome (rebaixa depois)
            invalidos = self.store.auditar_e_remover_data_errada(
                filtro.id, log=self._log, nome_log=filtro.nome_log
            )
            if invalidos:
                self._log(
                    "validacao",
                    "error",
                    f"[Data] {filtro.nome_log} — {len(invalidos)} arquivo(s) "
                    "com data errada saíram da pasta; entram de novo na fila",
                )
                # Recalcula fila deste filtro com o que sobrou no disco
                faltando_ord = self.store.dias_faltando_janela(filtro.id, agora=agora)
                if max_dias > 0:
                    faltando_ord = sorted(faltando_ord, reverse=True)[:max_dias]
                else:
                    faltando_ord = sorted(faltando_ord)

            self._log(
                "filtro",
                "running",
                f"[{fi}/{len(filas)}] {filtro.nome_log} — "
                f"fila: {len(faltando_ord)} dia(s) | monta filtro 1x + só datas",
            )
            if not faltando_ord:
                self._log(
                    "filtro",
                    "ok",
                    f"{filtro.nome_log} — nada na fila inicial; conferindo disco…",
                )
            filtro_montado = False
            for di, dia in enumerate(faltando_ord, start=1):
                # Ping periódico de sessão (a cada N dias processados)
                self._dias_desde_ping += 1
                if self._dias_desde_ping >= self._ping_a_cada():
                    self._dias_desde_ping = 0
                    if self._garantir_sessao_viva():
                        filtro_montado = False

                checkpoint["em_andamento"] = {
                    "filtro": filtro.id,
                    "nome_log": filtro.nome_log,
                    "dia": dia.isoformat(),
                    "filtro_idx": fi,
                    "filtros_n": len(filas),
                    "dia_idx": di,
                    "dias_n": len(faltando_ord),
                    "feitos_rodada": feitos,
                    "total_rodada": total_dias_rodada,
                }
                self._salvar_checkpoint(checkpoint)

                try:
                    item = self._baixar_um(
                        filtro,
                        dia,
                        filtro_ja_montado=filtro_montado,
                    )
                    if item.get("sem_dados"):
                        sem_dados.append(item)
                        filtro_montado = True
                        self._log(
                            "filtro",
                            "ok",
                            f"{filtro.nome_log} | {dia.isoformat()} — sem dados "
                            f"(marcado; não exportou)",
                        )
                    else:
                        execucoes.append(item)
                        filtro_montado = True
                        self._log(
                            "filtro",
                            "ok",
                            f"{filtro.nome_log} | {dia.isoformat()} "
                            f"({di}/{len(faltando_ord)}) → {item.get('arquivo')}",
                        )
                except CampoNaoEncontrado as exc:
                    filtro_montado = False
                    err = {
                        "filtro": filtro.id,
                        "nome_log": filtro.nome_log,
                        "dia": dia.isoformat(),
                        "campo": exc.campo_id,
                        "erro": str(exc),
                    }
                    erros.append(err)
                    self._log("filtro", "error", str(exc))
                except Exception as exc:  # noqa: BLE001
                    filtro_montado = False
                    # Sessão pode ter caído no meio
                    if self._garantir_sessao_viva():
                        filtro_montado = False
                    err = {
                        "filtro": filtro.id,
                        "nome_log": filtro.nome_log,
                        "dia": dia.isoformat(),
                        "erro": f"{type(exc).__name__}: {exc}",
                    }
                    erros.append(err)
                    self._log("filtro", "error", err["erro"])

                feitos += 1
                elapsed = time.time() - t0
                avg = elapsed / max(feitos, 1)
                restam = total_dias_rodada - feitos
                self._log(
                    "eta",
                    "ok",
                    f"Progresso {feitos}/{total_dias_rodada} | "
                    f"filtro {fi}/{len(filas)} dia {di}/{len(faltando_ord)} | "
                    f"média {self._fmt_eta(avg)}/dia | ETA ~{self._fmt_eta(avg * restam)}",
                )
                checkpoint["em_andamento"] = None
                self._salvar_checkpoint(checkpoint)

            # Conferência pós-filtro: janela completa vs disco (PC desligou / erros)
            if max_dias <= 0:
                completude = self._completar_faltantes_filtro(
                    filtro,
                    agora=agora,
                    fi=fi,
                    filtros_n=len(filas),
                    execucoes=execucoes,
                    sem_dados=sem_dados,
                    erros=erros,
                    checkpoint=checkpoint,
                    t0=t0,
                    feitos=feitos,
                )
                feitos = int(completude["feitos"])
                self._log(
                    "filtro",
                    "ok",
                    f"{filtro.nome_log} — verificação OK / completo "
                    f"({completude['presentes']}/{completude['necessarios']} dias, "
                    f"{completude['rodadas']} rodada(s) extra)",
                )
            else:
                self._log(
                    "filtro",
                    "ok",
                    f"{filtro.nome_log} — bloco encerrado "
                    "(DEV max_dias: sem verificação da janela inteira)",
                )

            self._log(
                "filtro",
                "ok",
                f"{filtro.nome_log} — bloco encerrado; próximo filtro",
            )

        # Verificação final: se ainda faltar algo, completa de novo (não encerra furado)
        if max_dias <= 0:
            resumo_final = []
            for filtro, _ in filas:
                ainda = self.store.dias_faltando_janela(filtro.id, agora=agora)
                if ainda:
                    self._log(
                        "verificacao",
                        "running",
                        f"Final: {filtro.nome_log} ainda com {len(ainda)} falta(s) "
                        "— completando antes de encerrar",
                    )
                    completude = self._completar_faltantes_filtro(
                        filtro,
                        agora=agora,
                        fi=0,
                        filtros_n=len(filas),
                        execucoes=execucoes,
                        sem_dados=sem_dados,
                        erros=erros,
                        checkpoint=checkpoint,
                        t0=t0,
                        feitos=feitos,
                    )
                    feitos = int(completude["feitos"])
                    ainda = self.store.dias_faltando_janela(filtro.id, agora=agora)
                resumo_final.append(
                    {
                        "filtro": filtro.id,
                        "faltando": len(ainda),
                        "completo": len(ainda) == 0,
                        "amostra": [d.isoformat() for d in ainda[:5]],
                    }
                )
                self._log(
                    "verificacao",
                    "ok" if not ainda else "error",
                    f"{filtro.nome_log}: "
                    + (
                        "janela completa no disco"
                        if not ainda
                        else f"ainda faltam {len(ainda)} (inesperado)"
                    ),
                )
            checkpoint["verificacao_final"] = resumo_final
            self._salvar_checkpoint(checkpoint)

        self.resultado_execucao = {
            "tema": self.TEMA,
            "subtema": self.SUBTEMA,
            "aba": "detalhes",
            "coletado_em": agora.isoformat(timespec="seconds"),
            "janela": {
                "inicio": janela.inicio.isoformat(),
                "fim_d1": janela.fim.isoformat(),
            },
            "plano": plano,
            "backup_movidos": movidos,
            "execucoes": execucoes,
            "sem_dados": sem_dados,
            "erros": erros,
            "resumo": {
                "baixados": len(execucoes),
                "sem_dados": len(sem_dados),
                "erros": len(erros),
                "filtros": len(filtros_rodada),
                "duracao_s": round(time.time() - t0, 1),
            },
        }
        self._salvar_checkpoint(
            {
                **checkpoint,
                "finalizado_em": datetime.now().isoformat(timespec="seconds"),
                "resumo": self.resultado_execucao["resumo"],
            }
        )
        if erros and not execucoes and not sem_dados:
            amostra = erros[0].get("erro") or str(erros[0])
            raise RuntimeError(
                f"SLA: 0 baixados e {len(erros)} erro(s). Primeiro: {amostra}"
            )
        if erros:
            self._log(
                "download",
                "error",
                f"Concluído com {len(execucoes)} ok, "
                f"{len(sem_dados)} sem dados, {len(erros)} erro(s)",
            )
        return self.resultado_execucao

    def _completar_faltantes_filtro(
        self,
        filtro: FiltroSla,
        *,
        agora: datetime,
        fi: int,
        filtros_n: int,
        execucoes: list[dict[str, Any]],
        sem_dados: list[dict[str, Any]],
        erros: list[dict[str, Any]],
        checkpoint: dict[str, Any],
        t0: float,
        feitos: int,
    ) -> dict[str, Any]:
        """Confere disco × janela e **só libera o filtro quando estiver 100% completo**.

        Tenta em loop até não faltar nenhum dia (PC desligou, erro transitório, etc.).
        ``SLA_VERIFICACAO_PAUSA_S`` = espera entre rodadas sem progresso (default 15).
        """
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
        sem_progresso_seguidas = 0

        while True:
            # Revalida coluna Data nos arquivos já gravados
            self._log(
                "verificacao",
                "running",
                f"{filtro.nome_log} — reauditoria coluna Data antes de completar faltantes",
            )
            invalidos = self.store.auditar_e_remover_data_errada(
                filtro.id, log=self._log, nome_log=filtro.nome_log
            )
            if invalidos:
                self._log(
                    "validacao",
                    "error",
                    f"[Data] {filtro.nome_log} — verificação removeu "
                    f"{len(invalidos)} xlsx com Data ≠ nome (rebaixa)",
                )

            faltando = self.store.dias_faltando_janela(filtro.id, agora=agora)
            presentes = necessarios - len(faltando)
            if not faltando:
                return {
                    "ok": True,
                    "feitos": feitos,
                    "presentes": presentes,
                    "necessarios": necessarios,
                    "faltando_n": 0,
                    "faltando_amostra": [],
                    "rodadas": rodada,
                }

            rodada += 1
            faltando_antes = len(faltando)
            self._log(
                "verificacao",
                "running",
                f"{filtro.nome_log} — rodada {rodada}: "
                f"faltam {faltando_antes}/{necessarios} dia(s) "
                f"(ex.: {', '.join(d.isoformat() for d in faltando[:6])}) "
                "— não avança até completar",
            )

            if self._garantir_sessao_viva():
                filtro_montado = False

            for di, dia in enumerate(faltando, start=1):
                # Já pode ter sido preenchido por outra via / rodada anterior
                if dia not in set(self.store.dias_faltando_janela(filtro.id, agora=agora)):
                    continue

                checkpoint["em_andamento"] = {
                    "fase": "verificacao",
                    "rodada": rodada,
                    "filtro": filtro.id,
                    "nome_log": filtro.nome_log,
                    "dia": dia.isoformat(),
                    "filtro_idx": fi,
                    "filtros_n": filtros_n,
                    "dia_idx": di,
                    "dias_n": faltando_antes,
                }
                self._salvar_checkpoint(checkpoint)
                try:
                    item = self._baixar_um(
                        filtro,
                        dia,
                        filtro_ja_montado=filtro_montado,
                    )
                    if item.get("sem_dados"):
                        sem_dados.append(item)
                    else:
                        execucoes.append(item)
                    filtro_montado = True
                    sem_progresso_seguidas = 0
                    self._log(
                        "verificacao",
                        "ok",
                        f"{filtro.nome_log} | {dia.isoformat()} "
                        f"(verificação {di}/{faltando_antes}) → {item.get('arquivo')}",
                    )
                except Exception as exc:  # noqa: BLE001
                    filtro_montado = False
                    if self._garantir_sessao_viva():
                        filtro_montado = False
                    err = {
                        "filtro": filtro.id,
                        "nome_log": filtro.nome_log,
                        "dia": dia.isoformat(),
                        "fase": "verificacao",
                        "rodada": rodada,
                        "erro": f"{type(exc).__name__}: {exc}",
                    }
                    erros.append(err)
                    self._log(
                        "verificacao",
                        "error",
                        f"{err['erro']} — vai tentar de novo até completar",
                    )

                feitos += 1
                elapsed = time.time() - t0
                ainda = len(self.store.dias_faltando_janela(filtro.id, agora=agora))
                self._log(
                    "eta",
                    "ok",
                    f"Verificação {filtro.id}: restam {ainda}/{necessarios} | "
                    f"decorrido {self._fmt_eta(elapsed)}",
                )
                checkpoint["em_andamento"] = None
                self._salvar_checkpoint(checkpoint)

            faltando_depois = len(
                self.store.dias_faltando_janela(filtro.id, agora=agora)
            )
            if faltando_depois == 0:
                continue  # while recheca e retorna ok

            if faltando_depois >= faltando_antes:
                sem_progresso_seguidas += 1
                espera = pausa_s * min(sem_progresso_seguidas, 6)
                self._log(
                    "verificacao",
                    "running",
                    f"{filtro.nome_log} — sem progresso nesta rodada "
                    f"(ainda {faltando_depois}); pausa {espera:.0f}s e tenta de novo",
                )
                filtro_montado = False
                try:
                    self._acoes._resetar_form_apos_erro()  # noqa: SLF001
                except Exception:  # noqa: BLE001
                    pass
                if self._garantir_sessao_viva():
                    pass
                time.sleep(espera)
            else:
                sem_progresso_seguidas = 0
                self._log(
                    "verificacao",
                    "ok",
                    f"{filtro.nome_log} — progresso "
                    f"{faltando_antes} → {faltando_depois} faltando; continua",
                )

    def _baixar_um(
        self,
        filtro: FiltroSla,
        dia: date,
        *,
        filtro_ja_montado: bool = False,
    ) -> dict[str, Any]:
        """Consulta/exporta um dia (ou xlsx vazio com cabeçalhos se grade vazia)."""
        assert self._acoes is not None
        self._garantir_tela()
        try:
            max_ciclo = max(1, int(os.getenv("SLA_CICLO_TENTATIVAS", "3") or "3"))
        except ValueError:
            max_ciclo = 3

        ultimo: Exception | None = None
        usar_somente_datas = filtro_ja_montado
        primeira_export: datetime | None = None
        for ciclo in range(1, max_ciclo + 1):
            try:
                self._acoes.garantir_url_tela()
                if ciclo > 1:
                    self._log(
                        "filtro",
                        "running",
                        f"{filtro.nome_log} | {dia.isoformat()} — ciclo {ciclo}/{max_ciclo}: "
                        "Limpar e remontar filtro",
                    )
                    self._acoes._resetar_form_apos_erro()  # noqa: SLF001
                    time.sleep(1.0)
                    usar_somente_datas = False

                if usar_somente_datas:
                    aplicado = self._acoes.trocar_apenas_datas(dia)
                    self._log(
                        "filtro",
                        "ok",
                        f"{filtro.nome_log} | {dia.isoformat()} — só datas",
                    )
                else:
                    aplicado = self._acoes.aplicar_filtro(filtro, dia)

                tem_linhas = self._acoes.consultar()
                if not tem_linhas:
                    destino = self.store.registrar_sem_dados(
                        filtro.id, dia, motivo="grid_vazia_apos_consultar"
                    )
                    self._log(
                        "filtro",
                        "ok",
                        f"{filtro.nome_log} | {dia.isoformat()} — grade vazia; "
                        f"salvo xlsx só com cabeçalhos ({destino.name})",
                    )
                    return {
                        "filtro": filtro.id,
                        "nome_log": filtro.nome_log,
                        "dia": dia.isoformat(),
                        "aplicado": aplicado,
                        "sem_dados": True,
                        "arquivo": str(destino),
                        "ciclos": ciclo,
                        "somente_datas": bool(usar_somente_datas),
                    }

                # Snapshot da Central ANTES do Export — evita baixar o dia anterior
                linhas_antes = self._acoes._snapshot_central_detalhes("Detalhes")  # noqa: SLF001
                exportado_em = self._acoes.exportar()
                if primeira_export is None:
                    primeira_export = exportado_em
                arquivo = self._acoes.aguardar_e_baixar(
                    staging=self.store.staging_dir,
                    nome_contem="Detalhes",
                    exportado_em=exportado_em,
                    linhas_antes=linhas_antes,
                    aceitar_desde=primeira_export,
                )
                self.store.validar_arquivo_baixado(arquivo)
                if filtro.id == "mercado":
                    tiradas = self.store.excluir_cliente_d2d(arquivo)
                    if tiradas:
                        self._log(
                            "filtro",
                            "ok",
                            f"{filtro.nome_log} | {dia.isoformat()} — excluídas "
                            f"{tiradas} linhas do cliente do Mercado D2D",
                        )
                destino = self.store.registrar_download(filtro.id, dia, arquivo)
                # registrar_download já valida coluna Data == dia (senão apaga e raise)
                self._log(
                    "validacao",
                    "ok",
                    f"[Data] {filtro.nome_log} | {dia.isoformat()} — "
                    "coluna Data e a origem do pedido conferem com o filtro",
                )
                return {
                    "filtro": filtro.id,
                    "nome_log": filtro.nome_log,
                    "dia": dia.isoformat(),
                    "aplicado": aplicado,
                    "arquivo": str(destino),
                    "ciclos": ciclo,
                    "somente_datas": bool(usar_somente_datas),
                    "sem_dados": False,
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
                    self._acoes._voltar_aba_jms()  # noqa: SLF001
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
                            f"{filtro.nome_log} | {dia.isoformat()} — "
                            f"502/infra: pausa {pausa:.0f}s e remonta o filtro",
                        )
                    time.sleep(pausa)
                    self._acoes._resetar_form_apos_erro()  # noqa: SLF001
                    usar_somente_datas = False
        assert ultimo is not None
        raise ultimo

    def save(self, payload: Any) -> Path:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = self.output_dir / f"execucao_{ts}.json"
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        atual = self.output_dir / "execucao_atual.json"
        atual.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        plano = (payload or {}).get("plano") or {}
        resumo = (payload or {}).get("resumo") or {}
        linhas = [
            f"SLA Clientes / {self.SUBTEMA} — aba Detalhes",
            f"Janela: {plano.get('janela')}",
            f"Baixados: {resumo.get('baixados')}",
            f"Sem dados: {resumo.get('sem_dados')}",
            f"Erros: {resumo.get('erros')}",
            f"Duração s: {resumo.get('duracao_s')}",
            "",
            "Por filtro:",
        ]
        for fid, info in (plano.get("filtros") or {}).items():
            linhas.append(
                f"- {info.get('nome_log')} [{fid}]: "
                f"faltando={info.get('qtd_faltando')} "
                f"expirados={info.get('qtd_expirados')}"
            )
        if (payload or {}).get("erros"):
            linhas.append("")
            linhas.append("Erros:")
            for e in payload["erros"]:
                linhas.append(
                    f"- {e.get('nome_log')} {e.get('dia')}: {e.get('erro')}"
                )
        (self.output_dir / "execucao_atual.txt").write_text(
            "\n".join(linhas) + "\n", encoding="utf-8"
        )
        return target

    def cleanup(self) -> None:
        return None
