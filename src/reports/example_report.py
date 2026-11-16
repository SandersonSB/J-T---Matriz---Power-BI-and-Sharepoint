from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from .base import BaseReport


class ExampleReport(BaseReport):
    """Relatório placeholder para validar orquestrador + logs.

    Troque este módulo pelo download real do site quando estiver pronto.
    """

    requires_login = False

    def prepare(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def download(self) -> dict[str, Any]:
        return {
            "report": self.name,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "rows": [
                {"id": 1, "value": "exemplo-a"},
                {"id": 2, "value": "exemplo-b"},
            ],
        }

    def save(self, payload: Any) -> Path:
        import json

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = self.output_dir / f"{self.name}_{timestamp}.json"
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return target
