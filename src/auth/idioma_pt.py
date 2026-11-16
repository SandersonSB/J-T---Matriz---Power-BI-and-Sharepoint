"""Garante idioma Português - BR após o login (HQ → Configurar)."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By

if TYPE_CHECKING:
    from selenium.webdriver.remote.webdriver import WebDriver

SETTING_URL = "https://jmsbr.jtjms-br.com/setting"
IDIOMA_ALVO = "Português - BR"


def _log(login, step: str, status: str, message: str = "") -> None:
    if hasattr(login, "_log"):
        login._log(step, status, message)
    else:
        print(f"[idioma_pt] {step}={status} {message}".strip())


def _abrir_menu_hq(driver: WebDriver) -> bool:
    candidatos = driver.find_elements(
        By.CSS_SELECTOR, ".network-name, .el-tooltip.network-name"
    )
    for el in candidatos:
        try:
            if el.is_displayed():
                ActionChains(driver).move_to_element(el).pause(0.15).click(el).perform()
                time.sleep(0.7)
                return True
        except Exception:  # noqa: BLE001
            continue
    return bool(
        driver.execute_script(
            """
            const el = document.querySelector('.network-name, .el-tooltip.network-name');
            if (!el) return false;
            el.click();
            return true;
            """
        )
    )


def _clicar_configurar(driver: WebDriver) -> bool:
    return bool(
        driver.execute_script(
            """
            const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
            for (const el of document.querySelectorAll(
              '.el-dropdown-menu__item, .home-menu li, .el-dropdown-menu li, .el-dropdown-menu *'
            )) {
              const t = limpar(el.innerText);
              if (t === 'configurar') { el.click(); return true; }
            }
            return false;
            """
        )
    )


def _idioma_atual(driver: WebDriver) -> dict:
    return driver.execute_script(
        """
        const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim();
        const itens = [];
        let selecionado = null;
        for (const li of document.querySelectorAll('li')) {
          const nomeEl = li.querySelector('.theme-name');
          if (!nomeEl) continue;
          const nome = limpar(nomeEl.innerText);
          if (!nome) continue;
          const flag = !!li.querySelector('.lang-icon, .iconchenggong');
          itens.push({ nome, flag });
          if (flag) selecionado = nome;
        }
        return { selecionado, itens, url: location.href };
        """
    )


def _selecionar_portugues(driver: WebDriver) -> bool:
    return bool(
        driver.execute_script(
            """
            const alvo = (arguments[0] || '').toLowerCase();
            const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
            for (const li of document.querySelectorAll('li')) {
              const nomeEl = li.querySelector('.theme-name');
              if (!nomeEl) continue;
              if (limpar(nomeEl.innerText) === alvo) {
                (nomeEl).click();
                return true;
              }
            }
            return false;
            """,
            IDIOMA_ALVO,
        )
    )


def garantir_portugues_br(login) -> dict:
    """Abre Configurar, valida/flega Português - BR e devolve o resultado."""
    driver = login.obter_driver()
    _log(login, "idioma", "running", "Validando idioma Português - BR (HQ → Configurar)")

    # Caminho rápido: ir direto em /setting
    driver.get(SETTING_URL)
    time.sleep(1.5)

    info = _idioma_atual(driver)
    if not info.get("itens"):
        # Fallback: menu HQ → Configurar
        _log(login, "idioma", "running", "Lista de idioma vazia — tentando HQ → Configurar")
        if _abrir_menu_hq(driver):
            time.sleep(0.5)
            _clicar_configurar(driver)
            time.sleep(1.5)
            info = _idioma_atual(driver)

    selecionado = info.get("selecionado")
    if selecionado == IDIOMA_ALVO:
        _log(
            login,
            "idioma",
            "ok",
            f"Idioma já em {IDIOMA_ALVO} (flag iconchenggong/lang-icon)",
        )
        return {"ok": True, "ja_estava": True, "selecionado": selecionado, **info}

    _log(
        login,
        "idioma",
        "running",
        f"Idioma atual={selecionado!r} — selecionando {IDIOMA_ALVO}",
    )
    if not _selecionar_portugues(driver):
        raise RuntimeError(
            f"Não achei a opção '{IDIOMA_ALVO}' em Configurar idioma. "
            f"Itens: {info.get('itens')}"
        )
    time.sleep(1.2)
    info2 = _idioma_atual(driver)
    if info2.get("selecionado") != IDIOMA_ALVO:
        raise RuntimeError(
            f"Falhe ao flegar '{IDIOMA_ALVO}'. Selecionado agora: {info2.get('selecionado')!r}"
        )
    _log(login, "idioma", "ok", f"Idioma ajustado para {IDIOMA_ALVO}")
    return {"ok": True, "ja_estava": False, "selecionado": IDIOMA_ALVO, **info2}

