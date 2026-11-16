"""Limpa Estado de Origem=ES na tela e confere se o xlsx do teste foi removido."""
from __future__ import annotations

import json
import os
import urllib.request

from websocket import create_connection

xlsx = (
    r"data/sla_clientes/taxa_cumprimento_prazo/filtros/mercado_d2d/"
    r"mercado_d2d_2026-11-11.xlsx"
)
print("xlsx_exists", os.path.exists(xlsx))

tabs = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=5))
page = next(t for t in tabs if t.get("type") == "page" and "AgingReport" in t.get("url", ""))
ws = create_connection(page["webSocketDebuggerUrl"], timeout=15)
ws.send(
    json.dumps(
        {
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {
                "expression": r"""
(() => {
  const pane=document.querySelector('#pane-detail');
  const item=[...pane.querySelectorAll('.el-form-item')].find(it=>
    /estado de origem/i.test(it.querySelector('.el-form-item__label')?.innerText||'')
  );
  const before=(item.querySelector('input.el-input__inner')?.value||'');
  const sel=item.querySelector('.el-select');
  if (sel) sel.dispatchEvent(new MouseEvent('mouseenter',{bubbles:true}));
  const clear=item.querySelector('.el-icon-circle-close, i.el-input__icon.el-icon-circle-close');
  if (clear) { clear.click(); }
  else {
    const inp=item.querySelector('input.el-input__inner');
    const desc=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value');
    if (desc&&desc.set) desc.set.call(inp,''); else inp.value='';
    inp.dispatchEvent(new Event('input',{bubbles:true}));
    inp.dispatchEvent(new Event('change',{bubbles:true}));
  }
  const after=(item.querySelector('input.el-input__inner')?.value||'');
  return {before, after, cleared: !after};
})()
""",
                "returnByValue": True,
            },
        }
    )
)
while True:
    r = json.loads(ws.recv())
    if r.get("id") == 1:
        print("estado", r.get("result", {}).get("result", {}).get("value"))
        break
ws.close()
