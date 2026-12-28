"""Taxa de coleta no prazo — aba Detalhes, origem SHEIN, d-1.

A tela abre no Resumo. O relatório entra em Detalhes e grava o arquivo
no modelo de 29/11 (aba sheet1).
"""

from __future__ import annotations

import os
from datetime import date, datetime, time as hora
from pathlib import Path
from typing import Any

from src.reports.base import BaseReport
from src.reports.sla_shein.colunas import ABA_HANDOVER, COLUNAS_HANDOVER
from src.reports.sla_shein.comum import (
    baixar_com_verificacao,
    bruto_do_dia,
    religar_sessao,
    salvar_execucao,
)
from src.reports.sla_shein.navegador import TelaShein
from src.reports.sla_shein.plano import PREFIXO_HANDOVER, arquivo_local, pasta_local
from src.reports.sla_shein.transformar import gravar_modelo

URL = (
    "https://jmsbr.jtjms-br.com/app/businessIndicatorIndex/CollectTimelyRate"
    "?title=Taxa%20de%20coleta%20no%20prazo&moduleCode=&fineUrl="
)


class SlaSheinHandover(BaseReport):
    def __init__(self, name: str, data_dir: Path | str) -> None:
        super().__init__(name=name, data_dir=data_dir)
        self.output_dir = pasta_local(self.data_dir, PREFIXO_HANDOVER)
        self._tela: TelaShein | None = None
        self._filtros_prontos = False

    def _log(self, step: str, status: str, message: str = "") -> None:
        print(f"[{PREFIXO_HANDOVER}] {step}={status} {message}".strip(), flush=True)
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
        self._tela.abrir_aba(URL, PREFIXO_HANDOVER)
        self._tela.ir_aba("#tab-detail", "Detalhes")
        self._tela.escolher("Origem do Pedido", "SHEIN")
        self._filtros_prontos = True
        self._log("filtro", "ok", "Detalhes + origem SHEIN")
        return self._tela

    def _baixar_dia(self, dia: date) -> dict[str, Any]:
        religar_sessao(self)
        tela = self._garantir_tela()
        bruto = bruto_do_dia(self.output_dir, dia)
        tela.configurar_download(bruto)
        inicio = datetime.combine(dia, hora.min)
        fim = datetime.combine(dia, hora(23, 59, 59))
        tela.definir_periodo(inicio, fim, modo="visiveis")
        total = tela.consultar_confirmado()
        destino = arquivo_local(self.data_dir, PREFIXO_HANDOVER, dia)
        if total == 0:
            resumo = gravar_modelo([], destino, COLUNAS_HANDOVER, ABA_HANDOVER)
            self._log(
                "dia",
                "ok",
                f"{dia:%d/%m} grade vazia confirmada. Salvo zerado em {destino.name}",
            )
            return {"dia": dia.isoformat(), "total": 0, "sem_dados": True, **resumo}
        partes = [
            tela.exportar_baixar(os.getenv("SHEIN_CENTRAL_HANDOVER", "coleta"))
        ]
        resumo = gravar_modelo(partes, destino, COLUNAS_HANDOVER, ABA_HANDOVER)
        for evento in resumo["eventos"]:
            self._log("colunas", "running", f"{dia:%d/%m} {evento}")
        self._log("dia", "ok", f"{dia:%d/%m} total={total} → {destino.name}")
        return {"dia": dia.isoformat(), "total": total, "sem_dados": total == 0, **resumo}

    def download(self) -> dict[str, Any]:
        return baixar_com_verificacao(
            self.data_dir,
            PREFIXO_HANDOVER,
            self._baixar_dia,
            self._log,
            on_erro=lambda: setattr(self, "_filtros_prontos", False),
        )

    def save(self, payload: Any) -> Path:
        alvo = salvar_execucao(self.output_dir, payload)
        resumo = (payload or {}).get("resumo") or {}
        self._log(
            "save",
            "ok",
            f"baixados={resumo.get('baixados')} sem_dados={resumo.get('sem_dados')} "
            f"erros={resumo.get('erros')}",
        )
        return alvo
