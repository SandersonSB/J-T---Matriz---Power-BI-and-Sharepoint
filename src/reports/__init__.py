from .base import BaseReport
from .example_report import ExampleReport
from .sla_clientes import (
    SlaClientesConclusaoSistema,
    SlaClientesPacoteProblematico,
    SlaClientesRessarcimentoMatriz,
    SlaClientesTaxaCumprimentoPrazo,
    SlaClientesTicketComum,
)

# Registro: nome do schedule.json -> classe do relatório
REPORT_REGISTRY: dict[str, type[BaseReport]] = {
    "example_report": ExampleReport,
    "sla_clientes_taxa_cumprimento_prazo": SlaClientesTaxaCumprimentoPrazo,
    "sla_clientes_pacote_problematico": SlaClientesPacoteProblematico,
    "sla_clientes_conclusao_sistema": SlaClientesConclusaoSistema,
    "sla_clientes_ticket_comum": SlaClientesTicketComum,
    "sla_clientes_ressarcimento_matriz": SlaClientesRessarcimentoMatriz,
}

__all__ = [
    "BaseReport",
    "ExampleReport",
    "SlaClientesTaxaCumprimentoPrazo",
    "SlaClientesPacoteProblematico",
    "SlaClientesConclusaoSistema",
    "SlaClientesTicketComum",
    "SlaClientesRessarcimentoMatriz",
    "REPORT_REGISTRY",
]
