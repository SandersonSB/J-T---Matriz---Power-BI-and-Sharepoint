from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from src.auth import LoginJms
from src.reports import REPORT_REGISTRY, BaseReport

from .logger import RunLogger
from .runner import ReportRunner


class Orquestrador:
    """Lê a agenda e decide quais relatórios devem rodar agora.

    Fluxo: login JMS (se necessário) → seleciona relatórios → executa um a um.
    """

    def __init__(
        self,
        schedule_path: Path | str,
        data_dir: Path | str,
        logs_dir: Path | str,
        env_path: Path | str | None = None,
    ) -> None:
        self.schedule_path = Path(schedule_path)
        self.data_dir = Path(data_dir)
        self.logs_dir = Path(logs_dir)
        self.env_path = (
            Path(env_path) if env_path else self.schedule_path.parent.parent / ".env"
        )
        self.schedule = self._load_schedule()
        self.ultimo_log_txt: Path | None = None

    def _load_schedule(self) -> dict[str, Any]:
        if not self.schedule_path.exists():
            raise FileNotFoundError(f"Agenda não encontrada: {self.schedule_path}")
        with self.schedule_path.open(encoding="utf-8") as fh:
            data = json.load(fh)
        if "reports" not in data:
            raise ValueError("schedule.json precisa ter a chave 'reports'")
        return data

    def _matches_time(self, rules: dict[str, Any], now: datetime) -> bool:
        if not rules.get("enabled", True):
            return False

        hour_rule = rules.get("hour", "*")
        minute_rule = rules.get("minute", 0)

        hour_ok = (
            hour_rule == "*"
            or (isinstance(hour_rule, list) and now.hour in hour_rule)
            or hour_rule == now.hour
        )
        minute_ok = minute_rule == "*" or minute_rule == now.minute
        return bool(hour_ok and minute_ok)

    def get_due_reports(self, now: datetime | None = None) -> list[str]:
        now = now or datetime.now()
        due: list[str] = []
        for name, rules in self.schedule.get("reports", {}).items():
            if self._matches_time(rules or {}, now):
                due.append(name)
        return due

    def _build_report(self, name: str) -> BaseReport:
        report_cls = REPORT_REGISTRY.get(name)
        if report_cls is None:
            raise KeyError(
                f"Relatório '{name}' está na agenda, mas não existe em REPORT_REGISTRY"
            )
        return report_cls(name=name, data_dir=self.data_dir)

    def _precisa_login(self, names: list[str]) -> bool:
        for name in names:
            report_cls = REPORT_REGISTRY.get(name)
            if report_cls is not None and getattr(report_cls, "requires_login", True):
                return True
        return False

    def testar_login(
        self,
        headless: bool | None = None,
        chrome_real: bool | None = None,
    ) -> bool:
        logger = RunLogger(self.logs_dir)
        logger.start_run()
        login = LoginJms(
            logger=logger,
            env_path=self.env_path,
            headless=headless,
            chrome_real=chrome_real,
        )
        try:
            login.entrar()
            ok = login.esta_logado()
            logger.end_run(
                status="ok" if ok else "error",
                message="Teste de login finalizado",
            )
            return ok
        except Exception as exc:  # noqa: BLE001
            logger.end_run(status="error", message=str(exc))
            return False
        finally:
            login.fechar()

    def preparar_sessao_producao(
        self,
        *,
        headless: bool | None = None,
        chrome_real: bool | None = None,
        manter_aberto: bool = True,
        aguardar_fluxo: bool = True,
        fluxos_pendentes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Login → idioma PT → URL de sucesso → (opcional) mensagem aguardando fluxo."""
        logger = RunLogger(self.logs_dir)
        logger.start_run()
        login = LoginJms(
            logger=logger,
            env_path=self.env_path,
            headless=headless,
            chrome_real=chrome_real,
        )
        out: dict[str, Any] = {"ok": False}
        try:
            login.entrar()
            if not login.esta_logado():
                logger.end_run(
                    status="error",
                    message="Login terminou sem sessão válida. Veja o log .txt.",
                )
                print(f"\n📄 Log legível: {logger.human_path}\n")
                return out

            pos = login.preparar_pos_login()
            out["idioma"] = pos.get("idioma")
            out["url_sucesso"] = pos.get("url_sucesso")
            out["ok"] = True

            if aguardar_fluxo:
                pendentes = fluxos_pendentes or []
                msg = (
                    "Sessão pronta na URL de sucesso. "
                    "Aguardando fluxo executar"
                )
                if pendentes:
                    msg += (
                        " (ainda em dev / não habilitado em produção: "
                        f"{', '.join(pendentes)})"
                    )
                else:
                    msg += " (nenhum fluxo de relatório liberado em Producao ainda)"
                logger.log(
                    report="producao",
                    step="aguardar_fluxo",
                    status="ok",
                    message=msg,
                )
                print(f"\n>>> {msg}\n")
                out["aguardar_fluxo"] = msg

            logger.end_run(
                status="ok",
                message="Login + idioma PT + URL de sucesso OK.",
            )
            print(f"\n📄 Log legível: {logger.human_path}\n")
            return out
        except Exception as exc:  # noqa: BLE001
            logger.end_run(
                status="error",
                message=f"Preparação de sessão interrompida: {exc}",
            )
            print(f"\n📄 Para ver onde parou, abra: {logger.human_path}\n")
            out["erro"] = str(exc)
            return out
        finally:
            if manter_aberto:
                login.fechar(encerrar_chrome=False)
            else:
                login.fechar()

    def run(
        self,
        force_reports: list[str] | None = None,
        now: datetime | None = None,
        headless: bool | None = None,
        chrome_real: bool | None = None,
        keep_open: bool = False,
    ) -> dict[str, str]:
        """Executa os relatórios devidos (ou a lista forçada)."""
        logger = RunLogger(self.logs_dir)
        logger.start_run()

        now = now or datetime.now()
        names = force_reports if force_reports is not None else self.get_due_reports(now)

        logger.log(
            report="orquestrador",
            step="select",
            status="ok",
            message=f"Relatórios selecionados: {names or 'nenhum'}",
            extra={
                "force": force_reports is not None,
                "when": now.isoformat(timespec="seconds"),
            },
        )

        results: dict[str, str] = {}
        if not names:
            logger.end_run(
                status="ok",
                message="Nenhum relatório para executar neste horário",
            )
            return results

        login: LoginJms | None = None
        overall = "ok"

        try:
            if self._precisa_login(names):
                logger.log(
                    report="orquestrador",
                    step="login",
                    status="running",
                    message="Iniciando autenticação no JMS",
                )
                login = LoginJms(
                    logger=logger,
                    env_path=self.env_path,
                    headless=headless,
                    chrome_real=chrome_real,
                )
                login.entrar()
                try:
                    pos = login.preparar_pos_login()
                    logger.log(
                        report="orquestrador",
                        step="pos_login",
                        status="ok",
                        message=(
                            f"Idioma/URL ok idioma={pos.get('idioma')} "
                            f"url={pos.get('url_sucesso')}"
                        ),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.log(
                        report="orquestrador",
                        step="pos_login",
                        status="error",
                        message=str(exc),
                    )
                logger.log(
                    report="orquestrador",
                    step="login",
                    status="ok",
                    message="Autenticação JMS concluída",
                )

            runner = ReportRunner(logger)
            for name in names:
                try:
                    report = self._build_report(name)
                    setattr(report, "_run_logger", logger)
                    if login is not None and report.requires_login:
                        report.set_sessao(login)
                    results[name] = runner.execute(report)
                except Exception as exc:  # noqa: BLE001
                    overall = "error"
                    results[name] = "error"
                    logger.log(
                        report=name,
                        step="orquestrador",
                        status="error",
                        message=str(exc),
                    )
        except Exception as exc:  # noqa: BLE001
            overall = "error"
            logger.log(
                report="orquestrador",
                step="login",
                status="error",
                message=str(exc),
            )
        finally:
            if login is not None and not keep_open:
                login.fechar()
            elif login is not None and keep_open:
                logger.log(
                    report="orquestrador",
                    step="keep_open",
                    status="ok",
                    message="Navegador mantido aberto para estudo da tela",
                )

        if any(status == "error" for status in results.values()):
            overall = "error"

        logger.end_run(
            status=overall,
            message=f"Resultados: {results}",
        )
        self.ultimo_log_txt = getattr(logger, "human_path", None)
        if self.ultimo_log_txt:
            print(f"\n📄 Log legível: {self.ultimo_log_txt}\n")
        return results
