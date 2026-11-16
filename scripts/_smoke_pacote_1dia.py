"""Smoke: 1 dia do pacote problemático no Chrome já aberto."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")
os.environ["SLA_MAX_DIAS_POR_FILTRO"] = "1"

from src.auth.login_jms import LoginJms
from src.reports.sla_clientes.pacote_problematico.monitoramento import (
    SlaClientesPacoteProblematico,
)


def main() -> int:
    login = LoginJms(chrome_real=True)
    login.garantir_sessao()
    rep = SlaClientesPacoteProblematico(
        name="sla_clientes_pacote_problematico",
        data_dir=ROOT / "data",
    )
    rep.set_sessao(login)
    rep.prepare()
    payload = rep.download()
    path = rep.save(payload)
    print("resumo=", payload.get("resumo"), flush=True)
    print("faltando_final=", payload.get("faltando_final")[:5], flush=True)
    print("saved=", path, flush=True)
    print("SMOKE_OK", flush=True)
    return 0 if not payload.get("erros") else 1


if __name__ == "__main__":
    raise SystemExit(main())
