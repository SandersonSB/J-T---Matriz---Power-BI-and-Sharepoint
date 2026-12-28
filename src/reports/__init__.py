from .base import BaseReport
from .example_report import ExampleReport
from .sla_clientes import (
    SlaClientesConclusaoSistema,
    SlaClientesPacoteProblematico,
    SlaClientesRessarcimentoMatriz,
    SlaClientesCsv,
    SlaClientesParquet,
    SlaClientesSharepoint,
    SlaClientesTaxaCumprimentoPrazo,
    SlaClientesTicketComum,
)
from .sharepoint_sync_fim import SharepointSyncFim
from .sla_shein import (
    SlaSheinEntregas,
    SlaSheinEntregasColher,
    SlaSheinGestaoRemessas,
    SlaSheinHandover,
    SlaSheinSharepoint,
)

# Registro: nome do schedule.json -> classe do relatório
REPORT_REGISTRY: dict[str, type[BaseReport]] = {
    "example_report": ExampleReport,
    "sla_clientes_taxa_cumprimento_prazo": SlaClientesTaxaCumprimentoPrazo,
    "sla_clientes_pacote_problematico": SlaClientesPacoteProblematico,
    "sla_clientes_conclusao_sistema": SlaClientesConclusaoSistema,
    "sla_clientes_ticket_comum": SlaClientesTicketComum,
    "sla_clientes_ressarcimento_matriz": SlaClientesRessarcimentoMatriz,
    "sla_clientes_sharepoint": SlaClientesSharepoint,
    "sla_clientes_parquet": SlaClientesParquet,
    "sla_clientes_csv": SlaClientesCsv,
    "sla_shein_entregas": SlaSheinEntregas,
    "sla_shein_entregas_colher": SlaSheinEntregasColher,
    "sla_shein_gestao_remessas": SlaSheinGestaoRemessas,
    "sla_shein_handover": SlaSheinHandover,
    "sla_shein_sharepoint": SlaSheinSharepoint,
    "sla_sharepoint_sync_fim": SharepointSyncFim,
}

__all__ = [
    "BaseReport",
    "ExampleReport",
    "SlaClientesTaxaCumprimentoPrazo",
    "SlaClientesPacoteProblematico",
    "SlaClientesConclusaoSistema",
    "SlaClientesTicketComum",
    "SlaClientesRessarcimentoMatriz",
    "SlaClientesSharepoint",
    "SlaSheinEntregas",
    "SlaSheinGestaoRemessas",
    "SlaSheinHandover",
    "SlaSheinSharepoint",
    "REPORT_REGISTRY",
]
