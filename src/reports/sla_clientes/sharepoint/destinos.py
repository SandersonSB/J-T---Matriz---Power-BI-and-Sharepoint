"""Destinos remotos SharePoint Online (site SLA / Documentos Compartilhados).

Pastas mapeadas a partir das URLs do site:
  https://tijtexpress.sharepoint.com/sites/SLA/Documentos Compartilhados/...
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class DestinoSharepoint:
    """Um relatório local → pasta remota na biblioteca."""

    chave: str
    pasta_local: str  # sob Sharepoint SLA Clientes/
    prefixo_arquivo: str
    pasta_remota: str  # relativa à raiz do drive (Documentos Compartilhados)


def _env(nome: str, default: str) -> str:
    return (os.getenv(nome) or default).strip()


def destinos_upload() -> tuple[DestinoSharepoint, ...]:
    """Lista fixa de uploads (d-1). Pastas sobrescrevíveis via .env."""
    return (
        DestinoSharepoint(
            chave="Ticket_e_Ressarcimento",
            pasta_local="Ticket_e_Ressarcimento",
            prefixo_arquivo="Ticket_e_Ressarcimento",
            # en-dash (–) como na URL %E2%80%93
            pasta_remota=_env(
                "SHAREPOINT_FOLDER_TICKETS",
                "Tickets – Ticket Comum e Ressarcimento",
            ),
        ),
        DestinoSharepoint(
            chave="taxa_cumprimento_prazo",
            pasta_local="taxa_cumprimento_prazo",
            prefixo_arquivo="taxa_cumprimento_prazo",
            pasta_remota=_env("SHAREPOINT_FOLDER_TAXA", "Relatório SLA"),
        ),
        DestinoSharepoint(
            chave="pacote_problematico",
            pasta_local="pacote_problematico",
            prefixo_arquivo="pacote_problematico",
            pasta_remota=_env(
                "SHAREPOINT_FOLDER_PACOTE", "Insucesso na entrega"
            ),
        ),
        DestinoSharepoint(
            chave="conclusao_sistema",
            pasta_local="conclusao_sistema",
            prefixo_arquivo="conclusao_sistema",
            pasta_remota=_env("SHAREPOINT_FOLDER_CONCLUSAO", "Perdas"),
        ),
    )


SITE_HOST_DEFAULT = "tijtexpress.sharepoint.com"
SITE_PATH_DEFAULT = "/sites/SLA"
DRIVE_NAME_DEFAULT = "Documentos Compartilhados"
