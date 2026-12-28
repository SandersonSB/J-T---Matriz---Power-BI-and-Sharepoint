"""Ações de UI — Consulta sobre a conclusão do sistema (endQuery).

Fluxo por dia (mesmo esquema do pacote problemático):
  Limpar → Número da Remessa (marcado) → Tipo de horário = Data de finalização
  → datas 00:00:00 / 23:59:59 → Consultar → Exportar → Central → Baixar
  Próximo dia: só troca datas.
"""

from __future__ import annotations

import time
from datetime import date, datetime
from typing import Any, Callable

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from src.reports.sla_clientes.acoes import AcoesAgingDetalhes, DownloadInfraError
from src.reports.sla_clientes.abrir_tela_util import abrir_url_aguardar_form
from src.reports.sla_clientes.campos import CampoNaoEncontrado
from src.reports.sla_clientes.conclusao_sistema.campos import (
    CATALOGO,
    dump_bruto_para_tela,
    resolver_dump,
)
from src.reports.sla_clientes.conclusao_sistema.dump_js import DUMP_JS

LogFn = Callable[[str, str, str], None]

TIPO_HORARIO_FINALIZACAO = "Data de finalização"
# Texto real na Central (export 2026-11-16): "完结件导出"
CENTRAL_NOME = "完结件导出"


def _noop(step: str, status: str, message: str = "") -> None:
    print(f"[conclusao_sistema] {step}={status} {message}".strip())


