"""Ações — Gestão de ressarcimento da matriz (claimManagement).

Hora da consulta = data de registro → datas yyyy-MM-dd → Consultar → Exportar → Central.
"""

from __future__ import annotations

import time
from datetime import date, datetime
from typing import Callable

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from src.reports.sla_clientes.acoes import AcoesAgingDetalhes, DownloadInfraError
from src.reports.sla_clientes.abrir_tela_util import abrir_url_aguardar_form
from src.reports.sla_clientes.campos import CampoNaoEncontrado

LogFn = Callable[[str, str, str], None]
HORA_CONSULTA = "data de registro"
# Texto real na Central (export 2026-11-16): "理赔工单导出" (export ordem reivindicação)
CENTRAL_NOME = "理赔工单导出"


def _noop(step: str, status: str, message: str = "") -> None:
    print(f"[ressarcimento_matriz] {step}={status} {message}".strip())


class AcoesRessarcimentoMatriz:
    URL = (
        "https://jmsbr.jtjms-br.com/app/serviceQualityIndex/claimManagement"
        "?title=Gest%C3%A3o%20de%20ressaricmento%20da%20matriz&moduleCode=&fineUrl="
    )

    def __init__(self, driver: WebDriver, *, log: LogFn | None = None) -> None:
        self.driver = driver
        self.log = log or _noop
        self._central = AcoesAgingDetalhes(driver, log=self.log)
        self._central.definir_url_tela(self.URL, reabrir=self.abrir_tela)
        self._export_mode = "central"  # "central" | "direct"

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
            titulo="Gestão de ressarcimento da matriz",
        )

    def limpar(self) -> None:
        self._esc()
        self._clicar_botao("limpar", "clear", campo_id="btn_limpar")
        time.sleep(0.8)
        self.log("acao", "ok", "Limpar ok")

    def selecionar_hora_consulta(self, valor: str = HORA_CONSULTA) -> None:
        self._esc()
        atual = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const item=[...document.querySelectorAll('.el-form-item')].find(it=>{
              const t=limpar(it.querySelector('.el-form-item__label')?.innerText||'');
              return t.includes('hora da consulta');
            });
            if(!item) return '';
            const inp=item.querySelector('input.el-input__inner');
            return (inp&&inp.value)||'';
            """
        )
        if valor.casefold() in (atual or "").casefold():
            self.log("acao", "ok", f"hora_consulta = {atual} (já ok)")
            return
        abriu = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const item=[...document.querySelectorAll('.el-form-item')].find(it=>{
              const t=limpar(it.querySelector('.el-form-item__label')?.innerText||'');
              return t.includes('hora da consulta');
            });
            if(!item) return false;
            const trig=item.querySelector('.el-select .el-input, .el-select, input.el-input__inner');
            if(!trig) return false;
            trig.click(); return true;
            """
        )
        if not abriu:
            raise CampoNaoEncontrado(
                "hora_consulta", descricao="Hora da consulta", motivo="select não abriu"
            )
        time.sleep(0.35)
        ok = self.driver.execute_script(
            """
            const alvo=(arguments[0]||'').toLowerCase().normalize('NFD')
              .replace(/[\\u0300-\\u036f]/g,'');
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const dds=[...document.querySelectorAll('.el-select-dropdown,.el-popper')].filter(dd=>{
              const st=getComputedStyle(dd); const r=dd.getBoundingClientRect();
              return st.display!=='none' && r.width>8 && r.height>8;
            });
            for (const dd of dds){
              for (const el of dd.querySelectorAll('.el-select-dropdown__item,li')){
                if (el.classList.contains('is-disabled')) continue;
                const t=limpar(el.innerText||'');
                if (t===alvo || t.includes('data de registro')){
                  el.click(); return true;
                }
              }
            }
            return false;
            """,
            valor,
        )
        self._esc()
        if not ok:
            raise CampoNaoEncontrado(
                "hora_consulta",
                descricao="Hora da consulta",
                motivo=f"opção {valor!r} não encontrada",
            )
        time.sleep(0.2)
        atual = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const item=[...document.querySelectorAll('.el-form-item')].find(it=>{
              const t=limpar(it.querySelector('.el-form-item__label')?.innerText||'');
              return t.includes('hora da consulta');
            });
            const inp=item && item.querySelector('input.el-input__inner');
            return (inp&&inp.value)||'';
            """
        )
        self.log("acao", "ok", f"hora_consulta = {atual}")

    def set_datas_dia(self, dia: date) -> None:
        """Horário de início/término (value-format ``yyyy-MM-dd HH:mm:ss``).

        UI formata só o dia, mas o modelo Vue / API usam LocalDateTime.
        Grava direto em ``searchForm.registrationStartTime/EndTime``.
        """
        v_ini = f"{dia.isoformat()} 00:00:00"
        v_fim = f"{dia.isoformat()} 23:59:59"
        dia_s = dia.isoformat()
        info = self.driver.execute_script(
            """
            const vIni=arguments[0]||'', vFim=arguments[1]||'';
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const setPh=(parte, val)=>{
              for (const ed of document.querySelectorAll('.el-date-editor')) {
                const inp=ed.querySelector('input.el-input__inner');
                if (!inp) continue;
                const ph=limpar(inp.getAttribute('placeholder')||'');
                if (!ph.includes(parte)) continue;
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
                try { picker.$emit('input', val); } catch(e) {}
                try { picker.$emit('change', val); } catch(e) {}
                try { if (picker.emitInput) picker.emitInput(val); } catch(e) {}
                try { picker.value = val; } catch(e) {}
                // sobe até achar currentStartTime / searchForm
                let cur=picker;
                for (let i=0;i<14 && cur;i++){
                  if (cur.currentStartTime!==undefined && parte.includes('inicio')) {
                    try { cur.currentStartTime = val; } catch(e) {}
                  }
                  if (cur.currentEndTime!==undefined && parte.includes('termino')) {
                    try { cur.currentEndTime = val; } catch(e) {}
                  }
                  const sf = cur.searchForm;
                  if (sf && typeof sf==='object') {
                    if (parte.includes('inicio')) {
                      if ('registrationStartTime' in sf) sf.registrationStartTime = val;
                      if ('startTime' in sf) sf.startTime = val;
                    } else {
                      if ('registrationEndTime' in sf) sf.registrationEndTime = val;
                      if ('endTime' in sf) sf.endTime = val;
                    }
                  }
                  cur=cur.$parent;
                }
                const proto=window.HTMLInputElement.prototype;
                const desc=Object.getOwnPropertyDescriptor(proto,'value');
                // input visível: só o dia (format yyyy-MM-dd)
                const soDia=(val||'').slice(0,10);
                if (desc&&desc.set) desc.set.call(inp, soDia); else inp.value=soDia;
                inp.dispatchEvent(new Event('input',{bubbles:true}));
                return true;
              }
              return false;
            };
            const a=setPh('inicio', vIni);
            const b=setPh('termino', vFim);
            // confirma modelo
            let modelo=null;
            const eds=[...document.querySelectorAll('.el-date-editor')];
            for (const ed of eds) {
              let cur=ed.__vue__;
              if (!cur) continue;
              for (let i=0;i<14 && cur;i++){
                if (cur.searchForm && cur.searchForm.registrationStartTime!==undefined) {
                  modelo={
                    start: cur.searchForm.registrationStartTime,
                    end: cur.searchForm.registrationEndTime,
                    timeTypeFlag: cur.searchForm.timeTypeFlag
                  };
                  break;
                }
                cur=cur.$parent;
              }
              if (modelo) break;
            }
            return {ok:a&&b, modelo};
            """,
            v_ini,
            v_fim,
        )
        if not info or not info.get("ok"):
            raise RuntimeError(f"Datas dia/hora não aplicadas: {info}")
        modelo = info.get("modelo") or {}
        if modelo.get("start") != v_ini or modelo.get("end") != v_fim:
            # força de novo no searchForm
            self.driver.execute_script(
                """
                const vIni=arguments[0], vFim=arguments[1];
                for (const ed of document.querySelectorAll('.el-date-editor')) {
                  let cur=ed.__vue__;
                  for (let i=0;i<14 && cur;i++){
                    if (cur.searchForm && 'registrationStartTime' in cur.searchForm) {
                      cur.searchForm.registrationStartTime = vIni;
                      cur.searchForm.registrationEndTime = vFim;
                      try { cur.$forceUpdate && cur.$forceUpdate(); } catch(e) {}
                      return {
                        start: cur.searchForm.registrationStartTime,
                        end: cur.searchForm.registrationEndTime
                      };
                    }
                    cur=cur.$parent;
                  }
                }
                return null;
                """,
                v_ini,
                v_fim,
            )
            time.sleep(0.1)
            modelo = self.driver.execute_script(
                """
                for (const ed of document.querySelectorAll('.el-date-editor')) {
                  let cur=ed.__vue__;
                  for (let i=0;i<14 && cur;i++){
                    if (cur.searchForm && 'registrationStartTime' in cur.searchForm) {
                      return {
                        start: cur.searchForm.registrationStartTime,
                        end: cur.searchForm.registrationEndTime
                      };
                    }
                    cur=cur.$parent;
                  }
                }
                return {};
                """
            ) or {}
        if modelo.get("start") != v_ini or modelo.get("end") != v_fim:
            raise RuntimeError(
                f"Modelo Vue datas errado: esperado {v_ini}→{v_fim}, "
                f"lido {modelo.get('start')}→{modelo.get('end')}"
            )
        vals = self.driver.execute_script(
            """
            const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');
            const inps=[...document.querySelectorAll('.el-date-editor input.el-input__inner')];
            const ini=inps.find(i=>limpar(i.getAttribute('placeholder')||'').includes('inicio'));
            const fim=inps.find(i=>limpar(i.getAttribute('placeholder')||'').includes('termino'));
            return [(ini&&ini.value)||'', (fim&&fim.value)||''];
            """
        )
        l_ini, l_fim = (vals[0] if vals else ""), (vals[1] if vals and len(vals) > 1 else "")
        if dia_s not in str(l_ini) or dia_s not in str(l_fim):
            raise RuntimeError(
                f"Datas UI não bateram: esperado dia {dia_s}, lido {l_ini}→{l_fim}"
            )
        self.log(
            "acao",
            "ok",
            f"Datas = {l_ini} → {l_fim} (modelo {modelo.get('start')} → {modelo.get('end')})",
        )

    def aplicar_filtro(self, dia: date) -> dict:
        self.limpar()
        self.selecionar_hora_consulta(HORA_CONSULTA)
        self.set_datas_dia(dia)
        return {
            "dia": dia.isoformat(),
            "hora_consulta": HORA_CONSULTA,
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
                  return t && !t.includes('sem dado');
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
        """Export via ``outExcel`` (API ``claimManage/export``).

        Resposta pode ser:
          - JSON job → tarefa na Central (``理赔工单导出``)
          - xlsx binário (PK…) → download direto no staging
        """
        try:
            self.fechar_central_downloads()
        except Exception:  # noqa: BLE001
            pass
        self._esc()
        time.sleep(0.2)
        self.driver.execute_script(
            """
            for (const ed of document.querySelectorAll('.el-date-editor')) {
              let cur=ed.__vue__;
              for (let i=0;i<20 && cur;i++){
                if (typeof cur.exportLoading==='boolean') cur.exportLoading=false;
                cur=cur.$parent;
              }
            }
            for (const e of document.querySelectorAll(
              '.el-message__closeBtn,.el-notification__closeBtn'
            )) { try { e.click(); } catch(err) {} }
            """
        )
        exportado_em = datetime.now()
        self._export_mode = "central"  # default; pode virar "direct"
        # outExcel trata JSON(130093033)=Central e blob=download local
        result = self.driver.execute_async_script(
            """
            const done = arguments[arguments.length-1];
            (async () => {
              try {
                for (const ed of document.querySelectorAll('.el-date-editor')) {
                  let cur=ed.__vue__;
                  for (let i=0;i<20 && cur;i++){
                    const name=(cur.$options&&cur.$options.name)||'';
                    if (name==='DistributionManageTable' && typeof cur.outExcel==='function') {
                      // garante datas no ref usado pelo outExcel
                      const sfVm=cur.searchForm||{};
                      const sfRef=(cur.$refs&&cur.$refs.params&&cur.$refs.params.searchForm)||{};
                      for (const sf of [sfVm, sfRef]) {
                        if (!sf) continue;
                        if (sfVm.registrationStartTime) {
                          sf.registrationStartTime=sfVm.registrationStartTime;
                          sf.registrationEndTime=sfVm.registrationEndTime;
                        }
                      }
                      cur.exportLoading=false;
                      await cur.outExcel();
                      // lê toast se houver
                      const msgs=[...document.querySelectorAll('.el-message,.el-notification')]
                        .map(e=>(e.innerText||'').trim()).filter(Boolean);
                      done({ok:true, via:'outExcel', msgs});
                      return;
                    }
                    cur=cur.$parent;
                  }
                }
                done({ok:false, err:'outExcel não encontrado'});
              } catch(e) {
                done({ok:false, err:String(e)});
              }
            })();
            """
        )
        if not result or not result.get("ok"):
            raise RuntimeError(f"outExcel falhou: {result}")
        msgs = result.get("msgs") or []
        msg = " | ".join(msgs)
        low = (
            msg.lower()
            .replace("ç", "c")
            .replace("ã", "a")
            .replace("á", "a")
            .replace("é", "e")
        )
        if "json parse" in low or "localdatetime" in low:
            raise RuntimeError(f"Export rejeitado pela API: {msg[:240]}")
        # "Solicitação concluída" = job aceito → arquivo na Central (não blob local)
        if any(
            x in low
            for x in (
                "centro de download",
                "download center",
                "tarefa",
                "solicitacao concluida",
                "solicitacao enviada",
                "exportacao concluida",
                "下载中心",
                "导出任务",
                "申请完成",
                "导出成功",
            )
        ) or any("130093033" in m for m in msgs):
            self._export_mode = "central"
            self.log("acao", "ok", f"Export → Central; msg={msg[:160]}")
        elif not msg.strip():
            # sem toast: pode ser blob local OU Central silenciosa — tenta short direct
            self._export_mode = "direct_then_central"
            self.log("acao", "ok", "Export → sem toast; tenta direto curto + Central")
        else:
            self._export_mode = "direct_then_central"
            self.log(
                "acao",
                "ok",
                f"Export → modo híbrido (direto curto → Central); msg={msg[:120]}",
            )
        return exportado_em

    def snapshot_central(self) -> list[str]:
        # Não abre Central antes do export (modal atrapalha blob local).
        # No fallback Central, o match usa exportado_em.
        return []

    def _aguardar_xlsx_direto(self, staging, exportado_em: datetime, timeout_s: float):
        from pathlib import Path

        staging = Path(staging)
        staging.mkdir(parents=True, exist_ok=True)
        fim = time.time() + timeout_s
        min_mtime = exportado_em.timestamp() - 5
        while time.time() < fim:
            cands = [
                p
                for p in staging.iterdir()
                if p.is_file()
                and p.suffix.lower() in {".xlsx", ".xls", ".csv"}
                and not p.name.endswith(".crdownload")
                and p.stat().st_mtime >= min_mtime
            ]
            if cands:
                escolhido = max(cands, key=lambda p: p.stat().st_mtime)
                try:
                    mag = escolhido.read_bytes()[:2]
                except Exception:  # noqa: BLE001
                    mag = b""
                if mag == b"PK" and escolhido.suffix.lower() != ".xlsx":
                    dest = escolhido.with_suffix(".xlsx")
                    if dest.exists():
                        dest.unlink()
                    escolhido = escolhido.rename(dest)
                self.log("acao", "ok", f"Download direto: {escolhido.name}")
                return escolhido
            time.sleep(0.45)
        return None

    def aguardar_e_baixar(
        self,
        *,
        staging,
        exportado_em: datetime,
        linhas_antes: list[str],
        aceitar_desde: datetime | None = None,
    ):
        mode = getattr(self, "_export_mode", "central")
        if mode in {"direct", "direct_then_central"}:
            # Direto puro antigo esperava 180s e travava a fila 3 meses.
            # Agora: no máx. 20s; se não veio, vai pra Central.
            espera = 20 if mode == "direct_then_central" else 25
            self.log(
                "acao",
                "running",
                f"Aguardando xlsx direto (até {espera}s)…",
            )
            achou = self._aguardar_xlsx_direto(staging, exportado_em, espera)
            if achou is not None:
                return achou
            if mode == "direct":
                raise TimeoutError(
                    f"Timeout aguardando xlsx direto após export {exportado_em}"
                )
            self.log(
                "acao",
                "running",
                "Sem arquivo local — buscando na Central de Downloads",
            )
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


__all__ = ["CENTRAL_NOME", "HORA_CONSULTA", "AcoesRessarcimentoMatriz", "DownloadInfraError"]
