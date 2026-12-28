from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from selenium.webdriver.remote.webdriver import WebDriver

    from src.auth.login_jms import LoginJms


class ReiniciarSessao(RuntimeError):
    """A consulta não baixou este horário. Não é grade vazia.

    A sessão recomeça, os outros relatórios vão na frente e a coleta
    das bipagens retoma da última fatia gravada.
    """


class BaseReport(ABC):
    """Classe base de todo relatório.

    Cada relatório concreto implementa prepare / download / save / cleanup.
    """

    requires_login: bool = True

    def __init__(self, name: str, data_dir: Path | str) -> None:
        self.name = name
        self.data_dir = Path(data_dir)
        self.output_dir = self.data_dir / name
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.login: LoginJms | None = None
        self.driver: WebDriver | None = None

    def set_sessao(self, login: LoginJms) -> None:
        """Injeta a sessão autenticada do JMS (após LoginJms.entrar)."""
        self.login = login
        self.driver = login.obter_driver()

    def prepare(self) -> None:
        """Preparação opcional (validação de sessão, pastas)."""
        if self.requires_login and self.driver is None:
            raise RuntimeError(
                f"Relatório '{self.name}' exige login JMS, mas a sessão não foi injetada"
            )

    @abstractmethod
    def download(self) -> Any:
        """Baixa os dados brutos do site / API."""

    def save(self, payload: Any) -> Path:
        """Salva o payload em disco. Pode ser sobrescrito."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = self.output_dir / f"{self.name}_{timestamp}.bin"

        if isinstance(payload, (bytes, bytearray)):
            target.write_bytes(payload)
        elif isinstance(payload, str):
            target = target.with_suffix(".txt")
            target.write_text(payload, encoding="utf-8")
        else:
            target = target.with_suffix(".txt")
            target.write_text(str(payload), encoding="utf-8")

        return target

    def cleanup(self) -> None:
        """Limpeza opcional após save."""
        return None