class AcoesConclusaoSistema:
    """Robô da tela endQuery."""

    URL = (
        "https://jmsbr.jtjms-br.com/app/serviceQualityIndex/endQuery"
        "?title=Consulta%20sobre%20a%20conclus%C3%A3o%20do%20sistema"
        "&moduleCode=&fineUrl="
    )

    def __init__(self, driver: WebDriver, *, log: LogFn | None = None) -> None:
        self.driver = driver
        self.log = log or _noop
        self._central = AcoesAgingDetalhes(driver, log=self.log)
        self._central.definir_url_tela(self.URL, reabrir=self.abrir_tela)

    def configurar_download_dir(self, pasta) -> None:
        self._central.configurar_download_dir(pasta)

    def abrir_tela(self) -> None:
        abrir_url_aguardar_form(
            self.driver,
            self.URL,
            log=self.log,
            titulo="Consulta sobre a conclusão do sistema",
        )

    def dump_tela(self) -> dict[str, Any]:
        dump = self.driver.execute_script(DUMP_JS)
        if not isinstance(dump, dict):
            raise RuntimeError(f"dump_tela falhou: {dump!r}")
        return dump

    def mapear_campos(self) -> dict[str, Any]:
        dump = self.dump_tela()
        resolvido = resolver_dump(dump)
        return {
            "dump": dump,
            "tela": dump_bruto_para_tela(dump),
            "resolvido": resolvido,
            "catalogo_ids": [c.id for c in CATALOGO],
        }

    def _esc(self) -> None:
        try:
            ActionChains(self.driver).send_keys(Keys.ESCAPE).perform()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.15)

    def _aguardar_loading(self, timeout_s: float = 90) -> None:
        fim = time.time() + timeout_s
        while time.time() < fim:
            loading = self.driver.execute_script(
                """
                const els=[...document.querySelectorAll(
                  '.el-loading-mask, .el-loading-spinner, .el-loading-parent--relative > .el-loading-mask'
                )];
                return els.some(e => {
                  const st=getComputedStyle(e); const r=e.getBoundingClientRect();
                  return st.display!=='none' && st.visibility!=='hidden'
                    && r.width>2 && r.height>2;
                });
                """
            )
            if not loading:
                return
            time.sleep(0.35)
        self.log("acao", "running", "Loading ainda visível após timeout — seguindo")

    def _clicar_botao(self, *textos: str, campo_id: str = "botao") -> None:
        el = self.driver.execute_script(
            """
            const alvos=(arguments[0]||[]).map(s=>(s||'').toLowerCase());
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
            const visivel=(el)=>{
              const st=getComputedStyle(el); const r=el.getBoundingClientRect();
              return st.display!=='none' && st.visibility!=='hidden'
                && r.width>8 && r.height>8;
            };
            const emDialog=(el)=>!!(el.closest(
              '.el-dialog, .el-drawer, .el-message-box, .el-dialog__wrapper'
            ));
            // Prefere botão do formulário (não grade / importações longas)
            const candidatos=[];
            for (const b of document.querySelectorAll('button, a.el-button, [role=button]')) {
              if (!visivel(b) || emDialog(b)) continue;
              const t=limpar(b.innerText || b.getAttribute('aria-label') || '');
              if (!t) continue;
              for (const a of alvos) {
                if (t===a || (a.length>=6 && t.includes(a)) || (a.length<6 && t===a)) {
                  candidatos.push({b, t, top:b.getBoundingClientRect().top});
                  break;
                }
              }
            }
            if (!candidatos.length) return null;
            candidatos.sort((x,y)=>x.top-y.top);
            // 'exportar' exato no topo (evita 'importação')
            for (const c of candidatos) {
              if (alvos.includes('exportar') && c.t==='exportar') return c.b;
            }
            return candidatos[0].b;
            """,
            list(textos),
        )
        if el is None:
            raise CampoNaoEncontrado(
                campo_id,
                descricao="/".join(textos),
                motivo="botão visível não encontrado",
            )
        self.driver.execute_script(
            "arguments[0].scrollIntoView({block:'center'});", el
        )
        time.sleep(0.1)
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
        self.log("acao", "ok", f"Clicou botão: {textos[0]} via={via}")

    def limpar(self) -> None:
        self._esc()
        self._clicar_botao("limpar", "clear", campo_id="btn_limpar")
        time.sleep(0.8)
        self.log("acao", "ok", "Limpar ok")

    def marcar_numero_remessa(self) -> None:
        """Garante radio 'Número da Remessa' marcado (padrão da tela)."""
        ok = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            for (const rad of document.querySelectorAll('label.el-radio, .el-radio')) {
              const t=limpar(rad.innerText||'');
              if (!t.includes('numero da remessa')) continue;
              if (rad.classList.contains('is-checked')) return {ok:true, ja:true};
              const inp=rad.querySelector('input');
              try { rad.click(); } catch(e) {}
              if (inp) { try { inp.click(); } catch(e) {} }
              return {ok:true, ja:false};
            }
            return {ok:false};
            """
        )
        if not ok or not ok.get("ok"):
            raise CampoNaoEncontrado(
                "radio_numero_remessa",
                descricao="Número da Remessa",
                motivo="radio não encontrado",
            )
        self.log(
            "acao",
            "ok",
            "Número da Remessa marcado"
            + (" (já estava)" if ok.get("ja") else ""),
        )

    def _set_datetime(self, placeholder_part: str, valor: str) -> None:
        """String ``yyyy-MM-dd HH:mm:ss`` no Vue — nunca Date (quebra LocalDateTime)."""
        campo_api = (
            "startTime"
            if "inicio" in (placeholder_part or "").casefold()
            else "endTime"
        )
        ok = self.driver.execute_script(
            """
            const alvo=(arguments[0]||'').toLowerCase().normalize('NFD')
              .replace(/[\\u0300-\\u036f]/g,'');
            const valor=arguments[1]||'';
            const campoApi=arguments[2]||'';
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            if (/T|Z/i.test(valor)) return {ok:false, motivo:'valor_iso_proibido'};
            const eds=[...document.querySelectorAll(
              '.el-date-editor--datetime, .el-date-editor'
            )];
            for (const ed of eds) {
              const inp=ed.querySelector('input.el-input__inner');
              if (!inp) continue;
              const ph=limpar(inp.getAttribute('placeholder')||'');
              if (!ph.includes(alvo)) continue;
              ed.scrollIntoView({block:'center'});
              let root = ed.__vue__;
              if (!root) {
                for (const el of [ed, ...ed.querySelectorAll('*')]) {
                  if (el.__vue__) { root = el.__vue__; break; }
                }
              }
              let picker = root;
              while (picker) {
                const nome = (picker.$options && picker.$options.name) || '';
                if (
                  nome === 'ElDatePicker' || nome === 'ElDateEditor'
                  || typeof picker.emitInput === 'function'
                  || typeof picker.handleChange === 'function'
                ) break;
                picker = picker.$parent;
              }
              if (!picker) picker = root;
              const emitirStr = (comp, v) => {
                if (!comp || typeof v !== 'string') return;
                try { comp.$emit('input', v); } catch (e) {}
                try { comp.$emit('change', v); } catch (e) {}
                try {
                  if (typeof comp.emitInput === 'function') comp.emitInput(v);
                } catch (e) {}
                try {
                  if (typeof comp.handleChange === 'function') comp.handleChange(v);
                } catch (e) {}
                try { if ('value' in comp) comp.value = v; } catch (e) {}
              };
              emitirStr(picker, valor);
              if (picker && picker.$parent) emitirStr(picker.$parent, valor);
              const chaves = campoApi
                ? [campoApi]
                : (alvo.includes('inicio')
                    ? ['startTime','startDate','beginTime']
                    : ['endTime','endDate','finishTime']);
              let vm = picker || root;
              for (let i=0; i<12 && vm; i++, vm=vm.$parent) {
                const bags=[];
                try { if (vm.model) bags.push(vm.model); } catch(e) {}
                try { if (vm.form) bags.push(vm.form); } catch(e) {}
                try { if (vm.query) bags.push(vm.query); } catch(e) {}
                try { if (vm.searchForm) bags.push(vm.searchForm); } catch(e) {}
                try {
                  if (vm.$data) {
                    for (const k of Object.keys(vm.$data)) {
                      const o=vm.$data[k];
                      if (o && typeof o==='object' && !Array.isArray(o)) bags.push(o);
                    }
                  }
                } catch(e) {}
                for (const bag of bags) {
                  for (const k of chaves) {
                    if (k in bag) { try { bag[k]=valor; } catch(e) {} }
                  }
                }
              }
              const proto=window.HTMLInputElement.prototype;
              const desc=Object.getOwnPropertyDescriptor(proto,'value');
              if (desc&&desc.set) desc.set.call(inp, valor); else inp.value=valor;
              inp.dispatchEvent(new Event('input',{bubbles:true}));
              inp.dispatchEvent(new Event('change',{bubbles:true}));
              inp.dispatchEvent(new Event('blur',{bubbles:true}));
              return {ok:true};
            }
            return {ok:false, motivo:'nao_achou'};
            """,
            placeholder_part,
            valor,
            campo_api,
        )
        if not ok or (isinstance(ok, dict) and not ok.get("ok")):
            raise CampoNaoEncontrado(
                "data_inicio" if "inicio" in placeholder_part else "data_termino",
                descricao=placeholder_part,
                motivo=(
                    (ok or {}).get("motivo")
                    if isinstance(ok, dict)
                    else "input datetime não encontrado"
                ),
            )
        try:
            el = self.driver.execute_script(
                """
                const alvo=(arguments[0]||'').toLowerCase().normalize('NFD')
                  .replace(/[\\u0300-\\u036f]/g,'');
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
                  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                for (const ed of document.querySelectorAll(
                  '.el-date-editor--datetime, .el-date-editor'
                )) {
                  const inp=ed.querySelector('input.el-input__inner');
                  if (!inp) continue;
                  const ph=limpar(inp.getAttribute('placeholder')||'');
                  if (ph.includes(alvo)) return inp;
                }
                return null;
                """,
                placeholder_part,
            )
            if el is not None and (el.get_attribute("value") or "") != valor:
                el.click()
                time.sleep(0.08)
                el.send_keys(Keys.CONTROL + "a")
                el.send_keys(valor)
                el.send_keys(Keys.ENTER)
                time.sleep(0.12)
                self._esc()
        except Exception:  # noqa: BLE001
            pass

    def _ler_datas(self) -> tuple[str, str]:
        vals = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const inps=[...document.querySelectorAll(
              '.el-date-editor input.el-input__inner'
            )];
            const ini=inps.find(i=>limpar(i.getAttribute('placeholder')||'')
              .includes('inicio'));
            const fim=inps.find(i=>limpar(i.getAttribute('placeholder')||'')
              .includes('termino'));
            return [(ini&&ini.value)||'', (fim&&fim.value)||''];
            """
        )
        return (vals[0] if vals else ""), (vals[1] if vals and len(vals) > 1 else "")

    def set_datas_dia(self, dia: date) -> None:
        v_ini = f"{dia.isoformat()} 00:00:00"
        v_fim = f"{dia.isoformat()} 23:59:59"
        for _ in range(2):
            self._set_datetime("inicio", v_ini)
            time.sleep(0.15)
            self._set_datetime("termino", v_fim)
            time.sleep(0.15)
        l_ini, l_fim = self._ler_datas()
        if l_ini != v_ini or l_fim != v_fim:
            self._set_datetime("inicio", v_ini)
            time.sleep(0.1)
            self._set_datetime("termino", v_fim)
            time.sleep(0.2)
            l_ini, l_fim = self._ler_datas()
        if l_ini != v_ini or l_fim != v_fim:
            raise RuntimeError(
                f"Datas não bateram: esperado {v_ini}→{v_fim}, lido {l_ini}→{l_fim}"
            )
        self.log("acao", "ok", f"Datas = {l_ini} → {l_fim}")

    def selecionar_tipo_horario(
        self, valor: str = TIPO_HORARIO_FINALIZACAO
    ) -> None:
        self._esc()
        abriu = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const item=[...document.querySelectorAll('.el-form-item')].find(it=>{
              const t=limpar(it.querySelector('.el-form-item__label')?.innerText||'');
              return t.includes('tipo de horario');
            });
            if(!item) return false;
            const trig=item.querySelector('.el-select .el-input, .el-select, input.el-input__inner');
            if(!trig) return false;
            trig.scrollIntoView({block:'center'});
            trig.click();
            return true;
            """
        )
        if not abriu:
            # Já pode estar selecionado — confere display
            atual = self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
                  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                const item=[...document.querySelectorAll('.el-form-item')].find(it=>{
                  const t=limpar(it.querySelector('.el-form-item__label')?.innerText||'');
                  return t.includes('tipo de horario');
                });
                if(!item) return '';
                const inp=item.querySelector('input.el-input__inner');
                return (inp && inp.value) || '';
                """
            )
            if valor.casefold() in (atual or "").casefold():
                self.log("acao", "ok", f"tipo_horario = {atual} (já ok)")
                return
            raise CampoNaoEncontrado(
                "tipo_horario",
                descricao="Tipo de horário",
                motivo="select não abriu",
            )
        time.sleep(0.4)
        ok = self.driver.execute_script(
            """
            const alvo=(arguments[0]||'').toLowerCase().normalize('NFD')
              .replace(/[\\u0300-\\u036f]/g,'');
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const dds=[...document.querySelectorAll(
              '.el-select-dropdown, .el-picker-panel, .el-popper'
            )].filter(dd=>{
              const st=getComputedStyle(dd); const r=dd.getBoundingClientRect();
              return st.display!=='none' && r.width>8 && r.height>8;
            });
            for (const dd of dds){
              for (const el of dd.querySelectorAll(
                '.el-select-dropdown__item, li, .el-scrollbar__view > *'
              )){
                const st=getComputedStyle(el);
                if (st.display==='none' || el.classList.contains('is-disabled')) continue;
                const t=limpar(el.innerText);
                if (t===alvo || t.includes('data de finalizacao')){
                  el.scrollIntoView({block:'nearest'});
                  el.click();
                  return true;
                }
              }
            }
            return false;
            """,
            valor,
        )
        self._esc()
        if not ok:
            atual = self._ler_tipo_horario()
            if valor.casefold() in (atual or "").casefold():
                self.log("acao", "ok", f"tipo_horario = {atual}")
                return
            raise CampoNaoEncontrado(
                "tipo_horario",
                descricao="Tipo de horário",
                motivo=f"opção {valor!r} não encontrada",
            )
        time.sleep(0.25)
        atual = self._ler_tipo_horario()
        if valor.casefold() not in (atual or "").casefold():
            raise CampoNaoEncontrado(
                "tipo_horario",
                descricao="Tipo de horário",
                motivo=f"UI não aplicou {valor!r}; lido={atual!r}",
            )
        self.log("acao", "ok", f"tipo_horario = {atual}")

    def _ler_tipo_horario(self) -> str:
        return (
            self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
                const item=[...document.querySelectorAll('.el-form-item')].find(it=>{
                  const t=limpar(it.querySelector('.el-form-item__label')?.innerText||'')
                    .toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                  return t.includes('tipo de horario');
                });
                if(!item) return '';
                const inp=item.querySelector('input.el-input__inner');
                return (inp && inp.value) || '';
                """
            )
            or ""
        )

    def aplicar_filtro(
        self, dia: date, *, tipo_horario: str = TIPO_HORARIO_FINALIZACAO
    ) -> dict:
        """Limpar → remessa → tipo horário → datas do dia."""
        self.limpar()
        self.marcar_numero_remessa()
        self.selecionar_tipo_horario(tipo_horario)
        self.set_datas_dia(dia)
        return {
            "dia": dia.isoformat(),
            "tipo_horario": tipo_horario,
            "numero_remessa": True,
            "somente_datas": False,
        }

    def trocar_apenas_datas(self, dia: date) -> dict:
        self.set_datas_dia(dia)
        return {"dia": dia.isoformat(), "somente_datas": True}

    def _grid_tem_linhas(self) -> bool:
        return bool(
            self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
                const empty=document.querySelector(
                  '.el-table__empty-block, .el-table__empty-text, .el-empty'
                );
                if (empty) {
                  const er=empty.getBoundingClientRect();
                  if (er.width>8 && er.height>8) {
                    const et=limpar(empty.innerText||'');
                    if (!et || et.includes('sem dado') || et.includes('no data')
                        || et.includes('暂无') || et.includes('nenhum')
                        || et.includes('empty')) return false;
                  }
                }
                const vazioTxt=(t)=> !t || t.includes('sem dado') || t.includes('no data')
                  || t.includes('暂无') || t.includes('nenhum registro');
                const rows=[...document.querySelectorAll(
                  '.el-table__body-wrapper tbody tr, .el-table__body tr'
                )].filter(tr=>{
                  const r=tr.getBoundingClientRect();
                  if (r.width<=0 || r.height<=0) return false;
                  const t=limpar(tr.innerText||'');
                  return t && !vazioTxt(t);
                });
                return rows.length>0;
                """
            )
        )

    def _fechar_alerta_erro(self) -> str | None:
        info = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
            const boxes=[...document.querySelectorAll(
              '.el-message-box, .el-message--error, .el-notification'
            )].filter(el=>{
              const st=getComputedStyle(el); const r=el.getBoundingClientRect();
              return st.display!=='none' && r.width>8 && r.height>8;
            });
            if (!boxes.length) return null;
            const txt = limpar(boxes[0].innerText||'').slice(0,400);
            for (const b of boxes) {
              const btn = b.querySelector(
                'button, .el-message-box__close, .el-notification__closeBtn, .el-icon-close'
              );
              if (btn) { try { btn.click(); } catch(e) {} }
            }
            return txt || null;
            """
        )
        if info:
            self._esc()
        return info or None

    def consultar(self) -> bool:
        self._central.fechar_central_downloads()
        self._clicar_botao("consultar", "query", campo_id="btn_consultar")
        time.sleep(0.8)
        self._aguardar_loading()
        err = self._fechar_alerta_erro()
        if err and (
            "localdatetime" in err.casefold()
            or "json parse" in err.casefold()
            or "deserialize" in err.casefold()
            or "starttime" in err.casefold()
        ):
            raise RuntimeError(f"Consultar rejeitou data (formato): {err[:240]}")
        tem = self._grid_tem_linhas()
        tentativa = 1
        while not tem and tentativa < 5:
            tentativa += 1
            self.log("acao", "running", f"Grade vazia após Consultar — consulta {tentativa}/5")
            self._clicar_botao("consultar", "query", campo_id="btn_consultar")
            time.sleep(0.8)
            self._aguardar_loading()
            self._fechar_alerta_erro()
            tem = self._grid_tem_linhas()
        self.log(
            "acao",
            "ok" if tem else "running",
            f"Consulta finalizada (grid={'sim' if tem else 'nao'})",
        )
        return bool(tem)

    def exportar(self) -> datetime:
        try:
            self.fechar_central_downloads()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.35)
        exportado_em = datetime.now()
        self._clicar_botao("exportar", campo_id="btn_exportar")
        time.sleep(1.0)
        self.log("acao", "ok", f"Export solicitado em {exportado_em:%Y-%m-%d %H:%M:%S}")
        return exportado_em

    def snapshot_central(self) -> list[str]:
        return self._central._snapshot_central_detalhes(CENTRAL_NOME)  # noqa: SLF001

    def aguardar_e_baixar(
        self,
        *,
        staging,
        exportado_em: datetime,
        linhas_antes: list[str],
        aceitar_desde: datetime | None = None,
    ):
        return self._central.aguardar_e_baixar(
            staging=staging,
            nome_contem=CENTRAL_NOME,
            exportado_em=exportado_em,
            linhas_antes=linhas_antes,
            aceitar_desde=aceitar_desde,
            timeout_s=600,
        )

    def fechar_central_downloads(self) -> None:
        self._central.fechar_central_downloads()

    def garantir_url(self) -> None:
        """Não preenche filtro se o Chrome estiver na tela de outro relatório."""
        self._central.driver = self.driver
        self._central.definir_url_tela(self.URL, reabrir=self.abrir_tela)
        self._central.garantir_url_tela()

    def voltar_aba_jms(self) -> None:
        """Fecha Central/abas ruins e reabre ESTA tela (não AgingReport)."""
        try:
            self.fechar_central_downloads()
        except Exception:  # noqa: BLE001
            pass
        self._central.definir_url_tela(self.URL, reabrir=self.abrir_tela)
        self._central._voltar_aba_jms()  # noqa: SLF001
        self.garantir_url()


__all__ = [
    "CENTRAL_NOME",
    "TIPO_HORARIO_FINALIZACAO",
    "AcoesConclusaoSistema",
    "DownloadInfraError",
]
