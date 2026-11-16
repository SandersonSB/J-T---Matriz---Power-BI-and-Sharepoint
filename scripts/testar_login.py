"""Teste rápido do login JMS: abre Chrome, digita usuário/senha, loga e grava log."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.auth import LoginJms
from src.core.logger import RunLogger


def main() -> int:
    logger = RunLogger(ROOT / "logs")
    logger.start_run()

    login = LoginJms(env_path=ROOT / ".env", headless=False, logger=logger)
    try:
        login.entrar()
        ok = login.esta_logado()
        logger.end_run(
            status="ok" if ok else "error",
            message=f"Teste de login finalizado. URL={login.obter_driver().current_url}",
        )
        print(f"Login OK | URL: {login.obter_driver().current_url}")
        print(f"Log salvo em: {logger.file_path}")
        input("Pressione Enter para fechar o navegador...")
        return 0 if ok else 1
    except Exception as exc:  # noqa: BLE001
        logger.end_run(status="error", message=str(exc))
        print(f"Login FALHOU: {exc}")
        print(f"Log salvo em: {logger.file_path}")
        return 1
    finally:
        login.fechar()


if __name__ == "__main__":
    raise SystemExit(main())
