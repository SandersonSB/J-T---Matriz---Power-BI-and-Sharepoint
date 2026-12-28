"""Espera o OneDrive só no fim, depois que todos os downloads e cópias terminaram."""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from src.reports.base import BaseReport
from src.reports.sla_clientes.sharepoint.consolidar import finais_do_dia
from src.reports.sla_clientes.sharepoint.sync_local import (
    aguardar_sync_arquivos,
    classificar_sync,
    dia_local_zerado,
    dias_para_atualizar,
    dias_validacao,
    pastas_sync_padrao,
    sync_habilitado,
)
from src.reports.sla_shein.comum import dias_da_faixa, modelo
from src.reports.sla_shein.plano import (
    PREFIXO_ENTREGAS,
    PREFIXO_HANDOVER,
    PREFIXO_REMESSAS,
    arquivo_local,
    nome_que_cobre,
    pastas_shein,
)
from src.reports.sla_shein.transformar import dia_zerado


class SharepointSyncFim(BaseReport):
    """Confere as pastas e espera a nuvem. Não baixa nada do JMS."""

    requires_login = False

    def __init__(self, name: str, data_dir: Path | str) -> None:
        super().__init__(name=name, data_dir=data_dir)
        self.output_dir = self.data_dir / "sharepoint_sync_fim"
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _log(self, step: str, status: str, message: str = "") -> None:
        print(f"[sharepoint_sync_fim] {step}={status} {message}".strip(), flush=True)
        logger = getattr(self, "_run_logger", None)
        if logger is not None:
            try:
                logger.log(report=self.name, step=step, status=status, message=message)
            except Exception:  # noqa: BLE001
                pass

    def prepare(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def download(self) -> dict[str, Any]:
        if not sync_habilitado():
            self._log("sync", "ok", "Sync local desligado. Nada para esperar na nuvem.")
            return {"ok": True, "synced": [], "pending": [], "faltas": []}

        agora = datetime.now()
        ate = agora.date() - timedelta(days=1)
        faltas: list[str] = []
        esperar: list[Path] = []
        vistos: set[Path] = set()
        staging = self.data_dir / "sla_clientes" / "Sharepoint SLA Clientes"

        self._log(
            "sync",
            "running",
            "Downloads e cópias terminaram. Agora espera o OneDrive sincronizar.",
        )

        for chave, pasta in pastas_sync_padrao().items():
            dias = sorted(
                set(dias_para_atualizar(pasta, ate, chave)) | set(dias_validacao(ate))
            )
            for dia in dias:
                if dia_local_zerado(staging, chave, chave, dia) and not finais_do_dia(
                    pasta, chave, dia
                ):
                    self._log(
                        "sync",
                        "ok",
                        f"{chave} | {dia:%d/%m} zerado na pasta local; não sobe",
                    )
                    continue
                arquivos = finais_do_dia(pasta, chave, dia)
                if not arquivos:
                    faltas.append(f"{chave} {dia:%d/%m}")
                    self._log(
                        "sync",
                        "error",
                        f"{chave} | {dia:%d/%m} ainda não está na pasta",
                    )
                    continue
                for arq in arquivos:
                    self._separar(arq, esperar, vistos)

        shein = pastas_shein()
        rotulos = {
            PREFIXO_ENTREGAS: "bipagens",
            PREFIXO_REMESSAS: "gestão de remessas",
            PREFIXO_HANDOVER: "handover",
        }
        for prefixo, rotulo in rotulos.items():
            pasta = shein[prefixo]
            _colunas, aba, _coluna_data = modelo(prefixo)
            for dia in dias_da_faixa(agora):
                nome = nome_que_cobre(pasta, dia)
                if not nome:
                    if dia_zerado(arquivo_local(self.data_dir, prefixo, dia), aba):
                        self._log(
                            "sync",
                            "ok",
                            f"{rotulo} | {dia:%d/%m} zerado na pasta local; não sobe",
                        )
                        continue
                    faltas.append(f"{rotulo} {dia:%d/%m}")
                    self._log(
                        "sync",
                        "error",
                        f"{rotulo} | {dia:%d/%m} ainda não está na pasta",
                    )
                    continue
                self._separar(pasta / nome, esperar, vistos)

        sync: dict[str, Any] = {
            "ok": True,
            "synced": [],
            "pending": [],
            "errors": [],
        }
        if esperar:
            sync = aguardar_sync_arquivos(esperar, log=self._log)
        else:
            self._log("sync", "ok", "Nenhum arquivo pendente na nuvem.")

        exigir = (
            os.getenv("SHAREPOINT_SYNC_REQUIRE_OK", "true") or "true"
        ).lower() in {"1", "true", "yes", "sim"}
        if faltas or (exigir and not sync.get("ok")):
            partes: list[str] = []
            if faltas:
                partes.append("ainda falta na pasta: " + ", ".join(faltas[:8]))
            if not sync.get("ok"):
                pendentes = [
                    Path(p).name for p in (sync.get("pending") or [])
                ]
                partes.append(
                    "OneDrive ainda não confirmou: "
                    + (", ".join(pendentes[:8]) or "arquivo pendente")
                )
            raise RuntimeError("Sincronização do fim não fechou. " + " | ".join(partes))

        self._log("sync", "ok", "Nuvem confirmada. Pode gravar o CSV.")
        return {
            "ok": True,
            "faltas": faltas,
            "sync": sync,
        }

    def _separar(
        self, arquivo: Path, esperar: list[Path], vistos: set[Path]
    ) -> None:
        if not arquivo.is_file():
            return
        resolvido = arquivo.resolve()
        if resolvido in vistos:
            return
        vistos.add(resolvido)
        estado, info = classificar_sync(arquivo)
        if estado == "synced":
            self._log(
                "sync",
                "ok",
                f"já está na nuvem — {arquivo.name} — {info}",
            )
            return
        self._log(
            "sync",
            "running",
            f"ainda sem confirmação na nuvem — {arquivo.name} — {info}",
        )
        esperar.append(arquivo)
