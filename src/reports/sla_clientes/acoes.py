"""Ações de UI na aba Detalhes + Central de Downloads.

Fluxo por dia/filtro (ordem confirmada):
  Limpar → planSigns → origem → critério → tipo entrega → [cliente]
  → datas → Consultar → (espera loading) → Exportar
  → Central de Downloads → Baixar (só modal VISÍVEL)
"""

from __future__ import annotations

import os
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait

from src.reports.sla_clientes.campos import CampoNaoEncontrado
from src.reports.sla_clientes.filtros import FiltroSla

LogFn = Callable[[str, str, str], None]


def _noop_log(step: str, status: str, message: str = "") -> None:
    print(f"[sla_acoes] {step}={status} {message}".strip())


def _pausa_campo_s() -> float:
    try:
        return max(0.0, float(os.getenv("SLA_PAUSA_CAMPO_S", "2") or "0"))
    except ValueError:
        return 2.0


def _pausa_502_s() -> float:
    """Pausa após 502 / falha do servidor de arquivos (default 15s)."""
    try:
        return max(0.0, float(os.getenv("SLA_PAUSA_502_S", "15") or "15"))
    except ValueError:
        return 15.0


def marca_url(url: str) -> str:
    """Último trecho do path, sem query. Identifica a tela do JMS."""
    base = (url or "").split("?", 1)[0].rstrip("/").lower()
    if not base:
        return ""
    return base.rsplit("/", 1)[-1]


class DownloadInfraError(RuntimeError):
    """Falha de infra no download (ex.: 502 Bad Gateway no Azure)."""


