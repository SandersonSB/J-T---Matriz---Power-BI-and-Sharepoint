"""Ações — Gerenciamento de ticket comum (ordinaryOrder).

Aba Gestão de digitação → Limpar → data de registro + Remessa →
limpar Estação de registro (HQ|888888) → datas 00:00/23:59 → Consultar → Exportar → Central.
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

LogFn = Callable[[str, str, str], None]
# Texto real na Central (1º export 2026-11-16):
# "Exportar ordem de trabalho de atendimento ao cliente"
CENTRAL_NOME = "ordem de trabalho de atendimento"


def _noop(step: str, status: str, message: str = "") -> None:
    print(f"[ticket_comum] {step}={status} {message}".strip())


class AcoesTicketComum:
    URL = (
        "https://jmsbr.jtjms-br.com/app/serviceQualityIndex/ordinaryOrder"
        "?title=Gerenciamento%20de%20ticket%20comum&moduleCode=&fineUrl="
    )

    def __init__(self, driver: WebDriver, *, log: LogFn | None = None) -> None:
        self.driver = driver
        self.log = log or _noop
        self._central = AcoesAgingDetalhes(driver, log=self.log)
        self._central.definir_url_tela(self.URL, reabrir=self.abrir_tela)

    def configurar_download_dir(self, pasta) -> None:
        self._central.configurar_download_dir(pasta)

    def _esc(self) -> None:
        try:
            ActionChains(self.driver).send_keys(Keys.ESCAPE).perform()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.12)

    def _aguardar_loading(self, timeout_s: float = 90) -> None:
        fim = time.time() + timeout_s
        while time.time() < fim:
            loading = self.driver.execute_script(
                """
                const els=[...document.querySelectorAll('.el-loading-mask')];
                return els.some(e=>{
                  const st=getComputedStyle(e); const r=e.getBoundingClientRect();
                  return st.display!=='none' && r.width>2 && r.height>2;
                });
                """
            )
            if not loading:
                return
            time.sleep(0.35)

    def _clicar_botao(self, *textos: str, campo_id: str = "botao") -> None:
        el = self.driver.execute_script(
            """
            const alvos=(arguments[0]||[]).map(s=>(s||'').toLowerCase());
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
            const visivel=(el)=>{
              const st=getComputedStyle(el); const r=el.getBoundingClientRect();
              return st.display!=='none' && st.visibility!=='hidden' && r.width>8 && r.height>8;
            };
            const emDialog=(el)=>!!(el.closest('.el-dialog,.el-drawer,.el-message-box,.el-dialog__wrapper'));
            const cands=[];
            for (const b of document.querySelectorAll('button,a.el-button,[role=button]')) {
              if (!visivel(b) || emDialog(b)) continue;
              const t=limpar(b.innerText||'');
              if (!t) continue;
              for (const a of alvos) {
                if (t===a || (a.length>=6 && t.includes(a))) {
                  cands.push({b,t,top:b.getBoundingClientRect().top}); break;
                }
              }
            }
            if (!cands.length) return null;
            cands.sort((x,y)=>x.top-y.top);
            for (const c of cands) if (alvos.includes('exportar') && c.t==='exportar') return c.b;
            return cands[0].b;
            """,
            list(textos),
        )
        if el is None:
            raise CampoNaoEncontrado(campo_id, descricao="/".join(textos), motivo="não achou")
        self.driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        time.sleep(0.08)
        try:
            ActionChains(self.driver).move_to_element(el).pause(0.05).click().perform()
            via = "actionchains"
        except Exception:  # noqa: BLE001
            self.driver.execute_script("arguments[0].click();", el)
            via = "js"
        self.log("acao", "ok", f"Clicou botão: {textos[0]} via={via}")

    def abrir_tela(self) -> None:
        abrir_url_aguardar_form(
            self.driver,
            self.URL,
            log=self.log,
            titulo="Gerenciamento de ticket comum",
        )
        self.ir_aba_gestao_digitacao()
        self.log("acao", "ok", "Aba Gestão de digitação pronta")

    def ir_aba_gestao_digitacao(self) -> None:
        ok = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            for (const t of document.querySelectorAll('.el-tabs__item,[role=tab]')) {
              const x=limpar(t.innerText||'');
              if (x.includes('gestao de digitacao') || x==='digitacao') {
                t.click(); return true;
              }
            }
            return false;
            """
        )
        if not ok:
            raise CampoNaoEncontrado(
                "aba_gestao_digitacao",
                descricao="Gestão de digitação",
                motivo="aba não encontrada",
            )
        time.sleep(0.8)
        self.log("acao", "ok", "Aba Gestão de digitação")

    def limpar(self) -> None:
        self._esc()
        self._clicar_botao("limpar", "clear", campo_id="btn_limpar")
        time.sleep(0.9)
        self.log("acao", "ok", "Limpar ok")

    def _marcar_radio(self, texto: str, campo_id: str) -> None:
        ok = self.driver.execute_script(
            """
            const alvo=(arguments[0]||'').toLowerCase().normalize('NFD')
              .replace(/[\\u0300-\\u036f]/g,'');
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const visivel=(el)=>{
              const r=el.getBoundingClientRect();
              return r.width>4 && r.height>4 && getComputedStyle(el).display!=='none';
            };
            for (const rad of document.querySelectorAll('label.el-radio, .el-radio')) {
              if (!visivel(rad)) continue;
              const t=limpar(rad.innerText||'');
              if (!t.includes(alvo)) continue;
              if (rad.classList.contains('is-checked')) return {ok:true, ja:true};
              try { rad.click(); } catch(e) {}
              return {ok:true, ja:false};
            }
            return {ok:false};
            """,
            texto,
        )
        if not ok or not ok.get("ok"):
            raise CampoNaoEncontrado(campo_id, descricao=texto, motivo="radio não achado")
        self.log(
            "acao",
            "ok",
            f"{texto} marcado" + (" (já estava)" if ok.get("ja") else ""),
        )

    def marcar_data_registro(self) -> None:
        self._marcar_radio("data de registro", "radio_data_registro")

    def marcar_numero_remessa(self) -> None:
        self._marcar_radio("numero da remessa", "radio_numero_remessa")

    def limpar_estacao_registro(self) -> None:
        """Remove HQ | 888888 de Estação de registro (campo certo na aba digitação)."""
        info = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const visivel=(el)=>{
              const r=el.getBoundingClientRect();
              return r.width>4 && r.height>4 && getComputedStyle(el).display!=='none';
            };
            // NÃO confundir com 'estacao de aceitacao'
            const items=[...document.querySelectorAll('.el-form-item')].filter(it=>{
              const t=limpar(it.querySelector('.el-form-item__label')?.innerText||'');
              return t.includes('estacao de registro') && visivel(it);
            });
            let limpos=0;
            for (const item of items) {
              const inp=item.querySelector('input.el-input__inner');
              const antes=(inp && inp.value) || '';
              for (const x of item.querySelectorAll(
                '.el-tag__close, .el-icon-close, .el-select .el-tag .el-icon-close, i.el-tag__close'
              )) {
                try { x.click(); limpos++; } catch(e) {}
              }
              if (inp) {
                try {
                  inp.focus();
                  const proto=window.HTMLInputElement.prototype;
                  const desc=Object.getOwnPropertyDescriptor(proto,'value');
                  if (desc&&desc.set) desc.set.call(inp,''); else inp.value='';
                  inp.dispatchEvent(new Event('input',{bubbles:true}));
                  inp.dispatchEvent(new Event('change',{bubbles:true}));
                  inp.dispatchEvent(new Event('blur',{bubbles:true}));
                } catch(e) {}
              }
              let vm=item.__vue__;
              if (!vm) {
                for (const el of [item, ...item.querySelectorAll('*')]) {
                  if (el.__vue__) { vm=el.__vue__; break; }
                }
              }
              let cur=vm;
              for (let i=0;i<14 && cur;i++, cur=cur.$parent) {
                for (const bag of [cur.model, cur.form, cur.query, cur.searchForm].filter(Boolean)) {
                  // chave real no ordinaryOrder: registrationNetworkCode
                  if ('registrationNetworkCode' in bag) {
                    try { bag.registrationNetworkCode = ''; limpos++; } catch(e) {}
                  }
                  for (const k of Object.keys(bag)) {
                    const kn=String(k).toLowerCase();
                    // NÃO limpar registrationStartTime/EndTime
                    if (kn.includes('time') || kn.includes('date')) continue;
                    if (kn.includes('aceit') || kn.includes('accept')) continue;
                    if (
                      kn === 'registrationnetworkcode'
                      || (kn.includes('network') && kn.includes('regist'))
                    ) {
                      try {
                        if (Array.isArray(bag[k])) bag[k]=[];
                        else bag[k]='';
                        limpos++;
                      } catch(e) {}
                    }
                  }
                }
              }
              const depois=(inp && inp.value) || '';
              return {ok:true, antes, depois, limpos};
            }
            return {ok:false};
            """
        )
        if not info or not info.get("ok"):
            self.log("acao", "running", "Estação de registro: item não visível — seguindo")
            return
        if "hq" in str(info.get("depois") or "").casefold() or "888888" in str(
            info.get("depois") or ""
        ):
            # segunda passagem: Ctrl+A + Delete no input
            self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
                  .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
                for (const item of document.querySelectorAll('.el-form-item')) {
                  const t=limpar(item.querySelector('.el-form-item__label')?.innerText||'');
                  if (!t.includes('estacao de registro')) continue;
                  const r=item.getBoundingClientRect();
                  if (r.width<4) continue;
                  const inp=item.querySelector('input.el-input__inner');
                  if (!inp) continue;
                  inp.focus();
                  inp.select();
                  const proto=window.HTMLInputElement.prototype;
                  const desc=Object.getOwnPropertyDescriptor(proto,'value');
                  if (desc&&desc.set) desc.set.call(inp,''); else inp.value='';
                  inp.dispatchEvent(new Event('input',{bubbles:true}));
                  inp.dispatchEvent(new Event('change',{bubbles:true}));
                }
                """
            )
            time.sleep(0.15)
            self._esc()
            info2 = self._estado_filtros_digitacao()
            self.log(
                "acao",
                "ok",
                f"Estação de registro limpa 2x "
                f"(antes={info.get('antes')!r} → agora={info2.get('estacao')!r})",
            )
            return
        self.log(
            "acao",
            "ok",
            f"Estação de registro limpa (antes={info.get('antes')!r} → {info.get('depois')!r})",
        )

    def set_datas_dia(self, dia: date) -> None:
        """Grava ``registrationStartTime/EndTime`` no searchForm (placeholders iguais).

        Só setar o input DOM não muda o Vue — a tela ficava em hoje (ex. 11-16).
        """
        v_ini = f"{dia.isoformat()} 00:00:00"
        v_fim = f"{dia.isoformat()} 23:59:59"
        info = self.driver.execute_script(
            """
            const vIni=arguments[0], vFim=arguments[1];
            const visivel=(el)=>{
              const r=el.getBoundingClientRect();
              return r.width>4 && r.height>4 && getComputedStyle(el).display!=='none';
            };
            const inps=[...document.querySelectorAll(
              '.el-date-editor input.el-input__inner'
            )].filter(visivel);
            if (inps.length<2) return {ok:false, n:inps.length};

            const setOne=(inp, valor)=>{
              let ed=inp.closest('.el-date-editor')||inp;
              let root=ed.__vue__;
              if (!root) {
                for (const el of [ed, ...ed.querySelectorAll('*')]) {
                  if (el.__vue__) { root=el.__vue__; break; }
                }
              }
              let picker=root;
              while (picker) {
                const nome=(picker.$options&&picker.$options.name)||'';
                if (nome==='ElDatePicker' || typeof picker.emitInput==='function') break;
                picker=picker.$parent;
              }
              if (!picker) picker=root;
              try { picker.$emit('input', valor); } catch(e) {}
              try { picker.$emit('change', valor); } catch(e) {}
              try { if (picker.emitInput) picker.emitInput(valor); } catch(e) {}
              try { picker.value = valor; } catch(e) {}
              const proto=window.HTMLInputElement.prototype;
              const desc=Object.getOwnPropertyDescriptor(proto,'value');
              if (desc&&desc.set) desc.set.call(inp, valor); else inp.value=valor;
              inp.dispatchEvent(new Event('input',{bubbles:true}));
              inp.dispatchEvent(new Event('change',{bubbles:true}));
              inp.dispatchEvent(new Event('blur',{bubbles:true}));
            };
            setOne(inps[0], vIni);
            setOne(inps[1], vFim);

            // Modelo real: searchForm com registrationEndTime (pai do avue-crud)
            let patched=0, modelo=null;
            for (const ed of document.querySelectorAll('.el-date-editor')) {
              let cur=ed.__vue__;
              if (!cur) continue;
              for (let i=0;i<16 && cur;i++, cur=cur.$parent) {
                const sf=cur.searchForm;
                if (sf && sf.registrationEndTime !== undefined) {
                  sf.registrationStartTime = vIni;
                  sf.registrationEndTime = vFim;
                  try { if (cur.$forceUpdate) cur.$forceUpdate(); } catch(e) {}
                  patched++;
                  modelo = {
                    start: String(sf.registrationStartTime||''),
                    end: String(sf.registrationEndTime||''),
                    flag: sf.timeTypeFlag
                  };
                }
              }
            }
            return {
              ok: patched>0,
              patched,
              modelo,
              ui: [inps[0].value||'', inps[1].value||'']
            };
            """,
            v_ini,
            v_fim,
        )
        if not info or not info.get("ok"):
            raise RuntimeError(f"Datas datetime não aplicadas: {info}")
        modelo = info.get("modelo") or {}
        if modelo.get("start") != v_ini or modelo.get("end") != v_fim:
            # força de novo
            modelo = self.driver.execute_script(
                """
                const vIni=arguments[0], vFim=arguments[1];
                let last=null;
                for (const ed of document.querySelectorAll('.el-date-editor')) {
                  let cur=ed.__vue__;
                  for (let i=0;i<16 && cur;i++, cur=cur.$parent) {
                    const sf=cur.searchForm;
                    if (sf && sf.registrationEndTime !== undefined) {
                      sf.registrationStartTime = vIni;
                      sf.registrationEndTime = vFim;
                      last = {
                        start: String(sf.registrationStartTime||''),
                        end: String(sf.registrationEndTime||'')
                      };
                    }
                  }
                }
                return last || {};
                """,
                v_ini,
                v_fim,
            ) or {}
        ui = info.get("ui") or ["", ""]
        l_ini, l_fim = (ui[0] if ui else ""), (ui[1] if len(ui) > 1 else "")
        # re-lê UI após tick Vue
        time.sleep(0.15)
        vals = self.driver.execute_script(
            """
            const visivel=(el)=>{ const r=el.getBoundingClientRect();
              return r.width>4 && r.height>4 && getComputedStyle(el).display!=='none'; };
            const all=[...document.querySelectorAll('.el-date-editor input.el-input__inner')]
              .filter(visivel);
            return [(all[0]&&all[0].value)||'', (all[1]&&all[1].value)||''];
            """
        )
        if vals and len(vals) >= 2:
            l_ini, l_fim = vals[0], vals[1]
        if modelo.get("start") != v_ini or modelo.get("end") != v_fim:
            raise RuntimeError(
                f"Modelo Vue datas errado: esperado {v_ini}→{v_fim}, "
                f"lido {modelo.get('start')}→{modelo.get('end')}"
            )
        if v_ini not in str(l_ini) or v_fim not in str(l_fim):
            # teclado como última chance
            els = self.driver.execute_script(
                """
                const visivel=(el)=>{ const r=el.getBoundingClientRect();
                  return r.width>4 && r.height>4 && getComputedStyle(el).display!=='none'; };
                return [...document.querySelectorAll('.el-date-editor input.el-input__inner')]
                  .filter(visivel).slice(0,2);
                """
            )
            if els and len(els) >= 2:
                for el, val in ((els[0], v_ini), (els[1], v_fim)):
                    el.click()
                    time.sleep(0.05)
                    el.send_keys(Keys.CONTROL + "a")
                    el.send_keys(val)
                    el.send_keys(Keys.ENTER)
                    time.sleep(0.1)
                self._esc()
                self.driver.execute_script(
                    """
                    const vIni=arguments[0], vFim=arguments[1];
                    for (const ed of document.querySelectorAll('.el-date-editor')) {
                      let cur=ed.__vue__;
                      for (let i=0;i<16 && cur;i++, cur=cur.$parent) {
                        const sf=cur.searchForm;
                        if (sf && sf.registrationEndTime !== undefined) {
                          sf.registrationStartTime = vIni;
                          sf.registrationEndTime = vFim;
                        }
                      }
                    }
                    """,
                    v_ini,
                    v_fim,
                )
                vals = self.driver.execute_script(
                    """
                    const visivel=(el)=>{ const r=el.getBoundingClientRect();
                      return r.width>4 && r.height>4 && getComputedStyle(el).display!=='none'; };
                    const all=[...document.querySelectorAll(
                      '.el-date-editor input.el-input__inner'
                    )].filter(visivel);
                    return [(all[0]&&all[0].value)||'', (all[1]&&all[1].value)||''];
                    """
                )
                l_ini, l_fim = vals[0], vals[1]
        if v_ini not in str(l_ini) or v_fim not in str(l_fim):
            raise RuntimeError(
                f"Datas UI não bateram: esperado {v_ini}→{v_fim}, lido {l_ini}→{l_fim}"
            )
        self.log(
            "acao",
            "ok",
            f"Datas = {l_ini} → {l_fim} "
            f"(modelo {modelo.get('start')} → {modelo.get('end')})",
        )

    def _estado_filtros_digitacao(self) -> dict:
        """Lê estado real da aba (radios + estação + datas Vue) para auditoria/assert."""
        return self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const visivel=(el)=>{
              const r=el.getBoundingClientRect();
              return r.width>4 && r.height>4 && getComputedStyle(el).display!=='none';
            };
            let aba='';
            for (const t of document.querySelectorAll('.el-tabs__item,[role=tab]')) {
              if (!visivel(t)) continue;
              const x=limpar(t.innerText||'');
              if (x.includes('gestao de digitacao') || x==='digitacao') {
                aba = (t.classList.contains('is-active') || t.getAttribute('aria-selected')==='true')
                  ? 'gestao_digitacao' : 'outra';
              }
            }
            let dataReg=false, remessa=false;
            for (const rad of document.querySelectorAll('label.el-radio, .el-radio')) {
              if (!visivel(rad)) continue;
              const t=limpar(rad.innerText||'');
              const on=rad.classList.contains('is-checked')
                || !!rad.querySelector('.el-radio__input.is-checked, input:checked');
              if (t.includes('data de registro') && on) dataReg=true;
              if (t.includes('numero da remessa') && on) remessa=true;
            }
            let estacao='';
            for (const item of document.querySelectorAll('.el-form-item')) {
              if (!visivel(item)) continue;
              const lab=limpar(item.querySelector('.el-form-item__label')?.innerText||'');
              if (!lab.includes('estacao de registro')) continue;
              const tags=[...item.querySelectorAll('.el-tag')].map(t=>limpar(t.innerText||''));
              const inp=item.querySelector('input.el-input__inner');
              estacao = tags.join('|') || ((inp&&inp.value)||'');
            }
            const inps=[...document.querySelectorAll('.el-date-editor input.el-input__inner')]
              .filter(visivel);
            let modelo={start:'', end:''};
            for (const ed of document.querySelectorAll('.el-date-editor')) {
              let cur=ed.__vue__;
              if (!cur) continue;
              for (let i=0;i<16 && cur;i++, cur=cur.$parent) {
                const sf=cur.searchForm;
                if (sf && sf.registrationEndTime !== undefined) {
                  modelo = {
                    start: String(sf.registrationStartTime||''),
                    end: String(sf.registrationEndTime||''),
                    network: String(sf.registrationNetworkCode||'')
                  };
                  break;
                }
              }
              if (modelo.start) break;
            }
            return {
              aba,
              data_registro: dataReg,
              numero_remessa: remessa,
              estacao,
              data_ini_ui: (inps[0]&&inps[0].value)||'',
              data_fim_ui: (inps[1]&&inps[1].value)||'',
              data_ini_modelo: modelo.start||'',
              data_fim_modelo: modelo.end||'',
              network_modelo: modelo.network||''
            };
            """
        ) or {}

    def _exigir_filtros_ok(self, dia: date | None = None) -> dict:
        st = self._estado_filtros_digitacao()
        errs = []
        if st.get("aba") != "gestao_digitacao":
            errs.append(f"aba={st.get('aba')!r} (queria gestao_digitacao)")
        if not st.get("data_registro"):
            errs.append("radio 'data de registro' não marcado")
        if not st.get("numero_remessa"):
            errs.append("radio 'Número da Remessa' não marcado")
        est = str(st.get("estacao") or "").strip()
        # qualquer valor = filtro ativo (HQ | 888888 é o caso clássico)
        if est:
            errs.append(f"Estação de registro ainda filtrada: {est!r}")
        net = str(st.get("network_modelo") or "").strip()
        if net:
            errs.append(f"registrationNetworkCode ainda={net!r}")
        if dia is not None:
            v_ini = f"{dia.isoformat()} 00:00:00"
            v_fim = f"{dia.isoformat()} 23:59:59"
            if st.get("data_ini_modelo") != v_ini or st.get("data_fim_modelo") != v_fim:
                errs.append(
                    f"datas modelo={st.get('data_ini_modelo')!r}→{st.get('data_fim_modelo')!r} "
                    f"(esperado {v_ini}→{v_fim})"
                )
            if v_ini not in str(st.get("data_ini_ui") or "") or v_fim not in str(
                st.get("data_fim_ui") or ""
            ):
                errs.append(
                    f"datas UI={st.get('data_ini_ui')!r}→{st.get('data_fim_ui')!r} "
                    f"(esperado {v_ini}→{v_fim})"
                )
        if errs:
            raise RuntimeError("Ticket comum filtros inválidos: " + "; ".join(errs))
        self.log(
            "acao",
            "ok",
            f"Filtros OK aba={st.get('aba')} data_reg={st.get('data_registro')} "
            f"remessa={st.get('numero_remessa')} estacao_registro={est!r} "
            f"datas={st.get('data_ini_ui')}→{st.get('data_fim_ui')}",
        )
        return st

    def aplicar_filtro(self, dia: date) -> dict:
        self.ir_aba_gestao_digitacao()
        self.limpar()
        # Limpar no JMS costuma REPOR Estação de registro=HQ — limpar logo em seguida
        self.limpar_estacao_registro()
        self.marcar_data_registro()
        self.marcar_numero_remessa()
        self.set_datas_dia(dia)
        # datas/Vue podem repôr HQ
        self.limpar_estacao_registro()
        time.sleep(0.2)
        self.limpar_estacao_registro()
        st = self._exigir_filtros_ok(dia)
        return {
            "dia": dia.isoformat(),
            "aba": "gestao_digitacao",
            "data_registro": True,
            "numero_remessa": True,
            "estacao_registro": st.get("estacao") or "",
            "estacao_registro_vazia": not bool(str(st.get("estacao") or "").strip()),
            "data_ini": st.get("data_ini_modelo") or "",
            "data_fim": st.get("data_fim_modelo") or "",
            "somente_datas": False,
        }

    def trocar_apenas_datas(self, dia: date) -> dict:
        self.set_datas_dia(dia)
        self.limpar_estacao_registro()
        time.sleep(0.15)
        self.limpar_estacao_registro()
        st = self._exigir_filtros_ok(dia)
        return {
            "dia": dia.isoformat(),
            "data_ini": st.get("data_ini_modelo") or "",
            "data_fim": st.get("data_fim_modelo") or "",
            "somente_datas": True,
        }

    def _grid_tem_linhas(self) -> bool:
        return bool(
            self.driver.execute_script(
                """
                const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase();
                const empty=document.querySelector('.el-table__empty-block,.el-empty');
                if (empty) {
                  const er=empty.getBoundingClientRect();
                  if (er.width>8 && er.height>8) {
                    const et=limpar(empty.innerText||'');
                    if (!et || et.includes('sem dado') || et.includes('no data') || et.includes('暂无'))
                      return false;
                  }
                }
                const rows=[...document.querySelectorAll(
                  '.el-table__body-wrapper tbody tr, .el-table__body tr'
                )].filter(tr=>{
                  const r=tr.getBoundingClientRect();
                  if (r.width<=0||r.height<=0) return false;
                  const t=limpar(tr.innerText||'');
                  return t && !t.includes('sem dado') && !t.includes('no data');
                });
                return rows.length>0;
                """
            )
        )

    def consultar(self) -> bool:
        self._central.fechar_central_downloads()
        self._clicar_botao("consultar", "query", campo_id="btn_consultar")
        time.sleep(0.8)
        self._aguardar_loading()
        tem = self._grid_tem_linhas()
        tentativa = 1
        while not tem and tentativa < 5:
            tentativa += 1
            self.log("acao", "running", f"Grade vazia após Consultar — consulta {tentativa}/5")
            self._clicar_botao("consultar", "query", campo_id="btn_consultar")
            time.sleep(0.8)
            self._aguardar_loading()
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
        self._esc()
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


__all__ = ["CENTRAL_NOME", "AcoesTicketComum", "DownloadInfraError"]
