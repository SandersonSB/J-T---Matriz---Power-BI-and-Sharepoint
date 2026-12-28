"""SLA SHEIN — três relatórios, na frente do SLA Clientes.

Cada um abre uma aba na sessão já logada do projeto.
O arquivo final segue o modelo de 29/11 e só entra na pasta
no dia que o atalho ainda não cobre.
"""

from src.reports.sla_shein.colunas import (
    ABA_ENTREGAS,
    ABA_HANDOVER,
    ABA_REMESSAS,
    CLIENTES_REMESSAS,
    COLUNAS_ENTREGAS,
    COLUNAS_HANDOVER,
    COLUNAS_REMESSAS,
    LIMITE_GRID_BIPAGEM,
)
from src.reports.sla_shein.entregas import SlaSheinEntregas, SlaSheinEntregasColher
from src.reports.sla_shein.handover import SlaSheinHandover
from src.reports.sla_shein.plano import (
    PREFIXO_ENTREGAS,
    PREFIXO_HANDOVER,
    PREFIXO_REMESSAS,
    dias_faltantes,
    janela_tres_meses,
    nome_arquivo_dia,
    pastas_shein,
)
from src.reports.sla_shein.remessas import SlaSheinGestaoRemessas
from src.reports.sla_shein.sharepoint import SlaSheinSharepoint

__all__ = [
    "ABA_ENTREGAS",
    "ABA_HANDOVER",
    "ABA_REMESSAS",
    "CLIENTES_REMESSAS",
    "COLUNAS_ENTREGAS",
    "COLUNAS_HANDOVER",
    "COLUNAS_REMESSAS",
    "LIMITE_GRID_BIPAGEM",
    "PREFIXO_ENTREGAS",
    "PREFIXO_HANDOVER",
    "PREFIXO_REMESSAS",
    "dias_faltantes",
    "janela_tres_meses",
    "nome_arquivo_dia",
    "pastas_shein",
    "SlaSheinEntregas",
    "SlaSheinEntregasColher",
    "SlaSheinGestaoRemessas",
    "SlaSheinHandover",
    "SlaSheinSharepoint",
]