class AcoesAgingDetalhes:
    """Robô de ações — usa IDs semânticos / labels já mapeados."""

    URL = (
        "https://jmsbr.jtjms-br.com/app/businessIndicatorIndex/AgingReport"
        "?title=Taxa%20de%20cumprimento%20de%20prazo&moduleCode=&fineUrl="
    )

    def __init__(self, driver: WebDriver, *, log: LogFn | None = None) -> None:
        self.driver = driver
        self.log = log or _noop_log
        self.url_tela = self.URL
        self._reabrir_tela: Callable[[], None] | None = None

    def definir_url_tela(
        self, url: str, *, reabrir: Callable[[], None] | None = None
    ) -> None:
        """Tela que a recuperação de 502/download deve reabrir. Não é sempre a taxa."""
        self.url_tela = url
        if reabrir is not None:
            self._reabrir_tela = reabrir

    # ---------- navegação ----------
    def abrir_tela(self) -> None:
        self.log("acao", "running", f"Abrindo AgingReport: {self.URL}")
        try:
            self.driver.set_page_load_timeout(45)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.driver.get(self.URL)
        except Exception as exc:  # noqa: BLE001
            self.log(
                "acao",
                "running",
                f"AgingReport — page load lento ({type(exc).__name__}); seguindo",
            )
        try:
            self.driver.set_script_timeout(8)
        except Exception:  # noqa: BLE001
            pass
        fim = time.time() + 40
        while time.time() < fim:
            try:
                if self.driver.execute_script("return document.readyState") == "complete":
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.4)
        time.sleep(2.0)

    def _reabrir_url_tela(self) -> None:
        """Reabre a URL deste relatório. A taxa usa abrir_tela; os outros, o callback."""
        url = self.url_tela or self.URL
        if self._reabrir_tela is not None and marca_url(url) != marca_url(self.URL):
            self._reabrir_tela()
            return
        self.abrir_tela()

    def garantir_url_tela(self) -> None:
        """Se a aba não está na URL deste relatório, reabre. Se continuar errada, para."""
        marca = marca_url(self.url_tela or self.URL)
        try:
            atual = self.driver.current_url or ""
        except Exception:  # noqa: BLE001
            atual = ""
        baixa = atual.lower()
        try:
            title = (self.driver.title or "").lower()
        except Exception:  # noqa: BLE001
            title = ""
        ruim = (
            not marca
            or marca not in baixa
            or "502" in title
            or "bad gateway" in title
            or "report-download" in baixa
            or "pro-jmsbr-file" in baixa
            or "datacabin" in baixa
        )
        if not ruim:
            return
        self.log(
            "acao",
            "running",
            f"URL não é a deste relatório (esperava {marca}). "
            f"Está em {atual[:180]} — reabrindo",
        )
        self._reabrir_url_tela()
        try:
            depois = (self.driver.current_url or "").lower()
        except Exception:  # noqa: BLE001
            depois = ""
        if marca not in depois:
            raise RuntimeError(
                f"URL errada depois de reabrir: esperava '{marca}', está em {depois[:180]}"
            )

    def _raiz_detalhes_js(self) -> str:
        """JS: raiz da aba Detalhes. NÃO usa .is-active — neste site os panes não têm essa classe."""
        return r"""
            (function(){
              const byId = document.querySelector('#pane-detail');
              if (byId) {
                const st = getComputedStyle(byId);
                if (st.display !== 'none') return byId;
              }
              const tab = document.querySelector('#tab-detail');
              if (tab && !tab.classList.contains('is-active')) tab.click();
              return document.querySelector('#pane-detail') || document;
            })()
        """

    def ir_aba_detalhes(self) -> None:
        ok = False
        for tentativa in range(1, 8):
            # Depois de 502 o Chrome pode estar na URL do arquivo — reabre Aging
            try:
                url = (self.driver.current_url or "").lower()
            except Exception:  # noqa: BLE001
                url = ""
            if (
                "502" in (self.driver.title or "").lower()
                or "pro-jmsbr-file" in url
                or "report-download" in url
                or "agingreport" not in url
            ):
                if tentativa >= 2:
                    self.log(
                        "acao",
                        "running",
                        "Fora do AgingReport — reabrindo tela após 502/download",
                    )
                    self.abrir_tela()
            ok = bool(
                self.driver.execute_script(
                    """
                    // Preferência absoluta: tab id=tab-detail (aba Detalhes do AgingReport)
                    const tabDetail = document.querySelector('#tab-detail');
                    if (tabDetail) {
                      if (!tabDetail.classList.contains('is-active')) tabDetail.click();
                      const pane = document.querySelector('#pane-detail');
                      if (pane && getComputedStyle(pane).display !== 'none') {
                        return (tabDetail.innerText || 'detalhes').trim();
                      }
                    }
                    const alvos = ['detalhes', 'detail', 'details', '明细', '详情'];
                    const limpar = (s) => (s || '').replace(/\\s+/g,' ').trim().toLowerCase()
                      .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                    // Só tabs DENTRO do AgingReport (evita menu lateral)
                    const root = document.querySelector('#pane-AgingReport') || document;
                    const tabs = root.querySelectorAll(
                      '.el-tabs__item,[role=tab],.el-radio-button__inner, .ns-tabs-item'
                    );
                    for (const t of tabs) {
                      const txt = limpar(t.innerText || t.textContent || '');
                      if (!txt) continue;
                      // match EXATO (não includes) — evita pegar "Indicadores..." etc.
                      if (alvos.some(a => txt === a)) {
                        t.click();
                        return txt;
                      }
                    }
                    return null;
                    """
                )
            )
            if ok:
                break
            time.sleep(1.0)
        if not ok:
            raise CampoNaoEncontrado(
                "aba_detalhes",
                descricao="Aba Detalhes",
                aba="detalhes",
                motivo="não foi possível ativar a aba",
            )
        time.sleep(1.5)
        self.log("acao", "ok", f"Aba Detalhes ativa ({ok})")

    def configurar_download_dir(self, pasta: Path) -> None:
        """Força downloads do Chrome para a pasta staging via CDP."""
        pasta = Path(pasta)
        pasta.mkdir(parents=True, exist_ok=True)
        try:
            self.driver.execute_cdp_cmd(
                "Page.setDownloadBehavior",
                {"behavior": "allow", "downloadPath": str(pasta.resolve())},
            )
            self.log("acao", "ok", f"Download dir = {pasta}")
        except Exception as exc:  # noqa: BLE001
            self.log("acao", "error", f"Não deu para setar download dir: {exc}")

    # ---------- botões ----------
    def _fechar_overlays_aviso(self) -> None:
        """Fecha aviso/modal que bloqueia a tela (ex.: 同意无异议)."""
        self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
            const wraps=[...document.querySelectorAll(
              '.el-dialog__wrapper, .el-message-box__wrapper'
            )].filter(w => {
              const st=getComputedStyle(w); const r=w.getBoundingClientRect();
              return st.display!=='none' && r.width>50 && r.height>50;
            });
            for (const w of wraps) {
              const title=limpar((w.querySelector('.el-dialog__title,.el-message-box__title')||{}).innerText||'');
              const txt=limpar(w.innerText||'');
              // não fecha Central de Downloads nem o aviso "confirmar exportação"
              if (title.includes('download') || txt.includes('documento exportado')) continue;
              if (txt.includes('centro de download') || txt.includes('exportar o arquivo') || txt.includes('uma vez exportado')) continue;
              for (const b of w.querySelectorAll('button')) {
                const t=limpar(b.innerText||'');
                if (
                  t.includes('同意') || t.includes('无异议') || t==='ok' || t==='confirmar'
                  || t.includes('fechar') || t==='close' || t.includes('确定')
                ) {
                  b.click();
                  return true;
                }
              }
              const x=w.querySelector('.el-dialog__headerbtn, .el-message-box__close');
              if (x) { x.click(); return true; }
            }
            return false;
            """
        )
        time.sleep(0.3)

    def _clicar_botao(
        self,
        *textos: str,
        campo_id: str = "botao",
        no_dialog: bool = True,
        prefer_query_class: bool = False,
    ) -> None:
        """Clica botão VISÍVEL (w/h>0). Por padrão ignora botões dentro de dialogs."""
        self._fechar_overlays_aviso()
        el = self.driver.execute_script(
            """
            const alvos = (arguments[0] || []).map(s => (s||'').toLowerCase());
            const noDialog = !!arguments[1];
            const preferQuery = !!arguments[2];
            const limpar = (s) => (s || '').replace(/\\s+/g,' ').trim().toLowerCase();
            const visivel = (el) => {
              const st = getComputedStyle(el);
              const r = el.getBoundingClientRect();
              return st.display !== 'none' && st.visibility !== 'hidden'
                && r.width > 8 && r.height > 8 && Number(st.opacity||'1') > 0.1;
            };
            const emDialog = (el) => !!(el.closest(
              '.el-dialog, .el-drawer, .el-message-box, .el-dialog__wrapper'
            ));
            const ativos = [];
            // Detalhes NÃO usa .is-active nos panes — forçar #pane-detail
            const pane = document.querySelector('#pane-detail')
              || document.querySelector('.el-tab-pane.is-active');
            const roots = pane ? [pane, document] : [document];
            const seen = new Set();
            for (const root of roots) {
              for (const b of root.querySelectorAll('button, a.el-button, [role=button]')) {
                if (seen.has(b)) continue;
                seen.add(b);
                if (!visivel(b)) continue;
                if (noDialog && emDialog(b)) continue;
                const t = limpar(b.innerText || b.getAttribute('aria-label') || '');
                const cls = (b.className||'').toString().toLowerCase();
                const inDetail = !!b.closest('#pane-detail');
                ativos.push({el:b, t, cls, inDetail});
              }
            }
            // Preferir botões DENTRO de #pane-detail
            ativos.sort((a,b) => Number(b.inDetail) - Number(a.inDetail));
            if (preferQuery || alvos.some(a => a.includes('consultar') || a.includes('query'))) {
              const q = ativos.find(x => x.cls.includes('btn-query'));
              if (q) return q.el;
            }
            for (const x of ativos) {
              if (!x.t) continue;
              for (const a of alvos) {
                if (x.t === a || x.t.includes(a)) return x.el;
              }
            }
            return null;
            """,
            list(textos),
            no_dialog,
            prefer_query_class,
        )
        if el is None:
            raise CampoNaoEncontrado(
                campo_id,
                descricao="/".join(textos),
                aba="detalhes",
                motivo="botão visível não encontrado (fora de dialog / w>0)",
            )
        self.driver.execute_script(
            "arguments[0].scrollIntoView({block:'center'});", el
        )
        time.sleep(0.15)
        try:
            ActionChains(self.driver).move_to_element(el).pause(0.05).click().perform()
            via = "actionchains"
        except Exception:  # noqa: BLE001
            try:
                el.click()
                via = "selenium"
            except Exception:  # noqa: BLE001
                self.driver.execute_script("arguments[0].click();", el)
                via = "js"
        time.sleep(0.8)
        txt = (el.text or textos[0]).strip()
        self.log("acao", "ok", f"Clicou botão: {txt} via={via}")

    def _tags_origem_detalhes(self) -> list[str]:
        """Tags reais de Origem (ignora colapso '+ N')."""
        return (
            self.driver.execute_script(
                """
                const pane = document.querySelector('#pane-detail') || document;
                const limpar = (s) => (s||'').replace(/\\s+/g,' ').trim();
                const item = [...pane.querySelectorAll('.el-form-item')].find(it => {
                  const lab = limpar((it.querySelector('.el-form-item__label')||{}).innerText||'')
                    .toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                  return lab.includes('origem de pedido') || lab.includes('origem do pedido');
                });
                if (!item) return [];
                return [...item.querySelectorAll('.el-tag')].map(t => limpar(t.innerText||''))
                  .filter(t => t && !/^\\+\\s*\\d+$/.test(t));
                """
            )
            or []
        )

    def _limpar_tags_do_campo(self, label_aliases: list[str]) -> int:
        """Clica nos X das tags de um multi-select até zerar (dentro de #pane-detail)."""
        return int(
            self.driver.execute_script(
                """
                const alvos = (arguments[0]||[]).map(s => (s||'').toLowerCase()
                  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,''));
                const limpar = (s) => (s||'').replace(/\\s+/g,' ').trim().toLowerCase()
                  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                const pane = document.querySelector('#pane-detail') || document;
                const item = [...pane.querySelectorAll('.el-form-item')].find(it => {
                  const lab = limpar((it.querySelector('.el-form-item__label')||{}).innerText||'');
                  return alvos.some(a => lab.includes(a) || a.includes(lab));
                });
                if (!item) return 0;
                let n = 0;
                for (let i = 0; i < 40; i++) {
                  const closes = [...item.querySelectorAll('.el-tag__close')].filter(c => {
                    const r = c.getBoundingClientRect();
                    return r.width > 0 || r.height > 0 || true;
                  });
                  if (!closes.length) break;
                  closes[0].click();
                  n += 1;
                }
                return n;
                """,
                label_aliases,
            )
            or 0
        )

    def limpar(self) -> None:
        """Clica Limpar no #pane-detail e garante Origem zerada (senão limpa tags manualmente)."""
        self.ir_aba_detalhes()
        self._clicar_botao("limpar", "clear", campo_id="btn_limpar", no_dialog=True)
        time.sleep(1.0)
        tags = self._tags_origem_detalhes()
        if tags:
            self.log(
                "acao",
                "running",
                f"Limpar não zerou Origem ({tags}) — removendo tags manualmente",
            )
            removidos = self._limpar_tags_do_campo(
                ["origem de pedido", "origem do pedido"]
            )
            time.sleep(0.4)
            # segunda tentativa no botão Limpar
            try:
                self._clicar_botao("limpar", "clear", campo_id="btn_limpar", no_dialog=True)
                time.sleep(0.6)
            except CampoNaoEncontrado:
                pass
            tags2 = self._tags_origem_detalhes()
            if tags2:
                removidos2 = self._limpar_tags_do_campo(
                    ["origem de pedido", "origem do pedido"]
                )
                time.sleep(0.3)
                tags2 = self._tags_origem_detalhes()
            if tags2:
                raise CampoNaoEncontrado(
                    "btn_limpar",
                    descricao="Limpar",
                    aba="detalhes",
                    motivo=f"Origem ainda com tags após Limpar: {tags2} (closes={removidos})",
                )
            self.log(
                "acao",
                "ok",
                f"Origem zerada após Limpar + remoção manual (closes={removidos})",
            )
        else:
            self.log("acao", "ok", "Limpar ok — Origem vazia")

    def _aguardar_loading(self, timeout_s: float = 90) -> None:
        """Espera sumir máscara/spinner do Element UI após Consultar."""
        fim = time.time() + timeout_s
        while time.time() < fim:
            ativo = self.driver.execute_script(
                """
                const masks = [...document.querySelectorAll(
                  '.el-loading-mask, .el-loading-spinner, .el-icon-loading'
                )];
                return masks.some(el => {
                  const st = getComputedStyle(el);
                  const r = el.getBoundingClientRect();
                  return st.display !== 'none' && st.visibility !== 'hidden'
                    && r.width > 0 && r.height > 0;
                });
                """
            )
            if not ativo:
                time.sleep(0.4)
                return
            time.sleep(0.35)
        self.log("acao", "error", "AVISO: loading ainda visível após timeout — seguindo")

    def _grid_tem_linhas(self) -> bool:
        """True só se há linha de dado real (ignora 'Sem dados' / empty block)."""
        return bool(
            self.driver.execute_script(
                """
                const root = document.querySelector('#pane-detail')
                  || document.querySelector('.el-tab-pane.is-active')
                  || document;
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();

                // Element UI: bloco explícito de vazio
                const emptyBlk = root.querySelector(
                  '.el-table__empty-block, .el-table__empty-text, .el-empty'
                );
                if (emptyBlk) {
                  const er = emptyBlk.getBoundingClientRect();
                  if (er.width > 8 && er.height > 8) {
                    const et = limpar(emptyBlk.innerText||'');
                    if (
                      !et
                      || et.includes('sem dado') || et.includes('no data')
                      || et.includes('暂无') || et.includes('nenhum')
                      || et.includes('empty')
                    ) return false;
                  }
                }

                const vazioTxt = (t) => {
                  if (!t) return true;
                  return (
                    t.includes('sem dado') || t.includes('no data')
                    || t.includes('暂无') || t.includes('nenhum registro')
                    || t === 'empty' || t.includes('sem resultado')
                  );
                };

                const rows = [...root.querySelectorAll(
                  '.el-table__body-wrapper tbody tr, .el-table__body tr'
                )].filter(tr => {
                  const r = tr.getBoundingClientRect();
                  if (r.width <= 0 || r.height <= 0) return false;
                  const t = limpar(tr.innerText||'');
                  if (!t || vazioTxt(t)) return false;
                  // linha fantasma só com placeholder
                  if (tr.classList.contains('el-table__row') === false && vazioTxt(t)) {
                    return false;
                  }
                  return true;
                });
                return rows.length > 0;
                """
            )
        )

    def consultar(self) -> bool:
        """Clica Consultar (1 retry se grade vazia). Retorna True se há linhas."""
        # Garante que não há Central/modal por cima
        self.fechar_central_downloads()
        self._fechar_overlays_aviso()
        self._clicar_botao(
            "consultar",
            "query",
            campo_id="btn_consultar",
            no_dialog=True,
            prefer_query_class=True,
        )
        time.sleep(0.8)
        self._aguardar_loading()
        tem = self._grid_tem_linhas()
        tentativa = 1
        while not tem and tentativa < 5:
            tentativa += 1
            self.log("acao", "running", f"Grade vazia após Consultar — consulta {tentativa}/5")
            self._clicar_botao(
                "consultar",
                "query",
                campo_id="btn_consultar",
                no_dialog=True,
                prefer_query_class=True,
            )
            time.sleep(0.8)
            self._aguardar_loading()
            tem = self._grid_tem_linhas()
        self.log(
            "acao",
            "ok" if tem else "running",
            f"Consulta finalizada (loading ok, grid={'sim' if tem else 'nao'})",
        )
        return bool(tem)

    def exportar(self) -> datetime:
        """Clica Exportar. Retorna o horário local do clique (âncora da Central)."""
        self._fechar_overlays_aviso()
        exportado_em = datetime.now()
        self._clicar_botao(
            "exportar",
            "export",
            campo_id="btn_exportar",
            no_dialog=True,
        )
        time.sleep(1.0)
        # O aviso "ir ao centro de download" só fecha com clique real.
        # b.click() do JS não dispensa esse message-box.
        confirmou = None
        limite_aviso = time.time() + 8
        while time.time() < limite_aviso and not confirmou:
            botao = self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
                const visivel=(el)=>{
                  const st=getComputedStyle(el); const r=el.getBoundingClientRect();
                  return st.display!=='none' && st.visibility!=='hidden' && r.width>8 && r.height>8;
                };
                const boxes=[...document.querySelectorAll('.el-message-box__wrapper')].filter(visivel);
                for (const box of boxes) {
                  const txt=limpar(box.innerText||'');
                  if (!txt.includes('export') && !txt.includes('centro de download') && !txt.includes('下载')) continue;
                  for (const b of box.querySelectorAll('button')) {
                    const t=limpar(b.innerText||'');
                    if (t==='confirmar' || t==='ok' || t==='确定' || t==='sim' || t.includes('confirm')) {
                      return b;
                    }
                  }
                }
                return null;
                """
            )
            if botao is None:
                time.sleep(0.3)
                continue
            ActionChains(self.driver).move_to_element(botao).pause(0.05).click().perform()
            confirmou = (botao.text or "confirmar").strip()
        if confirmou:
            sumiu = False
            fim_sumiu = time.time() + 6
            while time.time() < fim_sumiu:
                ainda = self.driver.execute_script(
                    """
                    const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
                    return [...document.querySelectorAll('.el-message-box__wrapper')].some(w => {
                      const st=getComputedStyle(w); const r=w.getBoundingClientRect();
                      if (st.display==='none' || r.width<50) return false;
                      const txt=limpar(w.innerText||'');
                      return txt.includes('centro de download') || txt.includes('exportar o arquivo');
                    });
                    """
                )
                if not ainda:
                    sumiu = True
                    break
                time.sleep(0.3)
            self.log(
                "acao",
                "ok" if sumiu else "running",
                f"Confirmou export: {confirmou}"
                + ("" if sumiu else " — o aviso demorou a fechar; a tarefa segue na Central"),
            )
        # Dá tempo da fila da Central receber a tarefa nova
        time.sleep(2.5)
        self.log(
            "acao",
            "ok",
            f"Export solicitado em {exportado_em.strftime('%Y-%m-%d %H:%M:%S')}",
        )
        return exportado_em

    # ---------- campos ----------
    def _pausa(self, motivo: str) -> None:
        s = _pausa_campo_s()
        if s <= 0:
            return
        self.log("acao", "running", f"Pausa {s:.0f}s após: {motivo}")
        time.sleep(s)

    def _selecionar_tipo_data(self, tipo: str = "previsao") -> None:
        """Clica 'Por data de previsão de entrega' (value=planSigns).

        Clique real no label/inner — caminho que o usuário confirmou funcionando.
        Não trava o fluxo: após o clique, segue para os próximos campos.
        """
        mapa = {"coleta": "buyOff", "entrega": "signs", "previsao": "planSigns"}
        value_exato = mapa.get(tipo, mapa["previsao"])

        # Já marcado? (somente dentro de #pane-detail)
        ja = self.driver.execute_script(
            """
            const v = arguments[0];
            const root = document.querySelector('#pane-detail') || document;
            const inp = root.querySelector(
              'input.el-radio__original[value=\"'+v+'\"], input[type=radio][value=\"'+v+'\"]'
            );
            if (!inp) return {ok:false};
            const lab = inp.closest('label.el-radio, .el-radio');
            const checked = !!(lab && lab.classList.contains('is-checked'))
              || !!(lab && lab.querySelector('.el-radio__input.is-checked'))
              || !!inp.checked;
            return {ok: checked, text: lab ? (lab.innerText||'').trim() : ''};
            """,
            value_exato,
        )
        if (ja or {}).get("ok"):
            self.log(
                "acao",
                "ok",
                f"Tipo de data já marcado: {(ja or {}).get('text') or value_exato}",
            )
            return

        texto = ""
        # Só radios da aba Detalhes
        root_els = self.driver.find_elements(By.CSS_SELECTOR, "#pane-detail")
        escopo = root_els[0] if root_els else self.driver
        labels = escopo.find_elements(By.CSS_SELECTOR, "label.el-radio")
        for lab in labels:
            try:
                if not lab.is_displayed():
                    continue
                inps = lab.find_elements(
                    By.CSS_SELECTOR, f'input.el-radio__original[value="{value_exato}"]'
                )
                if not inps:
                    continue
                inners = lab.find_elements(By.CSS_SELECTOR, ".el-radio__inner")
                alvo = inners[0] if inners else lab
                ActionChains(self.driver).move_to_element(alvo).pause(0.1).click().perform()
                texto = (lab.text or "").strip()
                break
            except Exception:  # noqa: BLE001
                continue
        if not texto:
            # fallback JS click no label (scoped)
            texto = self.driver.execute_script(
                """
                const v = arguments[0];
                const root = document.querySelector('#pane-detail') || document;
                const inp = root.querySelector(
                  'input.el-radio__original[value=\"'+v+'\"], input[type=radio][value=\"'+v+'\"]'
                );
                if (!inp) return '';
                const lab = inp.closest('label.el-radio, .el-radio') || inp;
                lab.click();
                return (lab.innerText||'').trim();
                """,
                value_exato,
            ) or value_exato

        time.sleep(0.8)
        self.log(
            "acao",
            "ok",
            f"Tipo de data = {texto or value_exato} (value={value_exato})",
        )

    _MESES_PT = (
        "janeiro",
        "fevereiro",
        "marco",
        "abril",
        "maio",
        "junho",
        "julho",
        "agosto",
        "setembro",
        "outubro",
        "novembro",
        "dezembro",
    )

    def _inputs_data_visiveis(self) -> tuple[Any, Any]:
        """Retorna (início, término) visíveis de #pane-detail — nunca Resumo/outra aba."""
        eds = self.driver.execute_script(
            """
            const limpar = (s) => (s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const root = document.querySelector('#pane-detail') || document;
            const list = [...root.querySelectorAll('.el-date-editor--date')].filter(ed => {
              const r = ed.getBoundingClientRect();
              return r.width > 0 && r.height > 0;
            });
            const map = list.map(ed => {
              const inp = ed.querySelector('input');
              return { ed, inp, ph: limpar(inp && inp.getAttribute('placeholder') || '') };
            });
            let ini = map.find(x => x.ph.includes('inicio') || x.ph.includes('start'));
            let fim = map.find(x => x.ph.includes('termino') || x.ph.includes('end'));
            if (!ini || !fim) {
              if (map.length < 2) return null;
              ini = map[0]; fim = map[1];
            }
            return [ini.inp, fim.inp];
            """
        )
        if not eds or len(eds) < 2:
            raise CampoNaoEncontrado(
                "data_inicio",
                descricao="Data de início/término",
                aba="detalhes",
                motivo="não achei os dois date-pickers visíveis",
            )
        return eds[0], eds[1]

    def _fechar_picker(self) -> None:
        try:
            from selenium.webdriver.common.keys import Keys

            ActionChains(self.driver).send_keys(Keys.ESCAPE).perform()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.15)

    def _painel_datepicker_visivel(self):
        panels = self.driver.find_elements(By.CSS_SELECTOR, ".el-picker-panel")
        for p in reversed(panels):
            try:
                if p.is_displayed():
                    return p
            except Exception:  # noqa: BLE001
                continue
        return None

    def _fechar_dropdowns_select(self) -> None:
        """Fecha dropdowns com ESC — NÃO clica no body (isso acertava outros selects, ex.: Estado=ES)."""
        try:
            ActionChains(self.driver).send_keys(Keys.ESCAPE).perform()
        except Exception:  # noqa: BLE001
            self.driver.execute_script(
                """
                document.body.dispatchEvent(new KeyboardEvent('keydown', {
                  key:'Escape', code:'Escape', keyCode:27, which:27, bubbles:true
                }));
                """
            )
        time.sleep(0.2)

    def _abrir_datepicker(self, inp) -> Any:
        self._fechar_dropdowns_select()
        self._fechar_picker()
        self.driver.execute_script(
            "arguments[0].scrollIntoView({block:'center'});", inp
        )
        time.sleep(0.2)

        editor = None
        try:
            editor = inp.find_element(
                By.XPATH,
                "./ancestor::div[contains(@class,'el-date-editor')][1]",
            )
        except Exception:  # noqa: BLE001
            editor = None

        tentativas = []
        tentativas.append(lambda: ActionChains(self.driver).move_to_element(inp).pause(0.05).click().perform())
        tentativas.append(lambda: inp.click())
        tentativas.append(
            lambda: self.driver.execute_script(
                "arguments[0].focus(); arguments[0].click();", inp
            )
        )
        if editor is not None:
            tentativas.append(
                lambda: ActionChains(self.driver)
                .move_to_element(editor)
                .pause(0.05)
                .click()
                .perform()
            )
            tentativas.append(
                lambda: self.driver.execute_script("arguments[0].click();", editor)
            )
            try:
                icon = editor.find_element(By.CSS_SELECTOR, ".el-input__prefix, .el-input__icon")
                tentativas.append(
                    lambda ic=icon: ActionChains(self.driver)
                    .move_to_element(ic)
                    .pause(0.05)
                    .click()
                    .perform()
                )
            except Exception:  # noqa: BLE001
                pass

        for tentativa in tentativas:
            try:
                tentativa()
            except Exception:  # noqa: BLE001
                continue
            fim = time.time() + 2.5
            while time.time() < fim:
                painel = self._painel_datepicker_visivel()
                if painel is not None:
                    return painel
                time.sleep(0.1)

        raise RuntimeError("Datepicker Element UI não abriu após clicar no campo")

    def _ler_cabecalho_picker(self, painel) -> tuple[int | None, int | None]:
        labels = painel.find_elements(By.CSS_SELECTOR, ".el-date-picker__header-label")
        mes = ano = None
        for lab in labels:
            txt = (lab.text or "").strip().lower()
            txt = (
                txt.replace("ç", "c")
                .replace("ã", "a")
                .replace("á", "a")
                .replace("é", "e")
            )
            if txt.isdigit() and len(txt) == 4:
                ano = int(txt)
            else:
                for i, nome in enumerate(self._MESES_PT, start=1):
                    if nome in txt or txt in nome:
                        mes = i
                        break
        return mes, ano

    def _ir_para_mes_ano(self, painel, dia: date) -> None:
        """Navega mês/ano com as setas do painel até bater com `dia`."""
        for _ in range(36):
            painel = self._painel_datepicker_visivel() or painel
            mes, ano = self._ler_cabecalho_picker(painel)
            if mes == dia.month and ano == dia.year:
                return
            if mes is None or ano is None:
                time.sleep(0.2)
                continue
            alvo = dia.year * 12 + dia.month
            atual = ano * 12 + mes
            if atual > alvo:
                btn = painel.find_elements(
                    By.CSS_SELECTOR,
                    "button.el-date-picker__prev-btn.el-icon-arrow-left",
                )
            else:
                btn = painel.find_elements(
                    By.CSS_SELECTOR,
                    "button.el-date-picker__next-btn.el-icon-arrow-right",
                )
            if not btn:
                raise RuntimeError("Setas de mês do datepicker não encontradas")
            try:
                btn[0].click()
            except Exception:  # noqa: BLE001
                self.driver.execute_script("arguments[0].click();", btn[0])
            time.sleep(0.2)
        raise RuntimeError(
            f"Não consegui navegar o calendário até {dia.month:02d}/{dia.year}"
        )

    def _clicar_dia_no_painel(self, painel, dia: date) -> None:
        """Clica o dia do MÊS ATUAL do painel (nunca prev/next; evita cair no 'today')."""
        alvo = str(dia.day)
        ok = self.driver.execute_script(
            """
            const painel = arguments[0];
            const alvo = String(arguments[1]);
            const tds = [...painel.querySelectorAll(
              'table.el-date-table td.available:not(.disabled):not(.prev-month):not(.next-month)'
            )];
            for (const td of tds) {
              const span = td.querySelector('span') || td;
              const txt = (span.textContent || td.innerText || '').trim();
              if (txt !== alvo) continue;
              // clique no span (Element UI escuta nele)
              span.click();
              return true;
            }
            return false;
            """,
            painel,
            alvo,
        )
        if ok:
            return
        # fallback Selenium
        celulas = painel.find_elements(
            By.CSS_SELECTOR,
            "table.el-date-table td.available:not(.disabled):not(.prev-month):not(.next-month)",
        )
        for td in celulas:
            texto = (td.text or "").strip()
            if texto != alvo:
                continue
            alvo_el = td
            for css in ("span", "div"):
                filhos = td.find_elements(By.CSS_SELECTOR, css)
                if filhos:
                    alvo_el = filhos[0]
                    break
            try:
                ActionChains(self.driver).move_to_element(alvo_el).pause(0.05).click().perform()
            except Exception:  # noqa: BLE001
                try:
                    alvo_el.click()
                except Exception:  # noqa: BLE001
                    self.driver.execute_script("arguments[0].click();", alvo_el)
            return
        raise RuntimeError(
            f"Dia {alvo} indisponível no calendário "
            f"(mês {dia.month:02d}/{dia.year} — pode estar disabled)"
        )

    def _escolher_data_no_calendario(self, inp, dia: date) -> str:
        """Abre o picker, escolhe o dia e confirma o value (até 3 tentativas no campo)."""
        esperado = dia.isoformat()
        ultimo = ""
        for tentativa in range(1, 4):
            painel = self._abrir_datepicker(inp)
            self._ir_para_mes_ano(painel, dia)
            painel = self._painel_datepicker_visivel() or painel
            self._clicar_dia_no_painel(painel, dia)
            time.sleep(0.4)
            valor = (inp.get_attribute("value") or "").strip()
            if valor != esperado:
                time.sleep(0.45)
                valor = (inp.get_attribute("value") or "").strip()
            if valor == esperado:
                return valor
            ultimo = valor
            self.log(
                "acao",
                "running",
                f"Data pick falhou (tentativa {tentativa}/3): "
                f"esperado {esperado}, veio '{valor}' — reabrindo calendário",
            )
            self._fechar_picker()
            time.sleep(0.35)
        raise RuntimeError(
            f"Após clicar no calendário, esperado {esperado}, veio '{ultimo}'"
        )

    def _set_datas(self, dia: date) -> None:
        """Por dia: início = término = dia, clicando no calendário Element UI."""
        valor = dia.isoformat()
        ini, _fim = self._inputs_data_visiveis()
        self.log("acao", "running", f"Abrindo calendário início → {valor}")
        v0 = self._escolher_data_no_calendario(ini, dia)
        # Rebusca: o DOM/Vue pode recriar o input após o 1º pick
        _ini2, fim = self._inputs_data_visiveis()
        self.log("acao", "running", f"Abrindo calendário término → {valor}")
        v1 = self._escolher_data_no_calendario(fim, dia)
        self._fechar_picker()
        # confirma final nos dois campos (Vue às vezes reseta o 2º)
        ini3, fim3 = self._inputs_data_visiveis()
        lidos = (
            (ini3.get_attribute("value") or "").strip(),
            (fim3.get_attribute("value") or "").strip(),
        )
        if lidos[0] != valor or lidos[1] != valor:
            raise RuntimeError(
                f"Datas não bateram após set: esperado {valor}→{valor}, "
                f"lido {lidos[0]}→{lidos[1]}"
            )
        self.log(
            "acao",
            "ok",
            f"Datas = {v0} → {v1} via=calendario-element",
        )

    def trocar_apenas_datas(self, dia: date) -> dict[str, Any]:
        """Só troca início/término — mantém origem/critério/tipo já aplicados.

        Usado no loop diário de um mesmo filtro (não faz Limpar).
        """
        self.ir_aba_detalhes()
        self._set_datas(dia)
        self._pausa("Data de início/término")
        return {
            "somente_datas": True,
            "periodo": {"inicio": dia.isoformat(), "termino": dia.isoformat()},
        }

    def _abrir_select_por_label(self, label_aliases: list[str]) -> bool:
        """Abre select SOMENTE dentro de #pane-detail (evita Resumo / outros forms)."""
        self._fechar_dropdowns_select()
        return bool(
            self.driver.execute_script(
                """
                const alvos = (arguments[0]||[]).map(s => (s||'').toLowerCase()
                  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,''));
                const limpar = (s) => (s||'').replace(/\\s+/g,' ').trim().toLowerCase()
                  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                const root = document.querySelector('#pane-detail') || document;
                for (const item of root.querySelectorAll('.el-form-item')) {
                  const lab = item.querySelector('.el-form-item__label');
                  if (!lab) continue;
                  const t = limpar(lab.innerText||'');
                  if (!alvos.some(a => t.includes(a) || a.includes(t))) continue;
                  const trigger = item.querySelector(
                    '.el-select .el-input, .el-select, .el-input__inner, .el-cascader'
                  );
                  if (trigger) {
                    trigger.scrollIntoView({block:'center'});
                    trigger.click();
                    return true;
                  }
                }
                return false;
                """,
                label_aliases,
            )
        )

    def _dropdowns_visiveis(self) -> list[Any]:
        """Elementos .el-select-dropdown realmente abertos (w/h > 0)."""
        return (
            self.driver.execute_script(
                """
                return [...document.querySelectorAll('.el-select-dropdown')].filter(dd => {
                  const st = getComputedStyle(dd);
                  const r = dd.getBoundingClientRect();
                  return st.display !== 'none' && st.visibility !== 'hidden'
                    && r.width > 8 && r.height > 8;
                });
                """
            )
            or []
        )

    def _opcoes_dropdown_visiveis(self) -> list[str]:
        return (
            self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
                const dds=[...document.querySelectorAll('.el-select-dropdown')].filter(dd => {
                  const st=getComputedStyle(dd);
                  const r=dd.getBoundingClientRect();
                  return st.display!=='none' && st.visibility!=='hidden'
                    && r.width>8 && r.height>8;
                });
                const opts=[];
                for (const dd of dds) {
                  for (const el of dd.querySelectorAll('.el-select-dropdown__item')) {
                    const st=getComputedStyle(el);
                    if (st.display==='none' || st.visibility==='hidden') continue;
                    if (el.classList.contains('is-disabled')) continue;
                    const t=limpar(el.innerText);
                    if (t) opts.push(t);
                  }
                }
                return opts;
                """
            )
            or []
        )

    def _digitar_filtro_dropdown(self, texto: str) -> bool:
        """Digita no input do select aberto (listas longas tipo Origem ~1000 itens)."""
        return bool(
            self.driver.execute_script(
                """
                const txt = arguments[0] || '';
                const dds=[...document.querySelectorAll('.el-select-dropdown')].filter(dd => {
                  const st=getComputedStyle(dd); const r=dd.getBoundingClientRect();
                  return st.display!=='none' && r.width>8 && r.height>8;
                });
                let inp = null;
                for (const dd of dds) {
                  inp = dd.querySelector('input');
                  if (inp) break;
                }
                if (!inp) {
                  const pane = document.querySelector('#pane-detail') || document;
                  inp = pane.querySelector(
                    '.el-select.is-focus input.el-select__input, '
                    + '.el-select .el-select__input, input.el-select__input'
                  );
                }
                if (!inp) return false;
                inp.focus();
                const proto = window.HTMLInputElement.prototype;
                const desc = Object.getOwnPropertyDescriptor(proto, 'value');
                if (desc && desc.set) desc.set.call(inp, txt); else inp.value = txt;
                inp.dispatchEvent(new Event('input', {bubbles:true}));
                inp.dispatchEvent(new Event('change', {bubbles:true}));
                return true;
                """,
                texto,
            )
        )

    def _clicar_opcao(self, texto: str, *, parcial: bool = False) -> bool:
        """Clica opção SOMENTE em dropdown VISÍVEL; se não achar, filtra digitando e tenta de novo."""

        def _tentar() -> bool:
            return bool(
                self.driver.execute_script(
                    """
                    const alvo = (arguments[0]||'').toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                    const parcial = !!arguments[1];
                    const limpar = (s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
                      .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                    const dds=[...document.querySelectorAll('.el-select-dropdown')].filter(dd => {
                      const st=getComputedStyle(dd);
                      const r=dd.getBoundingClientRect();
                      return st.display!=='none' && st.visibility!=='hidden'
                        && r.width>8 && r.height>8;
                    });
                    for (const dd of dds) {
                      for (const el of dd.querySelectorAll('.el-select-dropdown__item')) {
                        const st=getComputedStyle(el);
                        if (st.display==='none' || st.visibility==='hidden') continue;
                        if (el.classList.contains('is-disabled')) continue;
                        const t = limpar(el.innerText);
                        if (!t) continue;
                        if (t === alvo) { el.scrollIntoView({block:'nearest'}); el.click(); return true; }
                      }
                    }
                    if (parcial) {
                      for (const dd of dds) {
                        for (const el of dd.querySelectorAll('.el-select-dropdown__item')) {
                          const st=getComputedStyle(el);
                          if (st.display==='none' || st.visibility==='hidden') continue;
                          if (el.classList.contains('is-disabled')) continue;
                          const t = limpar(el.innerText);
                          if (t && t.includes(alvo)) {
                            el.scrollIntoView({block:'nearest'}); el.click(); return true;
                          }
                        }
                      }
                    }
                    return false;
                    """,
                    texto,
                    parcial,
                )
            )

        if _tentar():
            return True
        # listas longas (Origem): digita o texto para filtrar e tenta de novo
        if self._digitar_filtro_dropdown(texto):
            time.sleep(0.4)
            if _tentar():
                # limpa o filtro para a próxima opção do multi-select
                self._digitar_filtro_dropdown("")
                time.sleep(0.15)
                return True
            self._digitar_filtro_dropdown("")
        return False

    def _valor_select_por_label(self, label_aliases: list[str]) -> str:
        """Lê o value/texto atual de um select único em #pane-detail."""
        return (
            self.driver.execute_script(
                """
                const alvos = (arguments[0]||[]).map(s => (s||'').toLowerCase()
                  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,''));
                const limpar = (s) => (s||'').replace(/\\s+/g,' ').trim();
                const root = document.querySelector('#pane-detail') || document;
                for (const item of root.querySelectorAll('.el-form-item')) {
                  const lab = item.querySelector('.el-form-item__label');
                  if (!lab) continue;
                  const t = limpar(lab.innerText||'').toLowerCase()
                    .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                  if (!alvos.some(a => t.includes(a) || a.includes(t))) continue;
                  const inp = item.querySelector('input.el-input__inner');
                  if (inp && (inp.value||'').trim()) return (inp.value||'').trim();
                  const tags = [...item.querySelectorAll('.el-tag')]
                    .map(x => limpar(x.innerText||''))
                    .filter(x => x && !/^\\+\\s*\\d+$/.test(x));
                  if (tags.length) return tags.join('|');
                }
                return '';
                """,
                label_aliases,
            )
            or ""
        )

    def _origens_selecionadas_via_dropdown(self) -> list[str]:
        """Abre Origem e lê itens .selected do dropdown VISÍVEL (inclui colapsados +N)."""
        if not self._abrir_select_por_label(["origem de pedido", "origem do pedido"]):
            return self._tags_origem_detalhes()
        time.sleep(0.45)
        selecionados = (
            self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
                const dds=[...document.querySelectorAll('.el-select-dropdown')].filter(dd => {
                  const st=getComputedStyle(dd); const r=dd.getBoundingClientRect();
                  return st.display!=='none' && r.width>8 && r.height>8;
                });
                const out=[];
                for (const dd of dds) {
                  for (const el of dd.querySelectorAll(
                    '.el-select-dropdown__item.selected, .el-select-dropdown__item.is-selected'
                  )) {
                    const t=limpar(el.innerText);
                    if (t) out.push(t);
                  }
                }
                return out;
                """
            )
            or []
        )
        self._fechar_dropdown()
        return list(selecionados)

    def _fechar_dropdown(self) -> None:
        """Fecha select aberto só com ESC (body.click poluía Estado de Origem etc.)."""
        self._fechar_dropdowns_select()
        time.sleep(0.15)

    def _limpar_select_por_label(self, label_aliases: list[str]) -> bool:
        """Limpa um select único (ex.: Estado de Origem) via ícone X / clear do Element UI."""
        return bool(
            self.driver.execute_script(
                """
                const alvos = (arguments[0]||[]).map(s => (s||'').toLowerCase()
                  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,''));
                const limpar = (s) => (s||'').replace(/\\s+/g,' ').trim().toLowerCase()
                  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                const pane = document.querySelector('#pane-detail') || document;
                const item = [...pane.querySelectorAll('.el-form-item')].find(it => {
                  const lab = limpar((it.querySelector('.el-form-item__label')||{}).innerText||'');
                  return alvos.some(a => lab.includes(a) || a.includes(lab));
                });
                if (!item) return false;
                const inp = item.querySelector('input.el-input__inner');
                const val = (inp && inp.value || '').trim();
                const tags = item.querySelectorAll('.el-tag__close');
                if (!val && !tags.length) return true;
                // multi: fecha tags
                tags.forEach(t => t.click());
                // single: ícone clear (aparece no hover)
                const sel = item.querySelector('.el-select');
                if (sel) {
                  sel.dispatchEvent(new MouseEvent('mouseenter', {bubbles:true}));
                  const clear = item.querySelector(
                    '.el-icon-circle-close, .el-select__caret + .el-icon-circle-close, '
                    + 'i.el-input__icon.el-icon-circle-close, .el-input__clear'
                  );
                  if (clear) { clear.click(); return true; }
                }
                // fallback: limpa value + eventos
                if (inp) {
                  const desc = Object.getOwnPropertyDescriptor(
                    window.HTMLInputElement.prototype, 'value'
                  );
                  if (desc && desc.set) desc.set.call(inp, ''); else inp.value = '';
                  inp.dispatchEvent(new Event('input', {bubbles:true}));
                  inp.dispatchEvent(new Event('change', {bubbles:true}));
                }
                return true;
                """,
                label_aliases,
            )
        )

    _CAMPOS_GEO_VAZIOS = (
        ("estado de origem",),
        ("municipio de origem", "município de origem"),
        ("regional de origem",),
        ("nome da base de origem", "base de origem"),
        ("estado de destino",),
        ("municipio de destino", "município de destino"),
        ("regional de destino",),
        ("nome da base destino", "base destino", "base de destino"),
    )

    def _garantir_campos_geo_vazios(self) -> None:
        """Estado/Município/Regional/Base não entram nos filtros SLA — devem ficar vazios."""
        sujos: list[str] = []
        for aliases in self._CAMPOS_GEO_VAZIOS:
            atual = self._valor_select_por_label(list(aliases))
            if not atual:
                continue
            self._limpar_select_por_label(list(aliases))
            time.sleep(0.15)
            ainda = self._valor_select_por_label(list(aliases))
            if ainda:
                sujos.append(f"{aliases[0]}={ainda}")
        if sujos:
            raise CampoNaoEncontrado(
                "geo_filters",
                descricao="Estado/Município/Regional/Base",
                aba="detalhes",
                motivo="campos geo não deveriam estar preenchidos: " + ", ".join(sujos),
            )

    def selecionar_multi(
        self,
        label_aliases: list[str],
        valores: list[str],
        *,
        campo_id: str,
        obrigatorios: bool = True,
    ) -> dict[str, Any]:
        """Zera tags, abre select (multi) e marca APENAS os valores exatos; valida o resultado."""
        # 1) remove qualquer seleção residual (ex.: KRAUS sobrando do Limpar falho)
        n_clear = self._limpar_tags_do_campo(label_aliases)
        if n_clear:
            self.log("acao", "running", f"{campo_id}: removeu {n_clear} tag(s) residual(is)")
            time.sleep(0.35)

        if not self._abrir_select_por_label(label_aliases):
            raise CampoNaoEncontrado(
                campo_id,
                descricao=label_aliases[0],
                aba="detalhes",
                motivo="select não abriu pelo label (#pane-detail)",
            )
        time.sleep(0.5)
        disponiveis = self._opcoes_dropdown_visiveis()
        ok_list: list[str] = []
        missing: list[str] = []
        for v in valores:
            if self._clicar_opcao(v):
                ok_list.append(v)
                time.sleep(0.2)
            else:
                missing.append(v)
        self._fechar_dropdown()
        time.sleep(0.35)

        if obrigatorios and missing:
            raise CampoNaoEncontrado(
                campo_id,
                descricao=label_aliases[0],
                aba="detalhes",
                motivo=(
                    f"valores não encontrados no dropdown VISÍVEL: {missing}. "
                    f"Disponíveis amostra: {disponiveis[:40]}"
                ),
            )

        # 2) valida conjunto final == esperado (sem extras tipo KRAUS)
        atuais: list[str] = []
        eh_origem = campo_id == "origem_pedido" or any(
            "origem" in (a or "").lower() for a in label_aliases
        )
        if eh_origem:
            atuais = self._origens_selecionadas_via_dropdown()
            esperado = {x.casefold() for x in ok_list}
            veio = {x.casefold() for x in atuais}
            extras = sorted(veio - esperado)
            faltam = sorted(esperado - veio)
            if extras or faltam:
                self.log(
                    "acao",
                    "running",
                    f"{campo_id}: seleção divergente atuais={atuais} esperado={ok_list} "
                    f"— corrigindo (extras={extras}, faltam={faltam})",
                )
                self._limpar_tags_do_campo(label_aliases)
                time.sleep(0.3)
                if not self._abrir_select_por_label(label_aliases):
                    raise CampoNaoEncontrado(
                        campo_id,
                        descricao=label_aliases[0],
                        aba="detalhes",
                        motivo="select não reabriu na correção",
                    )
                time.sleep(0.4)
                ok_list = []
                for v in valores:
                    if self._clicar_opcao(v):
                        ok_list.append(v)
                        time.sleep(0.2)
                self._fechar_dropdown()
                time.sleep(0.3)
                atuais = self._origens_selecionadas_via_dropdown()
                veio = {x.casefold() for x in atuais}
                esperado = {x.casefold() for x in valores}
                extras = sorted(veio - esperado)
                faltam = sorted(esperado - veio)
                if extras or faltam:
                    raise CampoNaoEncontrado(
                        campo_id,
                        descricao=label_aliases[0],
                        aba="detalhes",
                        motivo=(
                            f"após correção ainda divergente: atuais={atuais} "
                            f"esperado={list(valores)} extras={extras} faltam={faltam}"
                        ),
                    )

        return {
            "selecionados": ok_list,
            "faltando": missing,
            "disponiveis": disponiveis,
            "confirmados": atuais,
        }

    def selecionar_unico(
        self,
        label_aliases: list[str],
        valor: str,
        *,
        campo_id: str,
    ) -> None:
        if not self._abrir_select_por_label(label_aliases):
            raise CampoNaoEncontrado(
                campo_id,
                descricao=label_aliases[0],
                aba="detalhes",
                motivo="select não abriu (#pane-detail)",
            )
        time.sleep(0.45)
        if not self._dropdowns_visiveis():
            # reabre se o click não abriu de fato
            self._abrir_select_por_label(label_aliases)
            time.sleep(0.45)
        if not self._clicar_opcao(valor):
            amostra = self._opcoes_dropdown_visiveis()[:40]
            self._fechar_dropdown()
            raise CampoNaoEncontrado(
                campo_id,
                descricao=label_aliases[0],
                aba="detalhes",
                motivo=(
                    f"opção {valor!r} não encontrada no dropdown VISÍVEL. "
                    f"Amostra: {amostra}"
                ),
            )
        time.sleep(0.35)
        self._fechar_dropdown()
        time.sleep(0.25)
        atual = self._valor_select_por_label(label_aliases)
        if atual.casefold() != valor.casefold():
            # tenta de novo uma vez
            self.log(
                "acao",
                "running",
                f"{campo_id}: após clique ficou {atual!r}, esperado {valor!r} — retentando",
            )
            if not self._abrir_select_por_label(label_aliases):
                raise CampoNaoEncontrado(
                    campo_id,
                    descricao=label_aliases[0],
                    aba="detalhes",
                    motivo=f"não reabriu; valor atual={atual!r}",
                )
            time.sleep(0.4)
            if not self._clicar_opcao(valor):
                self._fechar_dropdown()
                raise CampoNaoEncontrado(
                    campo_id,
                    descricao=label_aliases[0],
                    aba="detalhes",
                    motivo=f"retentativa falhou; valor atual={atual!r}",
                )
            time.sleep(0.35)
            self._fechar_dropdown()
            atual = self._valor_select_por_label(label_aliases)
            if atual.casefold() != valor.casefold():
                raise CampoNaoEncontrado(
                    campo_id,
                    descricao=label_aliases[0],
                    aba="detalhes",
                    motivo=(
                        f"UI não aplicou {valor!r} (ficou {atual!r}). "
                        "Clique em dropdown oculto era o bug antigo — agora validamos."
                    ),
                )
        self.log("acao", "ok", f"{campo_id} = {valor} (confirmado={atual})")

    def _selecionar_cliente_codigo(self, codigo: str) -> str:
        """Busca cliente por código (value Vue) — o texto da opção é o NOME da empresa.

        Ex.: J0086031854 → label 'EBAZAR.COM.BR. LTDA' (value=J0086031854).
        Digitação real (send_keys) para disparar remote search do Element UI.
        """
        self._fechar_dropdowns_select()
        if not self._abrir_select_por_label(
            ["nome de cliente", "cliente/codigo", "cliente/código"]
        ):
            raise CampoNaoEncontrado(
                "cliente",
                descricao="Nome de cliente/Código",
                aba="detalhes",
                motivo="campo não encontrado",
            )
        time.sleep(0.35)

        inp = self.driver.execute_script(
            """
            const pane = document.querySelector('#pane-detail') || document;
            const item = [...pane.querySelectorAll('.el-form-item')].find(it => {
              const t = (it.querySelector('.el-form-item__label')?.innerText || '')
                .toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
              return t.includes('nome de cliente') || t.includes('cliente/codigo');
            });
            if (!item) return null;
            let inp = item.querySelector('input.el-select__input');
            if (!inp) {
              item.querySelector('.el-select')?.click();
              inp = item.querySelector('input.el-select__input');
            }
            return inp || item.querySelector('input.el-input__inner');
            """
        )
        if inp is None:
            raise CampoNaoEncontrado(
                "cliente",
                descricao="Nome de cliente/Código",
                aba="detalhes",
                motivo="input de busca do cliente não encontrado",
            )

        try:
            ActionChains(self.driver).move_to_element(inp).click().perform()
            time.sleep(0.1)
            inp.send_keys(Keys.CONTROL, "a")
            inp.send_keys(Keys.BACKSPACE)
            time.sleep(0.1)
            inp.send_keys(codigo)
        except Exception:  # noqa: BLE001
            # fallback JS + InputEvent
            self.driver.execute_script(
                """
                const inp = arguments[0], cod = arguments[1];
                inp.focus();
                const desc = Object.getOwnPropertyDescriptor(
                  window.HTMLInputElement.prototype, 'value'
                );
                if (desc && desc.set) desc.set.call(inp, cod); else inp.value = cod;
                inp.dispatchEvent(new InputEvent('input', {
                  bubbles:true, inputType:'insertText', data:cod
                }));
                """,
                inp,
                codigo,
            )

        # Espera remote search e clica pelo value Vue (== código)
        escolhido = None
        amostra: list[str] = []
        fim = time.time() + 10.0
        while time.time() < fim:
            time.sleep(0.4)
            hit = self.driver.execute_script(
                """
                const cod = (arguments[0]||'').trim();
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
                const dds=[...document.querySelectorAll('.el-select-dropdown')].filter(dd=>{
                  const st=getComputedStyle(dd); const r=dd.getBoundingClientRect();
                  return st.display!=='none' && r.width>8 && r.height>8;
                });
                const amostra=[];
                for (const dd of dds) {
                  for (const el of dd.querySelectorAll('.el-select-dropdown__item')) {
                    const st=getComputedStyle(el);
                    if (st.display==='none' || st.visibility==='hidden') continue;
                    if (el.classList.contains('is-disabled')) continue;
                    const label = limpar(el.innerText);
                    if (label) amostra.push(label);
                    let value = null;
                    const k = Object.keys(el).find(x => x.startsWith('__vue'));
                    if (k) {
                      try {
                        const v = el[k];
                        value = v.value ?? v.$options?.propsData?.value ?? null;
                      } catch (e) {}
                    }
                    if (value != null && String(value).trim() === cod) {
                      el.scrollIntoView({block:'nearest'});
                      el.click();
                      return {ok:true, label, value:String(value), amostra};
                    }
                  }
                }
                // se a busca filtrou a 1 opção "empresa" (não lista de critério), clica nela
                const critMarkers = ['CAINIAOHANGZHOU','Temu_LM','MERCADO DESAFIO'];
                for (const dd of dds) {
                  const opts=[...dd.querySelectorAll('.el-select-dropdown__item')].filter(el=>{
                    const st=getComputedStyle(el);
                    return st.display!=='none' && !el.classList.contains('is-disabled');
                  });
                  const labels=opts.map(el=>limpar(el.innerText)).filter(Boolean);
                  const pareceCrit = critMarkers.some(m => labels.includes(m));
                  if (!pareceCrit && opts.length === 1) {
                    const el=opts[0];
                    const label=limpar(el.innerText);
                    el.click();
                    return {ok:true, label, value:null, amostra:labels, via:'unico_filtrado'};
                  }
                }
                return {ok:false, amostra:amostra.slice(0,20)};
                """,
                codigo,
            )
            if hit and hit.get("ok"):
                escolhido = hit.get("label") or codigo
                self.log(
                    "acao",
                    "ok",
                    f"cliente = {codigo} → {escolhido}"
                    + (f" via={hit.get('via')}" if hit.get("via") else ""),
                )
                time.sleep(0.3)
                self._fechar_dropdown()
                return str(escolhido)
            amostra = list(hit.get("amostra") or []) if hit else []

        self._fechar_dropdown()
        raise CampoNaoEncontrado(
            "cliente",
            descricao="Nome de cliente/Código",
            aba="detalhes",
            motivo=(
                f"código {codigo} não encontrado no dropdown (value Vue). "
                f"Amostra: {amostra}"
            ),
        )

    def _resetar_form_apos_erro(self) -> None:
        """Fecha overlays/picker/dropdown e Limpa o formulário Detalhes do zero."""
        try:
            self._voltar_aba_jms()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.fechar_central_downloads()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._fechar_overlays_aviso()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._fechar_picker()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._fechar_dropdowns_select()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.ir_aba_detalhes()
            self.limpar()
        except Exception as exc:  # noqa: BLE001
            self.log("acao", "error", f"Reset/Limpar após erro falhou: {exc}")
            try:
                self.abrir_tela()
                self.ir_aba_detalhes()
                self.limpar()
            except Exception as exc2:  # noqa: BLE001
                self.log(
                    "acao",
                    "error",
                    f"Reset após reabrir Aging também falhou: {exc2}",
                )

    def _aplicar_filtro_uma_vez(self, filtro: FiltroSla, dia: date) -> dict[str, Any]:
        """Uma passagem completa: Limpar → campos → datas."""
        self.ir_aba_detalhes()
        self._pausa("aba Detalhes")
        self.limpar()
        self._pausa("Limpar")
        # Limpar do site às vezes deixa Estado/geo sujos; body.click antigo também poluía
        self._garantir_campos_geo_vazios()
        resultado: dict[str, Any] = {"filtro": filtro.id, "dia": dia.isoformat()}

        # 1) Por data de previsão de entrega
        self._selecionar_tipo_data(getattr(filtro, "tipo_data", "previsao") or "previsao")
        resultado["tipo_data"] = getattr(filtro, "tipo_data", "previsao")
        self._pausa("Por data de previsão de entrega")

        # 2) Origem do pedido
        if filtro.origem_vazia:
            # Site NÃO tem opção "(vazio)" — após Limpar a Origem já fica sem tags.
            self.log("acao", "running", "Origem do pedido = VAZIO (deixar sem seleção)")
            tags = self._tags_origem_detalhes()
            if tags:
                self._limpar_tags_do_campo(["origem de pedido", "origem do pedido"])
                time.sleep(0.3)
                tags = self._tags_origem_detalhes()
            if tags:
                raise CampoNaoEncontrado(
                    "origem_pedido",
                    descricao="Origem de Pedido",
                    aba="detalhes",
                    motivo=f"origem deveria ficar vazia, mas tags={tags}",
                )
            resultado["origem_vazia"] = True
            self.log("acao", "ok", "Origem do pedido = VAZIO (confirmado sem tags)")
            self._pausa("Origem do pedido (vazio)")
        elif filtro.origem_todos_menos is not None:
            resultado["origem_modo"] = "todos_menos"
            resultado.update(self._origem_todos_menos(filtro))
            self._pausa("Origem do pedido (J&T)")
        elif filtro.origens:
            sel = self.selecionar_multi(
                ["origem de pedido", "origem do pedido"],
                list(filtro.origens),
                campo_id="origem_pedido",
            )
            resultado["origens"] = sel
            self.log("acao", "ok", f"origem_pedido = {sel.get('selecionados')}")
            self._pausa("Origem do pedido")

        # 3) Critério de pontualidade
        if filtro.criterio_pontualidade:
            self.selecionar_unico(
                ["criterios de pontualidade", "critérios de pontualidade"],
                filtro.criterio_pontualidade,
                campo_id="criterios_pontualidade",
            )
            resultado["criterio"] = filtro.criterio_pontualidade
            self._pausa("Critério de pontualidade")

        # 4) Tipo de entrega
        tipo_ent = getattr(filtro, "tipo_entrega", None) or "Tentativa de entrega"
        self.selecionar_unico(
            ["tipo de entrega"],
            tipo_ent,
            campo_id="tipo_entrega",
        )
        resultado["tipo_entrega"] = tipo_ent
        self._pausa("Tipo de entrega")

        # 5) Cliente (antes das datas — evita qualquer reset no período)
        if filtro.cliente_codigo:
            escolhido = self._selecionar_cliente_codigo(filtro.cliente_codigo)
            resultado["cliente"] = filtro.cliente_codigo
            resultado["cliente_label"] = escolhido
            self._pausa("Cliente")

        # Revalida geo (cliente/ESC/dropdowns não podem ter setado Estado=ES etc.)
        self._garantir_campos_geo_vazios()

        # 6) Datas por último (depois de tudo que pode re-renderizar o form)
        self._set_datas(dia)
        resultado["periodo"] = {"inicio": dia.isoformat(), "termino": dia.isoformat()}
        self._pausa("Data de início/término")

        self.log("filtro", "ok", f"Filtros aplicados: {filtro.nome_log}")
        return resultado

    def aplicar_filtro(
        self,
        filtro: FiltroSla,
        dia: date,
        *,
        max_tentativas: int | None = None,
    ) -> dict[str, Any]:
        """Aplica filtros; se falhar (ex.: data), Limpa tudo e tenta de novo."""
        if max_tentativas is None:
            try:
                max_tentativas = max(
                    1, int(os.getenv("SLA_FILTRO_TENTATIVAS", "3") or "3")
                )
            except ValueError:
                max_tentativas = 3

        self.log(
            "filtro",
            "running",
            f"{filtro.nome_log} | dia={dia.isoformat()} (até {max_tentativas} tentativa(s))",
        )
        ultimo: BaseException | None = None
        for tentativa in range(1, max_tentativas + 1):
            try:
                if tentativa > 1:
                    self.log(
                        "filtro",
                        "running",
                        f"Retentativa {tentativa}/{max_tentativas}: "
                        "Limpar tudo e reaplicar filtros",
                    )
                    self._resetar_form_apos_erro()
                    time.sleep(0.8)
                resultado = self._aplicar_filtro_uma_vez(filtro, dia)
                if tentativa > 1:
                    resultado["retentativas"] = tentativa
                return resultado
            except Exception as exc:  # noqa: BLE001
                ultimo = exc
                self.log(
                    "filtro",
                    "error",
                    f"Tentativa {tentativa}/{max_tentativas} falhou: "
                    f"{type(exc).__name__}: {exc}",
                )
                if tentativa < max_tentativas:
                    self._resetar_form_apos_erro()
                    time.sleep(1.0)
        assert ultimo is not None
        raise ultimo

    def _origem_todos_menos(self, filtro: FiltroSla) -> dict[str, Any]:
        """Filtro J&T (rápido e estável):

        1) Clica **Todos** (seleciona todas as origens do site de uma vez)
        2) Filtra marketplaces em AgingReportDetail.orderSource (códigos Dxxx)

        Origem nova no site entra automaticamente via Todos.
        NÃO setar ElSelect.value/$emit — isso zera as tags na tela.
        """
        self._limpar_tags_do_campo(["origem de pedido", "origem do pedido"])
        time.sleep(0.3)
        if not self._abrir_select_por_label(["origem de pedido", "origem do pedido"]):
            raise CampoNaoEncontrado(
                "origem_pedido",
                descricao="Origem de Pedido",
                aba="detalhes",
                motivo="select não abriu (filtro J&T)",
            )
        time.sleep(0.5)

        excluir = [x for x in (filtro.origem_todos_menos or ())]
        contem = [x for x in (filtro.origem_excluir_contem or ())]

        # Passo 1: clicar "Todos"
        clicou_todos = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
            const dds=[...document.querySelectorAll('.el-select-dropdown')].filter(dd=>{
              const st=getComputedStyle(dd); const r=dd.getBoundingClientRect();
              return st.display!=='none' && r.width>8 && r.height>8;
            });
            dds.sort((a,b)=>b.querySelectorAll('.el-select-dropdown__item').length
              - a.querySelectorAll('.el-select-dropdown__item').length);
            const dd=dds[0];
            if (!dd) return false;
            const todos=[...dd.querySelectorAll('.el-select-dropdown__item')].find(el =>
              limpar(el.innerText).toLowerCase() === 'todos'
            );
            if (!todos) return false;
            todos.scrollIntoView({block:'nearest'});
            todos.click();
            return true;
            """
        )
        if not clicou_todos:
            self._fechar_dropdown()
            raise CampoNaoEncontrado(
                "origem_pedido",
                descricao="Origem de Pedido",
                aba="detalhes",
                motivo="opção 'Todos' não encontrada no dropdown",
            )
        time.sleep(0.9)
        self.log("acao", "ok", "Origem J&T: clicou 'Todos' (selecionou tudo)")

        # Passo 2: filtrar marketplaces no AgingReportDetail.orderSource
        # (NÃO setar ElSelect.value / $emit — isso zera as tags na tela)
        resultado = self.driver.execute_script(
            """
            const excluir = (arguments[0]||[]).map(s => (s||'').toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').trim());
            const contem = (arguments[1]||[]).map(s => (s||'').toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').trim());
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
            const norm=(s)=>limpar(s).toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const deveExcluir=(n)=>{
              if (!n) return true;
              if (n === 'todos' || n === '订单来源' || n === 'all') return true;
              if (excluir.includes(n)) return true;
              return contem.some(c => c && n.includes(c));
            };

            const pane=document.querySelector('#pane-detail') || document;
            const item=[...pane.querySelectorAll('.el-form-item')].find(it=>{
              const t=limpar((it.querySelector('.el-form-item__label')||{}).innerText||'');
              return /origem de pedido/i.test(t);
            });
            if (!item) return {ok:false, motivo:'sem_item'};
            const selRoot=item.querySelector('.el-select');
            if (!selRoot) return {ok:false, motivo:'sem_select'};

            const k0=Object.keys(selRoot).find(x=>x.startsWith('__vue'));
            if (!k0) return {ok:false, motivo:'sem_vue'};
            let detail=null;
            let cur=selRoot[k0];
            for (let i=0;i<14 && cur;i++) {
              if ((cur.$options && cur.$options.name) === 'AgingReportDetail') {
                detail = cur; break;
              }
              cur = cur.$parent;
            }
            if (!detail) return {ok:false, motivo:'sem_AgingReportDetail'};

            const dds=[...document.querySelectorAll('.el-select-dropdown')].filter(dd=>{
              const st=getComputedStyle(dd); const r=dd.getBoundingClientRect();
              return st.display!=='none' && r.width>8 && r.height>8;
            });
            dds.sort((a,b)=>b.querySelectorAll('.el-select-dropdown__item').length
              - a.querySelectorAll('.el-select-dropdown__item').length);
            const dd=dds[0];
            if (!dd) return {ok:false, motivo:'sem_dropdown'};

            const valueToLabel={};
            const removeValues=new Set(['']);
            const excluidasLabels=[];
            let pairs_n=0;
            for (const el of dd.querySelectorAll('.el-select-dropdown__item')) {
              const label=limpar(el.innerText);
              if (!label) continue;
              pairs_n += 1;
              let value=null;
              const k=Object.keys(el).find(x=>x.startsWith('__vue'));
              if (k) {
                try { value = el[k].value; } catch (e) {}
              }
              if (value !== null && value !== undefined) valueToLabel[String(value)] = label;
              if (!deveExcluir(norm(label))) continue;
              excluidasLabels.push(label);
              if (value !== null && value !== undefined) removeValues.add(String(value));
            }

            const before = (detail.orderSource || []).slice();
            const keep = before.filter(v => !removeValues.has(String(v)));
            const keepFinal = keep.length
              ? keep
              : Object.keys(valueToLabel)
                  .filter(v => v && !removeValues.has(String(v))
                    && !deveExcluir(norm(valueToLabel[v]||'')));

            detail.orderSource = keepFinal.slice();
            if (detail.$data) detail.$data.orderSource = keepFinal.slice();
            try {
              const elSelect = selRoot[k0];
              if (typeof elSelect.setSelected === 'function') elSelect.setSelected();
            } catch (e) {}
            if (typeof detail.$forceUpdate === 'function') detail.$forceUpdate();

            const after = Array.isArray(detail.orderSource) ? detail.orderSource.slice() : [];
            const afterLabels = after.map(v => valueToLabel[String(v)] || String(v));
            return {
              ok: true,
              pairs_n,
              before_n: before.length,
              after_n: after.length,
              excluidas_n: excluidasLabels.length,
              excluidas_amostra: excluidasLabels.slice(0, 40),
              mantidas_amostra: afterLabels.slice(0, 20),
              vazou: afterLabels.filter(l => deveExcluir(norm(l||''))).slice(0, 20)
            };
            """,
            excluir,
            contem,
        )
        self._fechar_dropdown()
        time.sleep(0.45)

        tags_info = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
            const pane=document.querySelector('#pane-detail') || document;
            const item=[...pane.querySelectorAll('.el-form-item')].find(it=>{
              const t=limpar((it.querySelector('.el-form-item__label')||{}).innerText||'');
              return /origem de pedido/i.test(t);
            });
            if (!item) return {tags:[], n:0};
            const tags=[...item.querySelectorAll('.el-tag')].map(t=>limpar(t.innerText));
            return {tags, n:tags.length};
            """
        )

        if not resultado or not resultado.get("ok"):
            raise CampoNaoEncontrado(
                "origem_pedido",
                descricao="Origem de Pedido",
                aba="detalhes",
                motivo=f"falha ao aplicar Todos - marketplaces: {resultado}",
            )
        if resultado.get("vazou"):
            raise CampoNaoEncontrado(
                "origem_pedido",
                descricao="Origem de Pedido",
                aba="detalhes",
                motivo=f"marketplaces ainda no value após exclusão: {resultado.get('vazou')}",
            )
        if (resultado.get("after_n") or 0) < 10:
            raise CampoNaoEncontrado(
                "origem_pedido",
                descricao="Origem de Pedido",
                aba="detalhes",
                motivo=(
                    f"poucas origens restantes ({resultado.get('after_n')}); "
                    f"before={resultado.get('before_n')} pairs={resultado.get('pairs_n')}"
                ),
            )
        if not tags_info or (tags_info.get("n") or 0) < 1:
            raise CampoNaoEncontrado(
                "origem_pedido",
                descricao="Origem de Pedido",
                aba="detalhes",
                motivo=(
                    f"Origem ficou visualmente vazia após exclusão "
                    f"(value={resultado.get('after_n')}, tags={tags_info})"
                ),
            )

        self.log(
            "acao",
            "ok",
            f"Origem J&T: Todos → removeu {resultado.get('excluidas_n')} marketplaces → "
            f"{resultado.get('after_n')} mantidas (antes={resultado.get('before_n')}; "
            f"tags={tags_info.get('tags')})",
        )
        return {
            "modo": "todos_depois_remover_via_AgingReportDetail.orderSource",
            "origens_disponiveis_n": resultado.get("pairs_n"),
            "antes_n": resultado.get("before_n"),
            "origens_mantidas_n": resultado.get("after_n"),
            "origens_excluidas_n": resultado.get("excluidas_n"),
            "origens_excluidas_amostra": resultado.get("excluidas_amostra"),
            "origens_mantidas_amostra": resultado.get("mantidas_amostra"),
            "tags": (tags_info or {}).get("tags"),
        }

    # ---------- Central de Downloads ----------
    def _dialog_central_js(self) -> str:
        """JS helper: pega o wrapper VISÍVEL da Central (não o .el-dialog fantasma)."""
        return """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
            const wraps = [...document.querySelectorAll('.el-dialog__wrapper')].filter(w => {
              const st = getComputedStyle(w);
              const r = w.getBoundingClientRect();
              return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 50 && r.height > 50;
            });
            const wrap = wraps.find(w => {
              const t = limpar((w.querySelector('.el-dialog__title')||{}).innerText || w.innerText || '');
              return t.includes('download') || t.includes('documento exportado') || t.includes('下载')
                || t.includes('exportar detalh') || t.includes('tempo de exporta');
            }) || wraps.find(w => {
              const tx = limpar(w.innerText||'');
              return tx.includes('download') || tx.includes('exportar detalh') || tx.includes('tempo de exporta');
            }) || null;
            return wrap;
        """

    def _central_esta_aberta(self) -> bool:
        return bool(
            self.driver.execute_script(
                "const wrap = (function(){ "
                + self._dialog_central_js()
                + " })(); return !!wrap;"
            )
        )

    def abrir_central_downloads(self) -> None:
        # Botão é toggle: se já estiver aberta, NÃO clicar de novo (fecha).
        if not self._central_esta_aberta():
            self._clicar_botao(
                "central de downloads",
                "download center",
                campo_id="btn_central_downloads",
            )
            time.sleep(1.6)
        if not self._central_esta_aberta():
            # só 1 retry — segundo clique no toggle fecharia o modal
            time.sleep(0.8)
            if not self._central_esta_aberta():
                self._clicar_botao(
                    "central de downloads",
                    "download center",
                    campo_id="btn_central_downloads",
                )
                time.sleep(1.6)
        # Consultar dentro do modal para atualizar fila
        self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
            const wrap = (function(){ """
            + self._dialog_central_js()
            + """ })();
            if (!wrap) return false;
            for (const b of wrap.querySelectorAll('button')) {
              if (limpar(b.innerText).includes('consultar')) { b.click(); return true; }
            }
            return false;
            """
        )
        time.sleep(1.2)
        aberta = self._central_esta_aberta()
        self.log(
            "acao",
            "ok" if aberta else "error",
            "Central de Downloads aberta"
            if aberta
            else "Central NÃO abriu (toggle/overlay)",
        )

    def fechar_central_downloads(self) -> None:
        self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
            const wrap = (function(){ """
            + self._dialog_central_js()
            + """ })();
            if (!wrap) return false;
            const closeBtn = wrap.querySelector(
              '.el-dialog__headerbtn, .el-dialog__close, button.el-dialog__headerbtn'
            );
            if (closeBtn) { closeBtn.click(); return true; }
            for (const b of wrap.querySelectorAll('button')) {
              const t = limpar(b.innerText || b.getAttribute('aria-label') || '');
              if (t === 'close' || t.includes('fechar')) { b.click(); return true; }
            }
            return false;
            """
        )
        time.sleep(0.5)

    def _snapshot_central_detalhes(self, nome_contem: str = "Detalhes") -> list[str]:
        """Textos das linhas Detalhes já existentes na Central (antes do Export)."""
        try:
            self.abrir_central_downloads()
            rows = self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
                const wrap = (function(){ """
                + self._dialog_central_js()
                + """ })();
                if (!wrap) return [];
                const alvo = (arguments[0]||'').toLowerCase();
                return [...wrap.querySelectorAll('.el-table__body-wrapper tbody tr, .el-table__body tr')]
                  .map(tr => limpar(tr.innerText))
                  .filter(txt => {
                    const t = txt.toLowerCase();
                    if (!t) return false;
                    if (alvo && (t.includes(alvo) || t.includes('detalhe'))) return true;
                    return t.includes('taxa de cumprimento');
                  });
                """,
                nome_contem,
            )
            self.fechar_central_downloads()
            return list(rows or [])
        except Exception:  # noqa: BLE001
            try:
                self.fechar_central_downloads()
            except Exception:  # noqa: BLE001
                pass
            return []

    def aguardar_e_baixar(
        self,
        *,
        staging: Path,
        timeout_s: float = 600,
        nome_contem: str = "Detalhes",
        exportado_em: datetime | None = None,
        linhas_antes: list[str] | None = None,
        aceitar_desde: datetime | None = None,
    ) -> Path:
        """Na Central: baixa a tarefa desta tentativa do dia.

        O clique mais recente fica no topo. Se a linha de baixo (export
        anterior da mesma tentativa) já está Concluída, baixa essa — não
        espera a de cima. Linha anterior ao primeiro export deste dia
        continua ignorada. Processando trava e espera no máximo 20 min;
        os 90s só valem quando nenhuma tarefa desta tentativa apareceu.
        "Na fila" é a fila compartilhada de vários usuários: trava nessa
        linha e espera, sem clicar em Exportar de novo.
        """
        staging = Path(staging)
        staging.mkdir(parents=True, exist_ok=True)
        antes = {p.name for p in staging.iterdir() if p.is_file()}
        # Folga: relógio do site pode atrasar 1–2s em relação ao clique
        if exportado_em is None:
            exportado_em = datetime.now()
        # Piso = primeiro export desta tentativa do dia. Refazer o clique
        # não pode fazer o robô ignorar a linha de baixo que já concluiu.
        piso_em = exportado_em
        if aceitar_desde is not None and aceitar_desde <= exportado_em:
            piso_em = aceitar_desde
        min_ts = (exportado_em.timestamp() - 5) * 1000  # JS Date ms
        piso_ts = (piso_em.timestamp() - 5) * 1000
        min_iso = exportado_em.strftime("%Y-%m-%d %H:%M:%S")
        fingerprints_antes = list(linhas_antes or [])
        tarefa_esperada = ""  # ID da linha Em andamento desta rodada
        andamento_desde: float | None = None
        try:
            sem_tarefa_max_s = max(
                30.0, float(os.getenv("SLA_CENTRAL_SEM_TAREFA_S", "90") or "90")
            )
        except ValueError:
            sem_tarefa_max_s = 90.0
        sem_tarefa_desde: float | None = None
        # "Na fila" é fila de vários usuários. Exportar de novo só piora.
        try:
            fila_max_s = max(
                timeout_s,
                float(os.getenv("SLA_CENTRAL_FILA_MAX_S", "1200") or "1200"),
            )
        except ValueError:
            fila_max_s = max(timeout_s, 1200.0)
        fila_desde: float | None = None
        relogio_processando = False

        self.abrir_central_downloads()
        fim = time.time() + timeout_s
        ultimo_log = ""
        self.log(
            "acao",
            "running",
            f"Central: aguardando tarefa nova (>= {min_iso}"
            + (
                f", aceita concluída desde {piso_em:%Y-%m-%d %H:%M:%S}"
                if (exportado_em - piso_em).total_seconds() > 2
                else ""
            )
            + f"), ignorando {len(fingerprints_antes)} linha(s) anteriores",
        )
        while time.time() < fim:
            # refresh consultar no modal VISÍVEL
            self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
                const wrap = (function(){ """
                + self._dialog_central_js()
                + """ })();
                if (!wrap) return false;
                for (const b of wrap.querySelectorAll('button')) {
                  if (limpar(b.innerText).includes('consultar')) { b.click(); return true; }
                }
                return false;
                """
            )
            time.sleep(1.0)
            info = self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
                const wrap = (function(){ """
                + self._dialog_central_js()
                + """ })();
                if (!wrap) return {ok:false, motivo:'sem_dialog'};
                const rows = [...wrap.querySelectorAll('.el-table__body-wrapper tbody tr, .el-table__body tr')];
                const alvo = (arguments[0]||'').toLowerCase();
                const minTs = Number(arguments[1]) || 0;
                const antesSet = new Set(arguments[2] || []);
                const esperada = (arguments[3]||'').toString();
                const pisoTs = Number(arguments[4]) || minTs;
                // Usa o PRIMEIRO horário da linha (= início da tarefa).
                // O 2º horário (Sucesso em …) não deve decidir o match.
                const scoreTs = (txt) => {
                  const m = txt.match(/(\\d{4}-\\d{2}-\\d{2})[ T](\\d{2}:\\d{2}:\\d{2})/);
                  if (m) return Date.parse(m[1] + 'T' + m[2]) || 0;
                  const m2 = txt.match(/(\\d{4}-\\d{2}-\\d{2})\\s+(\\d{2}:\\d{2}:\\d{2})/);
                  if (m2) return Date.parse(m2[1] + 'T' + m2[2]) || 0;
                  return 0;
                };
                // ID tipo 2026111316103302122516 — trava no export desta rodada
                const taskId = (txt) => {
                  const m = txt.match(/\\b(20\\d{16,})\\b/);
                  return m ? m[1] : '';
                };
                const ehDetalhe = (txt) => {
                  const t = txt.toLowerCase();
                  if (!t) return false;
                  if (alvo && (t.includes(alvo) || t.includes('detalhe'))) return true;
                  return t.includes('taxa de cumprimento');
                };
                // Antes do primeiro export deste dia: nunca baixar.
                // Entre o primeiro export e o clique mais recente: a linha
                // de baixo já pode estar Concluída — essa a gente baixa.
                const ehDestaTentativa = (txt, ts) => {
                  if (ts && ts >= pisoTs) return true;
                  if (!ts && !antesSet.has(txt)) return true;
                  return false;
                };
                const candidatas = rows.filter(tr => ehDetalhe(limpar(tr.innerText)));
                const ordenadas = candidatas.slice().sort((a,b) =>
                  scoreTs(limpar(b.innerText)) - scoreTs(limpar(a.innerText))
                );

                let andamentoNovo = null;
                let andamentoTid = '';
                let andamentoFila = false;
                let grandeNovo = null;
                let antigaConcluida = null;
                for (const tr of ordenadas) {
                  const txt = limpar(tr.innerText);
                  const ts = scoreTs(txt);
                  const tid = taskId(txt);
                  const estado = txt.toLowerCase();
                  const concluido = estado.includes('conclu') || estado.includes('completed')
                    || estado.includes('sucesso') || estado.includes('success')
                    || estado.includes('成功');
                  const grande = estado.includes('过大') || estado.includes('arquivo grande');
                  const naFila = estado.includes('na fila') || estado.includes('em fila');
                  const andamento = estado.includes('andamento') || estado.includes('progress')
                    || estado.includes('process') || estado.includes('进行') || estado.includes('não inici')
                    || estado.includes('nao inici') || estado.includes('waiting') || naFila;

                  if (!ehDestaTentativa(txt, ts)) {
                    if (concluido && !antigaConcluida) antigaConcluida = txt.slice(0,180);
                    continue; // anterior a esta tentativa do dia — NÃO baixar
                  }
                  if (esperada && tid && tid !== esperada && !concluido) continue;
                  if (grande) { grandeNovo = txt.slice(0,220); continue; }
                  if (!concluido) {
                    if (andamento && !andamentoNovo) {
                      andamentoNovo = txt.slice(0,220);
                      andamentoTid = tid || (ts ? ('ts:' + ts) : '');
                      andamentoFila = naFila;
                    }
                    continue;
                  }
                  // Concluída desta tentativa. Se a de cima ainda processa,
                  // a de baixo pronta é baixada aqui (varredura segue).
                  const anterior = !!(ts && minTs && ts < minTs);
                  const linhasDoBody = [...tr.parentElement.querySelectorAll('tr')];
                  const idx = linhasDoBody.indexOf(tr);
                  const fixa = wrap.querySelector('.el-table__fixed-right .el-table__body');
                  const trFixa = (fixa && idx >= 0) ? fixa.querySelectorAll('tr')[idx] : null;
                  const ops = trFixa || tr.querySelector('td:last-child') || tr;
                  const btns = [...ops.querySelectorAll('button, a, i, span, .el-button, [class*=download], [class*=Download]')];
                  for (const b of btns) {
                    const t = limpar(
                      (b.innerText || '') + ' ' + (b.getAttribute('title') || '') + ' ' + (b.className || '')
                    ).toLowerCase();
                    if (
                      t.includes('baixar') || t.includes('download') || t.includes('xiazai')
                      || t.includes('el-icon-download')
                    ) {
                      b.click();
                      return {ok:true, row: txt.slice(0,220), via: anterior ? 'btn_tentativa_anterior' : 'btn_desta_export', ts, task_id: tid};
                    }
                  }
                  if (btns.length) {
                    btns[0].click();
                    return {ok:true, row: txt.slice(0,220), via: anterior ? 'btn_tentativa_anterior' : 'first_op_desta_export', ts, task_id: tid};
                  }
                  return {ok:false, motivo:'sem_botao_baixar', first: txt.slice(0,220)};
                }
                if (grandeNovo) return {ok:false, motivo:'arquivo_grande', row: grandeNovo};
                if (andamentoNovo) {
                  return {
                    ok:false,
                    motivo:'aguardando_nova',
                    first: andamentoNovo,
                    task_id: andamentoTid,
                    na_fila: andamentoFila,
                  };
                }
                return {
                  ok:false,
                  motivo:'aguardando_nova',
                  first: antigaConcluida
                    ? ('ignora antiga: ' + antigaConcluida)
                    : (rows[0] ? limpar(rows[0].innerText).slice(0,220) : 'sem linhas')
                };
                """,
                nome_contem,
                min_ts,
                fingerprints_antes,
                tarefa_esperada,
                piso_ts,
            )
            if info and info.get("task_id") and not tarefa_esperada:
                tarefa_esperada = str(info.get("task_id") or "")
                if tarefa_esperada:
                    sem_tarefa_desde = None
                    self.log(
                        "acao",
                        "running",
                        f"Central: travado no ID da tarefa {tarefa_esperada}",
                    )
            if info and info.get("na_fila"):
                agora = time.time()
                if fila_desde is None:
                    fila_desde = agora
                    self.log(
                        "acao",
                        "running",
                        "Central: Na fila de vários usuários. "
                        "Sem novo export; aguardando esta tarefa.",
                    )
                if agora - fila_desde >= fila_max_s:
                    self.fechar_central_downloads()
                    raise TimeoutError(
                        f"Export de {min_iso} segue Na fila há "
                        f"{fila_max_s:.0f}s. Não criei outra exportação."
                    )
                # A fila pode passar de 10 min. Enquanto o status for Na fila,
                # o prazo não estoura e o ciclo não clica em Exportar de novo.
                fim = agora + 60
                relogio_processando = False
            elif tarefa_esperada and fila_desde is not None and not relogio_processando:
                fim = time.time() + timeout_s
                relogio_processando = True
                self.log(
                    "acao",
                    "running",
                    "Central: saiu da fila. Aguardando concluir, sem novo export.",
                )
            elif tarefa_esperada and info and info.get("motivo") == "aguardando_nova":
                agora = time.time()
                if andamento_desde is None:
                    andamento_desde = agora
                    self.log(
                        "acao",
                        "running",
                        "Central: tarefa em andamento. Aguardando concluir, sem novo export.",
                    )
                if agora - andamento_desde >= fila_max_s:
                    self.fechar_central_downloads()
                    raise TimeoutError(
                        f"Export de {min_iso} segue em andamento há "
                        f"{fila_max_s:.0f}s. Não criei outra exportação."
                    )
                fim = agora + 60
            if info and info.get("ok"):
                via = str(info.get("via") or "")
                if "anterior" in via:
                    self.log(
                        "acao",
                        "ok",
                        "Download da tentativa anterior "
                        f"(a de baixo já estava pronta): {info.get('row')}",
                    )
                else:
                    self.log(
                        "acao",
                        "ok",
                        f"Download acionado (desta export): {info.get('row')}",
                    )
                try:
                    path = self._esperar_arquivo_novo(staging, antes, timeout_s=180)
                except DownloadInfraError:
                    try:
                        self.fechar_central_downloads()
                    except Exception:  # noqa: BLE001
                        pass
                    raise
                self.fechar_central_downloads()
                return path
            if info and info.get("motivo") == "arquivo_grande":
                self.fechar_central_downloads()
                raise RuntimeError(f"Export falhou (arquivo grande): {info.get('row')}")
            # Modal fechou sozinho / perdeu foco — reabre e segue aguardando
            if info and info.get("motivo") == "sem_dialog":
                self.log(
                    "acao",
                    "running",
                    "Central: modal sumiu (sem_dialog) — reabrindo Central de Downloads",
                )
                # NÃO chamar fechar antes: o botão é toggle e o fechar+abrir
                # pode deixar o modal fechado (duplo clique).
                time.sleep(0.4)
                try:
                    self.abrir_central_downloads()
                except Exception as exc:  # noqa: BLE001
                    self.log(
                        "acao",
                        "error",
                        f"Central: falha ao reabrir após sem_dialog: {exc}",
                    )
                time.sleep(0.8)
                continue

            first = str((info or {}).get("first") or "")
            # Export clicou e a tarefa desta rodada não apareceu.
            # Vale para "sem linhas" e para "ignora antiga". Se já travou
            # um ID em andamento, espera o prazo longo (timeout_s).
            sem_tarefa = (
                not tarefa_esperada
                and bool(info)
                and info.get("motivo") == "aguardando_nova"
            )
            if sem_tarefa:
                if sem_tarefa_desde is None:
                    sem_tarefa_desde = time.time()
                    self.log(
                        "acao",
                        "running",
                        "Central sem tarefa nova. "
                        f"Se continuar assim por {sem_tarefa_max_s:.0f}s, "
                        "fecha e refaz consulta + exportar.",
                    )
                elif time.time() - sem_tarefa_desde >= sem_tarefa_max_s:
                    self.fechar_central_downloads()
                    self.log(
                        "acao",
                        "error",
                        "Central sem tarefa nova há "
                        f"{sem_tarefa_max_s:.0f}s ({first or 'sem linhas'}). "
                        "Refaz o processo.",
                    )
                    raise TimeoutError(
                        f"Export de {min_iso} não gerou tarefa nova na Central "
                        f"em {sem_tarefa_max_s:.0f}s ({first or 'sem linhas'}). "
                        "Remonta e tenta de novo."
                    )
            else:
                sem_tarefa_desde = None

            msg = f"Central: {info.get('motivo')} | {first}"
            if msg != ultimo_log:
                self.log("acao", "running", msg[:240])
                ultimo_log = msg
            time.sleep(3.0)

        self.fechar_central_downloads()
        raise TimeoutError(
            f"Timeout aguardando Concluído da export de {min_iso} "
            "(não baixou tarefa antiga)"
        )

    def _voltar_aba_jms(self) -> None:
        """Fecha abas 502 / download e volta à URL deste relatório.

        A URL esperada é ``url_tela`` (a taxa, por padrão). Pacote, ticket,
        ressarcimento e conclusão apontam a deles: uma página que não é
        AgingReport não é motivo para abrir a taxa.
        """
        marca = marca_url(self.url_tela or self.URL)
        try:
            handles = list(self.driver.window_handles)
        except Exception:  # noqa: BLE001
            self.garantir_url_tela()
            return
        if not handles:
            self.garantir_url_tela()
            return

        def _eh_502(url: str, title: str, src: str) -> bool:
            return (
                "502" in title
                or "bad gateway" in title
                or "bad gateway" in src
                or "502 bad gateway" in src
                or "microsoft-azure-application-gateway" in src
            )

        def _eh_download_file(url: str) -> bool:
            return (
                "report-download" in url
                or "pro-jmsbr-file" in url
                or "datacabin" in url
            )

        manter: str | None = None
        prefer: str | None = None
        for h in list(handles):
            try:
                self.driver.switch_to.window(h)
                url = (self.driver.current_url or "").lower()
                title = (self.driver.title or "").lower()
                src = ""
                try:
                    src = (self.driver.page_source or "")[:4000].lower()
                except Exception:  # noqa: BLE001
                    src = ""
                if _eh_502(url, title, src) or _eh_download_file(url):
                    # Só fecha se ainda existe outra janela
                    if len(self.driver.window_handles) > 1:
                        self.driver.close()
                    continue
                if marca and marca in url:
                    prefer = h
                if "jtjms-br.com" in url and manter is None:
                    manter = h
            except Exception:  # noqa: BLE001
                continue

        try:
            restam = list(self.driver.window_handles)
            alvo = None
            if prefer and prefer in restam:
                alvo = prefer
            elif manter and manter in restam:
                alvo = manter
            elif restam:
                alvo = restam[0]
            if alvo:
                self.driver.switch_to.window(alvo)
            url_agora = (self.driver.current_url or "").lower()
            title_agora = (self.driver.title or "").lower()
            src_agora = ""
            try:
                src_agora = (self.driver.page_source or "")[:2000].lower()
            except Exception:  # noqa: BLE001
                pass
            precisa_reabrir = (
                _eh_502(url_agora, title_agora, src_agora)
                or _eh_download_file(url_agora)
                or not marca
                or marca not in url_agora
            )
            if precisa_reabrir:
                self.log(
                    "acao",
                    "running",
                    f"Fora da URL deste relatório (esperava {marca}) — reabrindo",
                )
                self._reabrir_url_tela()
            self.garantir_url_tela()
        except RuntimeError:
            raise
        except Exception:  # noqa: BLE001
            try:
                self._reabrir_url_tela()
            except Exception:  # noqa: BLE001
                pass
            self.garantir_url_tela()

    def _detectar_502_no_browser(self) -> bool:
        """True se alguma aba mostra 502 Bad Gateway do download de arquivo."""
        try:
            handles = list(self.driver.window_handles)
            atual = self.driver.current_window_handle
        except Exception:  # noqa: BLE001
            return False
        achou = False
        for h in handles:
            try:
                self.driver.switch_to.window(h)
                url = (self.driver.current_url or "").lower()
                title = (self.driver.title or "").lower()
                if "502" in title or "bad gateway" in title:
                    achou = True
                    break
                if "report-download" in url or "pro-jmsbr-file" in url:
                    try:
                        src = (self.driver.page_source or "")[:5000].lower()
                    except Exception:  # noqa: BLE001
                        src = ""
                    if (
                        "502" in title
                        or "bad gateway" in src
                        or "microsoft-azure-application-gateway" in src
                    ):
                        achou = True
                        break
            except Exception:  # noqa: BLE001
                continue
        try:
            if atual in self.driver.window_handles:
                self.driver.switch_to.window(atual)
        except Exception:  # noqa: BLE001
            pass
        return achou

    @staticmethod
    def _arquivo_parece_html_502(path: Path) -> bool:
        try:
            if path.stat().st_size > 200_000:
                return False
            raw = path.read_bytes()[:8000]
        except Exception:  # noqa: BLE001
            return False
        low = raw.lower()
        return (
            b"502 bad gateway" in low
            or b"bad gateway" in low
            or b"microsoft-azure-application-gateway" in low
            or (b"<html" in low and b"502" in low)
        )

    def _esperar_arquivo_novo(
        self, staging: Path, antes: set[str], timeout_s: float = 180
    ) -> Path:
        fim = time.time() + timeout_s
        while time.time() < fim:
            if self._detectar_502_no_browser():
                self.log(
                    "acao",
                    "error",
                    "Download 502 Bad Gateway (servidor de arquivos JMS/Azure)",
                )
                self._voltar_aba_jms()
                raise DownloadInfraError(
                    "Download 502 Bad Gateway no servidor de arquivos JMS"
                )
            atuais = [p for p in staging.iterdir() if p.is_file()]
            # ignora .crdownload / .tmp
            prontos = [
                p
                for p in atuais
                if p.name not in antes
                and not p.name.endswith(".crdownload")
                and not p.name.endswith(".tmp")
                and not p.name.endswith(".part")
            ]
            if prontos:
                # pega o mais recente
                prontos.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                time.sleep(0.8)
                escolhido = prontos[0]
                if self._arquivo_parece_html_502(escolhido):
                    try:
                        escolhido.unlink(missing_ok=True)
                    except Exception:  # noqa: BLE001
                        pass
                    self._voltar_aba_jms()
                    raise DownloadInfraError(
                        "Download veio como HTML 502 Bad Gateway (arquivo inválido)"
                    )
                return escolhido
            time.sleep(0.5)
        self._voltar_aba_jms()
        raise TimeoutError(f"Arquivo não apareceu em {staging}")

