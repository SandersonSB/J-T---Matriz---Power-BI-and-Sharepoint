"""Impede o Windows de suspender enquanto a automação roda."""

from __future__ import annotations

import os
import sys
import threading
from contextlib import contextmanager
from typing import Iterator


# SetThreadExecutionState flags
_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001  # não suspender o PC
_ES_DISPLAY_REQUIRED = 0x00000002  # não apagar a tela


def _habilitado() -> bool:
    return os.getenv("JMS_KEEP_AWAKE", "true").strip().lower() in {
        "1",
        "true",
        "yes",
        "sim",
        "on",
    }


def _manter_tela() -> bool:
    return os.getenv("JMS_KEEP_DISPLAY", "true").strip().lower() in {
        "1",
        "true",
        "yes",
        "sim",
        "on",
    }


def _set_state(flags: int) -> None:
    if sys.platform != "win32":
        return
    import ctypes

    ctypes.windll.kernel32.SetThreadExecutionState(flags)


def impedir_suspensao() -> None:
    """Marca: PC (e tela) não dormem até liberar."""
    if not _habilitado() or sys.platform != "win32":
        return
    flags = _ES_CONTINUOUS | _ES_SYSTEM_REQUIRED
    if _manter_tela():
        flags |= _ES_DISPLAY_REQUIRED
    _set_state(flags)


def liberar_suspensao() -> None:
    """Volta o comportamento normal de energia do Windows."""
    if sys.platform != "win32":
        return
    _set_state(_ES_CONTINUOUS)


@contextmanager
def manter_computador_ligado() -> Iterator[bool]:
    """Anti-sleep enquanto o bloco roda; renova a cada 60s e libera no finally."""
    if not _habilitado() or sys.platform != "win32":
        yield False
        return

    stop = threading.Event()

    def _pulse() -> None:
        while not stop.wait(60.0):
            try:
                impedir_suspensao()
            except Exception:  # noqa: BLE001
                pass

    impedir_suspensao()
    t = threading.Thread(target=_pulse, name="keep_awake", daemon=True)
    t.start()
    print(
        "[keep_awake] Windows não vai suspender enquanto a automação rodar "
        f"(tela={'ligada' if _manter_tela() else 'pode apagar'})",
        flush=True,
    )
    try:
        yield True
    finally:
        stop.set()
        liberar_suspensao()
        print("[keep_awake] Suspensão do Windows liberada de novo", flush=True)
