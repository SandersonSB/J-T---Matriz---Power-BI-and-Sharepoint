from __future__ import annotations

from src.reports.base import BaseReport, ReiniciarSessao
from .logger import RunLogger


class ReportRunner:
    """Executa um relatório etapa por etapa e registra cada passo no log."""

    STEPS = ("prepare", "download", "save", "cleanup")

    def __init__(self, logger: RunLogger) -> None:
        self.logger = logger

    def execute(self, report: BaseReport) -> str:
        name = report.name
        self.logger.log(
            report=name,
            step="start",
            status="ok",
            message="Início do relatório",
        )

        try:
            self.logger.log(report=name, step="prepare", status="running")
            report.prepare()
            self.logger.log(report=name, step="prepare", status="ok")

            self.logger.log(report=name, step="download", status="running")
            payload = report.download()
            self.logger.log(
                report=name,
                step="download",
                status="ok",
                message="Download concluído",
            )

            self.logger.log(report=name, step="save", status="running")
            saved_path = report.save(payload)
            self.logger.log(
                report=name,
                step="save",
                status="ok",
                message="Arquivo salvo",
                extra={"file_path": str(saved_path)},
            )

            self.logger.log(report=name, step="cleanup", status="running")
            report.cleanup()
            self.logger.log(report=name, step="cleanup", status="ok")

            self.logger.log(
                report=name,
                step="done",
                status="ok",
                message="Relatório finalizado com sucesso",
            )
            return "ok"

        except ReiniciarSessao as exc:
            self.logger.log(
                report=name,
                step="error",
                status="error",
                message=str(exc),
            )
            try:
                report.cleanup()
            except Exception:  # noqa: BLE001
                pass
            raise
        except Exception as exc:  # noqa: BLE001
            self.logger.log(
                report=name,
                step="error",
                status="error",
                message=str(exc),
            )
            try:
                report.cleanup()
            except Exception:  # noqa: BLE001
                pass
            return "error"
