"""Recupera fontes do SLA a partir do segment_002.md (últimos Write por arquivo)."""

from __future__ import annotations

import re
from pathlib import Path

SEG = Path(
    r"c:\Users\sanderson.batista\.cursor\projects"
    r"\c-Users-sanderson-batista-Desktop-Automation-Project"
    r"\agent-transcripts\bcbf19aa-ed8e-4e36-9c85-f5c0a8a6657e"
    r"\compaction\segment_002.md"
)
OUT_ROOT = Path(__file__).resolve().parents[1]

WANTED_NAMES = {
    "filtros.py",
    "acoes.py",
    "armazenamento.py",
    "campos.py",
    "inventario.py",
    "taxa_cumprimento_prazo.py",
    "producao.py",
    "idioma_pt.py",
    "main.py",
    "captcha_tencent.py",
}
WANTED_SUFFIXES = (
    "sla_clientes/__init__.py",
    "src/reports/__init__.py",
    "src/auth/__init__.py",
    "src/core/__init__.py",
)


def main() -> None:
    text = SEG.read_text(encoding="utf-8", errors="replace")
    # Blocos: - path: ...\n- contents: ... até próximo marcador
    pattern = re.compile(
        r"- path: (?P<path>[^\n]+)\n- contents: (?P<body>.*?)(?=\n\[tool_response\]|\n### Turn|\n\[tool_request:|\Z)",
        re.S,
    )
    last: dict[str, tuple[str, str]] = {}
    for m in pattern.finditer(text):
        path = m.group("path").strip()
        body = m.group("body")
        key = path.replace("\\", "/")
        name = Path(path).name
        if name not in WANTED_NAMES and not any(key.endswith(s) for s in WANTED_SUFFIXES):
            continue
        last[key] = (path, body)

    print(f"blocos úteis: {len(last)}")
    for key, (path, body) in sorted(last.items()):
        # só restaura arquivos do projeto Automation Project
        if "Automation Project" not in path:
            continue
        # normaliza path Windows
        rel = path.split("Automation Project", 1)[-1].lstrip("\\/")
        dest = OUT_ROOT / rel
        # limpa possível indentação residual do markdown? contents já vem cru
        # remove trailing markers acidentais
        content = body
        if content.startswith("\n"):
            content = content[1:]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        print(f"OK {dest} ({len(content)} chars)")


if __name__ == "__main__":
    main()
