"""Gera wrappers .py que carregam o bytecode .pyc (recuperação temporária)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PARES = [
    (
        ROOT / "src/core/__pycache__/orquestrador.cpython-315.pyc",
        ROOT / "src/core/orquestrador.py",
        "src.core.orquestrador",
    ),
    (
        ROOT / "src/auth/__pycache__/login_jms.cpython-315.pyc",
        ROOT / "src/auth/login_jms.py",
        "src.auth.login_jms",
    ),
    (
        ROOT / "src/auth/__pycache__/captcha_tencent.cpython-315.pyc",
        ROOT / "src/auth/captcha_tencent.py",
        "src.auth.captcha_tencent",
    ),
]

TEMPLATE = '''\
"""Wrapper temporário: carrega implementação a partir do .pyc recuperado."""
from __future__ import annotations

import importlib.util
from pathlib import Path

_PYC = Path(__file__).resolve().parent / {pyc_rel!r}
_spec = importlib.util.spec_from_file_location({mod!r}, _PYC)
if _spec is None or _spec.loader is None:
    raise ImportError(f"Não foi possível carregar {{_PYC}}")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
globals().update({{k: v for k, v in vars(_mod).items() if not k.startswith("__")}})
__all__ = [k for k in globals() if not k.startswith("_")]
'''


def main() -> None:
    for pyc, dest, mod in PARES:
        if not pyc.exists():
            print("MISSING pyc", pyc)
            continue
        # backup fonte antiga
        if dest.exists() and dest.stat().st_size > 100:
            bak = dest.with_suffix(dest.suffix + ".bak_antigo")
            if not bak.exists():
                bak.write_bytes(dest.read_bytes())
                print("backup", bak)
        rel = pyc.relative_to(dest.parent).as_posix()
        dest.write_text(TEMPLATE.format(pyc_rel=rel, mod=mod), encoding="utf-8")
        print("wrapper", dest, "->", pyc.name)


if __name__ == "__main__":
    main()
