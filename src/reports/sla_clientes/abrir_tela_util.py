"""Abertura resiliente de telas JMS.

O Selenium default (script timeout ~30s) estoura em páginas Element UI
lentas quando o ``prepare`` chama ``execute_script`` cedo demais.
Aqui: page_load tolerante + script timeout curto por tentativa + fallback CSS.
"""

from __future__ import annotations

import time
from typing import Callable

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

LogFn = Callable[[str, str, str], None]


def abrir_url_aguardar_form(
    driver: WebDriver,
    url: str,
    *,
    log: LogFn,
    titulo: str,
    page_load_timeout_s: float = 45.0,
    script_timeout_s: float = 8.0,
    tentativas: int = 40,
    intervalo_s: float = 0.5,
) -> None:
    log("acao", "running", f"Abrindo {titulo}")
    try:
        driver.set_page_load_timeout(page_load_timeout_s)
    except Exception:  # noqa: BLE001
        pass

    try:
        driver.get(url)
    except Exception as exc:  # noqa: BLE001
        # Página pode estar utilizável mesmo após timeout de load
        log(
            "acao",
            "running",
            f"{titulo} — page load lento ({type(exc).__name__}); seguindo",
        )

    time.sleep(2.0)

    try:
        driver.set_script_timeout(script_timeout_s)
    except Exception:  # noqa: BLE001
        pass

    n_ok = 0
    for _ in range(tentativas):
        try:
            n = driver.execute_script(
                "return document.querySelectorAll('.el-form-item').length"
            )
            if n and int(n) > 0:
                n_ok = int(n)
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(intervalo_s)

    if n_ok <= 0:
        try:
            n_ok = len(driver.find_elements(By.CSS_SELECTOR, ".el-form-item"))
        except Exception:  # noqa: BLE001
            n_ok = 0

    if n_ok <= 0:
        raise RuntimeError(
            f"Tela '{titulo}' não carregou formulário (.el-form-item) a tempo"
        )

    log("acao", "ok", f"Tela carregada ({n_ok} campos)")
