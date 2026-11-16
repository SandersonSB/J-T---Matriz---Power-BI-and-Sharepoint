"""Smoke: detecção de grade vazia vs com dados (_grid_tem_linhas)."""
from __future__ import annotations

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager

from src.reports.sla_clientes.acoes import AcoesAgingDetalhes

HTML_VAZIO = """<!doctype html><html><body>
<div id="pane-detail">
  <div class="el-table">
    <div class="el-table__empty-block" style="width:200px;height:60px">
      <span class="el-table__empty-text">Sem dados</span>
    </div>
    <div class="el-table__body-wrapper"><table class="el-table__body"><tbody>
      <tr style="width:100px;height:20px"><td>Sem dados</td></tr>
    </tbody></table></div>
  </div>
</div></body></html>"""

HTML_COM_DADOS = """<!doctype html><html><body>
<div id="pane-detail">
  <div class="el-table">
    <div class="el-table__body-wrapper"><table class="el-table__body"><tbody>
      <tr class="el-table__row" style="width:100px;height:20px">
        <td>2026-11-12</td><td>PED123</td>
      </tr>
    </tbody></table></div>
  </div>
</div></body></html>"""


def main() -> None:
    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--window-size=1200,800")
    driver = webdriver.Chrome(
        service=Service(ChromeDriverManager().install()), options=opts
    )
    try:
        ac = AcoesAgingDetalhes(driver, log=lambda *a, **k: None)
        driver.get("data:text/html;charset=utf-8," + HTML_VAZIO.replace("\n", " "))
        vazio = ac._grid_tem_linhas()  # noqa: SLF001
        driver.get("data:text/html;charset=utf-8," + HTML_COM_DADOS.replace("\n", " "))
        cheio = ac._grid_tem_linhas()  # noqa: SLF001
        print("grid_vazio_ok=", vazio is False, "valor=", vazio)
        print("grid_com_dados_ok=", cheio is True, "valor=", cheio)
        assert vazio is False, "FALHOU: 'Sem dados' ainda conta como linha"
        assert cheio is True, "FALHOU: linha real nao detectada"
        print("GRID_JS_OK")
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
