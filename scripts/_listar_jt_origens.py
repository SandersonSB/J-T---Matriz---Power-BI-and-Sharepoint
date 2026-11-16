"""Lista origens do site classificadas pela lógica atual do filtro J&T."""
from __future__ import annotations

import json
import time
import urllib.request

from websocket import create_connection

from src.reports.sla_clientes.filtros import FILTRO_JT

excluir_exatos = {x.casefold() for x in (FILTRO_JT.origem_todos_menos or ())}
contem = tuple(x.casefold() for x in (FILTRO_JT.origem_excluir_contem or ()))
meta = {"todos", "订单来源", "all"}


def deve_excluir(nome: str) -> tuple[bool, str]:
    n = nome.casefold().strip()
    if not n or n in meta:
        return True, "meta"
    if n in excluir_exatos:
        return True, "lista_exata"
    for c in contem:
        if c and c in n:
            return True, f"contem:{c}"
    return False, ""


tabs = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=5))
page = next(t for t in tabs if t.get("type") == "page" and "AgingReport" in t.get("url", ""))
ws = create_connection(page["webSocketDebuggerUrl"], timeout=40)
_nid = 0


def ev(expr: str):
    global _nid
    _nid += 1
    ws.send(
        json.dumps(
            {
                "id": _nid,
                "method": "Runtime.evaluate",
                "params": {"expression": expr, "returnByValue": True},
            }
        )
    )
    while True:
        r = json.loads(ws.recv())
        if r.get("id") == _nid:
            res = r.get("result", {})
            if "exceptionDetails" in res:
                return {"ERR": str(res["exceptionDetails"])[:500]}
            return res.get("result", {}).get("value")


ev(
    """
(() => {
  const tab=document.querySelector('#tab-detail');
  if (tab && !tab.classList.contains('is-active')) tab.click();
  const pane=document.querySelector('#pane-detail');
  const b=[...pane.querySelectorAll('button')].find(x=>/^\\s*Limpar\\s*$/i.test(x.innerText||''));
  if (b) b.click();
  document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',keyCode:27,bubbles:true}));
  return true;
})()
"""
)
time.sleep(1.0)

ev(
    """
(() => {
  const pane=document.querySelector('#pane-detail');
  const item=[...pane.querySelectorAll('.el-form-item')].find(it=>
    /origem de pedido/i.test(it.querySelector('.el-form-item__label')?.innerText||'')
  );
  item.querySelector('.el-select .el-input__inner, .el-select .el-input, .el-select').click();
  return true;
})()
"""
)
time.sleep(0.8)

origens = (
    ev(
        """
(() => {
  const limpar=(s)=>(s||'').replace(/\\s+/g,' ').trim();
  const dds=[...document.querySelectorAll('.el-select-dropdown')].filter(dd=>{
    const st=getComputedStyle(dd); const r=dd.getBoundingClientRect();
    return st.display!=='none' && r.width>8 && r.height>8;
  });
  dds.sort((a,b)=>b.querySelectorAll('.el-select-dropdown__item').length
    - a.querySelectorAll('.el-select-dropdown__item').length);
  const dd=dds[0];
  if (!dd) return [];
  const seen=new Set(); const out=[];
  for (const el of dd.querySelectorAll('.el-select-dropdown__item')) {
    const t=limpar(el.innerText);
    if (t && !seen.has(t)) { seen.add(t); out.push(t); }
  }
  return out;
})()
"""
    )
    or []
)
ev("document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',keyCode:27,bubbles:true})); true")
ws.close()

excluidas = []
mantidas = []
for o in origens:
    ex, motivo = deve_excluir(o)
    if ex:
        if motivo != "meta":
            excluidas.append({"origem": o, "motivo": motivo})
    else:
        mantidas.append(o)

out = {
    "logica": {
        "criterio_pontualidade": FILTRO_JT.criterio_pontualidade,
        "lista_exata_codigo": list(FILTRO_JT.origem_todos_menos or ()),
        "substring_codigo": list(FILTRO_JT.origem_excluir_contem or ()),
        "regra": (
            "1) Limpar origem\n"
            "2) Abrir Origem de Pedido\n"
            "3) Para CADA opção do dropdown (~1000):\n"
            "   - se nome está na lista_exata (case-insensitive) → NÃO marca\n"
            "   - se nome CONTÉM alguma substring (temu/shein/kwai/...) → NÃO marca\n"
            "   - se for meta (Todos) → NÃO marca\n"
            "   - senão → MARCA (fica como origem J&T)\n"
            "4) Critério = J&T"
        ),
    },
    "totais": {
        "no_site": len(origens),
        "excluidas_marketplaces": len(excluidas),
        "mantidas": len(mantidas),
    },
    "EXCLUIDAS_do_filtro_JT_marketplaces": excluidas,
    "MANTIDAS_amostra_30": mantidas[:30],
    "MANTIDAS_todas": mantidas,
}

path = "data/sla_clientes/taxa_cumprimento_prazo/jt_origens_conferencia.json"
with open(path, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)

print("TOTAL site:", len(origens))
print("EXCLUIDAS (marketplaces):", len(excluidas))
print("MANTIDAS:", len(mantidas))
print("\n=== EXCLUIDAS (conferir) ===")
for e in excluidas:
    print(f"  - {e['origem']}  [{e['motivo']}]")
print("\n=== LOGICA lista_exata ===")
for x in FILTRO_JT.origem_todos_menos or ():
    print(f"  - {x}")
print("\n=== LOGICA substring ===")
for x in FILTRO_JT.origem_excluir_contem or ():
    print(f"  - contém '{x}'")
print("\nArquivo completo (inclui todas mantidas):", path)
