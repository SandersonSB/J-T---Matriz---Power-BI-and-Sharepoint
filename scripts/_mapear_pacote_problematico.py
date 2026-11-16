"""Abre Monitoramento de pacote problemático e dumpa todos os campos da tela."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from src.auth.login_jms import LoginJms
from src.reports.sla_clientes.pacote_problematico.dump_js import DUMP_JS

URL = (
    "https://jmsbr.jtjms-br.com/app/serviceQualityIndex/problemPieceQueryCenter"
    "?title=Monitoramento%20de%20pacote%20problemática&moduleCode=&fineUrl="
)


def main() -> int:
    out_dir = ROOT / "data" / "sla_clientes" / "pacote_problematico"
    out_dir.mkdir(parents=True, exist_ok=True)

    login = LoginJms(chrome_real=True)
    driver = login.garantir_sessao()
    print(f"Abrindo: {URL}", flush=True)
    driver.get(URL)
    time.sleep(3.5)
    for _ in range(20):
        n = driver.execute_script(
            "return document.querySelectorAll('.el-form-item').length"
        )
        if n and int(n) > 0:
            break
        time.sleep(0.5)
    time.sleep(1.0)

    dump = driver.execute_script(DUMP_JS)
    if not isinstance(dump, dict):
        print(f"DUMP falhou: {dump!r}", flush=True)
        return 1

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = out_dir / f"mapa_tela_{ts}.json"
    json_path.write_text(
        json.dumps(dump, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "mapa_tela_atual.json").write_text(
        json.dumps(dump, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"URL={dump.get('url')}", flush=True)
    print(f"title={dump.get('title')}", flush=True)
    print(f"counts={dump.get('counts')}", flush=True)
    print("\n=== FORM ITEMS ===", flush=True)
    for it in dump.get("form_items") or []:
        phs = [x.get("ph") for x in (it.get("inputs") or []) if x.get("ph")]
        print(
            f"  [{it.get('i')}] {it.get('label')!r} kind={it.get('kind')} "
            f"tags={it.get('tags')} radios={it.get('radios')} ph={phs}",
            flush=True,
        )
    print("\n=== BOTOES ===", flush=True)
    for b in dump.get("botoes") or []:
        print(f"  [{b.get('i')}] {b.get('text')!r}", flush=True)
    print("\n=== ABAS ===", flush=True)
    for a in dump.get("abas") or []:
        print(f"  [{a.get('i')}] {a.get('text')!r} active={a.get('active')}", flush=True)
    print("\n=== TABLE HEADERS ===", flush=True)
    for h in dump.get("table_headers") or []:
        print(f"  - {h}", flush=True)

    print(f"\nSalvo: {json_path}", flush=True)
    print("MAPA_OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
