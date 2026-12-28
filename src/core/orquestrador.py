from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from src.auth import LoginJms
from src.reports import REPORT_REGISTRY, BaseReport
from src.reports.base import ReiniciarSessao

from .logger import RunLogger
from .runner import ReportRunner
from .situacoes import abertas, quadro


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

    def _registrar_quadro(self, logger: RunLogger, momento: str) -> list[str]:
        """Escreve a situação de cada relatório. Devolve as que ainda estão abertas."""
        try:
            linhas = quadro(self.data_dir)
        except Exception as exc:  # noqa: BLE001
            logger.log(
                report="orquestrador",
                step="quadro",
                status="error",
                message=f"Não li a situação dos relatórios: {exc}",
            )
            return []
        abertas_agora = abertas(linhas)
        logger.log(
            report="orquestrador",
            step="quadro",
            status="ok",
            message=f"Situação dos relatórios — {momento}",
        )
        for item in linhas:
            logger.log(
                report="orquestrador",
                step="quadro",
                status="running" if item.aberta else "ok",
                message=item.texto,
            )
        if abertas_agora and momento == "no fim":
            logger.log(
                report="orquestrador",
                step="quadro",
                status="error",
                message=(
                    "A execução não fecha: ainda há relatório aberto. "
                    + " | ".join(abertas_agora[:8])
                ),
            )
        return abertas_agora

    def _parar_fila(self, name: str, logger: RunLogger) -> bool:
        """Central já concluiu e o arquivo não entrou: não abre o próximo relatório."""
        if name not in {"sla_shein_entregas", "sla_shein_entregas_colher"}:
            return False
        try:
            textos = abertas(quadro(self.data_dir))
        except Exception:  # noqa: BLE001
            return False
        concluido = [texto for texto in textos if "Central concluído, falta baixar" in texto]
        if not concluido:
            return False
        logger.log(
            report="orquestrador",
            step="quadro",
            status="error",
            message=(
                "A Central já concluiu e o arquivo não entrou. "
                "Não sigo para o próximo relatório. "
                + concluido[0]
            ),
        )
        return True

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
        self._registrar_quadro(logger, "antes de começar")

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
            sessao_viva = True

            def _relogar() -> bool:
                nonlocal sessao_viva
                if login is None:
                    return False
                try:
                    if login.esta_logado():
                        login.sair()
                    login.entrar()
                except Exception as login_exc:  # noqa: BLE001
                    sessao_viva = False
                    logger.log(
                        report="orquestrador",
                        step="login",
                        status="error",
                        message=(
                            "Login não voltou depois do reinício "
                            f"({type(login_exc).__name__}: {login_exc}). "
                            "O horário das bipagens não foi gravado e não conto como grade vazia."
                        ),
                    )
                    return False
                sessao_viva = True
                try:
                    pos = login.preparar_pos_login()
                    logger.log(
                        report="orquestrador",
                        step="pos_login",
                        status="ok",
                        message=(
                            f"Recomeçou. Idioma/URL ok idioma={pos.get('idioma')} "
                            f"url={pos.get('url_sucesso')}"
                        ),
                    )
                except Exception as pos_exc:  # noqa: BLE001
                    logger.log(
                        report="orquestrador",
                        step="pos_login",
                        status="error",
                        message=str(pos_exc),
                    )
                return True

            def _ficar_na_coleta(name: str, report: BaseReport) -> bool:
                """Ocupado ou login caído não encerra a coleta. Retoma da última fatia."""
                try:
                    espera = max(
                        60.0,
                        float(os.getenv("SHEIN_CENTRAL_ESPERA_S", "10800") or "10800"),
                    )
                except ValueError:
                    espera = 10800.0
                limite = time.time() + espera
                rodada = 0
                _relogar()
                while time.time() < limite:
                    rodada += 1
                    if not sessao_viva:
                        falta = max(0, int(limite - time.time()))
                        logger.log(
                            report=name,
                            step="reinicio",
                            status="running",
                            message=(
                                f"Login não voltou. Espero 60s e tento de novo ({rodada}). "
                                f"Até {falta // 60} min. O horário não foi dado como vazio."
                            ),
                        )
                        time.sleep(min(60.0, max(1.0, limite - time.time())))
                        if time.time() >= limite or not _relogar():
                            continue
                    logger.log(
                        report=name,
                        step="reinicio",
                        status="running",
                        message=(
                            f"Coleta das bipagens de novo ({rodada}), "
                            "a partir da última fatia gravada."
                        ),
                    )
                    try:
                        if login is not None:
                            report.set_sessao(login)
                        results[name] = runner.execute(report)
                        if results[name] == "ok":
                            return True
                        logger.log(
                            report=name,
                            step="reinicio",
                            status="running",
                            message="A coleta não fechou o dia. Tento o horário de novo.",
                        )
                        time.sleep(30)
                    except ReiniciarSessao as de_novo:
                        logger.log(
                            report=name,
                            step="reinicio",
                            status="running",
                            message=str(de_novo),
                        )
                        _relogar()
                results[name] = "error"
                logger.log(
                    report=name,
                    step="reinicio",
                    status="error",
                    message=(
                        "O horário continua pendente depois da espera. "
                        "Não marquei como grade vazia."
                    ),
                )
                return False

            while True:
                recomecar = False
                for name in names:
                    try:
                        report = self._build_report(name)
                        setattr(report, "_run_logger", logger)
                        if not sessao_viva and report.requires_login:
                            overall = "error"
                            results[name] = "error"
                            logger.log(
                                report=name,
                                step="reinicio",
                                status="error",
                                message=(
                                    "Sessão JMS não voltou. Este relatório fica "
                                    "para a próxima execução."
                                ),
                            )
                            continue
                        if login is not None and report.requires_login:
                            report.set_sessao(login)
                        results[name] = runner.execute(report)
                        if results[name] == "error" and self._parar_fila(name, logger):
                            overall = "error"
                            break
                    except ReiniciarSessao as exc:
                        logger.log(
                            report=name,
                            step="reinicio",
                            status="running",
                            message=str(exc),
                        )
                        colher_depois = (
                            name != "sla_shein_entregas_colher"
                            and "sla_shein_entregas_colher" in names
                        )
                        if colher_depois and _relogar():
                            results[name] = "cedeu"
                            logger.log(
                                report=name,
                                step="reinicio",
                                status="ok",
                                message=(
                                    "Consulta ocupada. Gestão, Handover e SLA Clientes "
                                    "vão na frente. A coleta do fim retoma este horário. "
                                    "Nada deste intervalo foi gravado."
                                ),
                            )
                            continue
                        if not _ficar_na_coleta(name, report):
                            overall = "error"
                        continue
                    except Exception as exc:  # noqa: BLE001
                        overall = "error"
                        results[name] = "error"
                        logger.log(
                            report=name,
                            step="orquestrador",
                            status="error",
                            message=str(exc),
                        )
                if not recomecar:
                    try:
                        bipagens_abertas = [
                            texto
                            for texto in abertas(quadro(self.data_dir))
                            if texto.startswith("bipagens")
                        ]
                    except Exception:  # noqa: BLE001
                        bipagens_abertas = []
                    if bipagens_abertas:
                        logger.log(
                            report="orquestrador",
                            step="quadro",
                            status="running",
                            message=(
                                "Bipagens ainda abertas. Não encerro. "
                                "A coleta reabre a URL e segue. "
                                + " | ".join(bipagens_abertas)
                            ),
                        )
                        names = ["sla_shein_entregas_colher"]
                        time.sleep(5)
                        continue
                    break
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
        abertas_fim = self._registrar_quadro(logger, "no fim")
        if abertas_fim:
            overall = "error"

        fim = f"Resultados: {results}"
        if abertas_fim:
            fim += " Ainda aberto: " + " | ".join(abertas_fim[:6])
        logger.end_run(
            status=overall,
            message=fim,
        )
        self.ultimo_log_txt = getattr(logger, "human_path", None)
        if self.ultimo_log_txt:
            print(f"\n📄 Log legível: {self.ultimo_log_txt}\n")
        return results
