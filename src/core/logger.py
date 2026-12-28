from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any


class RunLogger:
    """Grava cada execução em JSONL, TXT e no console.

    Cada linha tem: run_id, report, step, status, message, timestamp.
    Facilita auditar o que rodou e em qual etapa parou.
    """

    def __init__(self, logs_dir: Path | str) -> None:
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]
        self._started_at = datetime.now()
        day_folder = self.logs_dir / self._started_at.strftime("%Y-%m-%d")
        day_folder.mkdir(parents=True, exist_ok=True)
        self._file_path = day_folder / f"run_{self.run_id}.jsonl"
        self._txt_path = day_folder / f"run_{self.run_id}.txt"

    @property
    def file_path(self) -> Path:
        return self._file_path

    @property
    def txt_path(self) -> Path:
        return self._txt_path

    def log(
        self,
        *,
        report: str,
        step: str,
        status: str,
        message: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "run_id": self.run_id,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "report": report,
            "step": step,
            "status": status,
            "message": message,
        }
        if extra:
            entry["extra"] = extra

        with self._file_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

        linha = f"{entry['timestamp']}  {status:<5}  {report}  {step}"
        if message:
            linha += f"  {message}"
        with self._txt_path.open("a", encoding="utf-8") as fh:
            fh.write(linha + "\n")

        print(linha)
        return entry

    def start_run(self) -> None:
        self.log(
            report="orquestrador",
            step="start",
            status="ok",
            message="Execução iniciada",
            extra={
                "log_file": str(self._file_path),
                "log_txt": str(self._txt_path),
            },
        )

    def end_run(self, status: str = "ok", message: str = "Execução finalizada") -> None:
        elapsed = (datetime.now() - self._started_at).total_seconds()
        self.log(
            report="orquestrador",
            step="end",
            status=status,
            message=message,
            extra={"elapsed_seconds": round(elapsed, 2)},
        )
