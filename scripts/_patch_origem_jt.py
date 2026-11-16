from pathlib import Path

path = Path(__file__).resolve().parents[1] / "src" / "reports" / "sla_clientes" / "acoes.py"
text = path.read_text(encoding="utf-8")
start = text.index("        # Passo 2: no value Vue, ficar só com códigos que NÃO são marketplace")
end = text.index("    # ---------- Central de Downloads ----------")

new = r'''        # Passo 2: filtrar marketplaces no AgingReportDetail.orderSource
        # (NÃO setar ElSelect.value / $emit — isso zera as tags na tela)
        resultado = self.driver.execute_script(
            """
            const excluir = (arguments[0]||[]).map(s => (s||'').toLowerCase()
              .normalize('NFD').replace(/[\u0300-\u036f]/g,'').trim());
            const contem = (arguments[1]||[]).map(s => (s||'').toLowerCase()
              .normalize('NFD').replace(/[\u0300-\u036f]/g,'').trim());
            const limpar=(s)=>(s||'').replace(/\s+/g,' ').trim();
            const norm=(s)=>limpar(s).toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'');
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
            const limpar=(s)=>(s||'').replace(/\s+/g,' ').trim();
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

'''

# In the JS string above I used single \s and \u — in a raw Python string inside triple
# quotes of acoes.py those need to be double-escaped like the original file.
# Fix: rewrite new with proper escaping matching original style.

new = '''        # Passo 2: filtrar marketplaces no AgingReportDetail.orderSource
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

'''

path.write_text(text[:start] + new + text[end:], encoding="utf-8")
print("ok patched bytes", end - start, "->", len(new))
