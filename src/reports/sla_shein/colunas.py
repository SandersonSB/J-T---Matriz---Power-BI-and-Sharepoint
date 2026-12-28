"""Modelos congelados dos arquivos já depositados em 29/11/2026.

Coluna nova do JMS não entra. Coluna do modelo que o JMS deixar de
mandar sai vazia. A ordem daqui é a ordem do arquivo final.
"""

from __future__ import annotations

# Query shein entregas - 29-11.xlsx, aba Sheet0.
COLUNAS_ENTREGAS: tuple[str, ...] = (
    "Número de pedido JMS",
    "Número do lote",
    "Chip No.",
    "Tipo de bipagem",
    "Tempo de digitalização",
    "Base de escaneamento",
    "Parada anterior ou próxima",
    "Saída do dia",
    "Quantidade de volumes",
    "Peso",
    "Tipo de peso",
    "Tipo de produto",
    "Modal",
    "Base remetente",
    "Nome do Cliente",
    "Digitalizador",
    "Digitalizador No.",
    "Correio de coleta ou entrega",
    "Número de correio de coleta ou entrega",
    "Signatário",
    "Origem de dados",
    "Observações",
    "Tempo de upload",
    "Dispositivo No.",
    "Celular No.",
    "Comprimento",
    "Largura",
    "Alto",
    "Peso volumétrico",
    "CEP de origem",
    "CEP destino",
    "Número da tarefa",
    "Selo de veículo",
    "Nome da linha",
    "Reserva No,",
    "Tipo problemático",
    "Descrição de Pacote Problemático",
    "Tipos de pacote não expedido",
    "Descrição de pacotes não expedidos",
    "Contato da área de agência",
    "Endereço da área de agência",
    "Município de Destino",
    "Estado da cidade de destino",
    "Unidade de destino",
    "Nome do cliente2",
    "Peso Faturado",
    "Nome da origem do pedido",
)

ABA_ENTREGAS = "Sheet0"

# Query Gestão de Remessas - 29-11.xlsx, aba Exportar pedido JMS de envio.
COLUNAS_REMESSAS: tuple[str, ...] = (
    "Encomenda No.",
    "Número do pedido JMS",
    "Nome do cliente",
    "Hora de envio",
    "Centro financeiro de remessa",
    "Estação de origem",
    "Origem",
    "Base de entrega",
    "Destino",
    "Quantidade de volumes",
    "Prazo de Vencimento",
    "Frete total",
    "Frete peso",
    "Valor Mercadoria",
    "Outras taxas a receber",
    "Taxa de artesanato",
    "Frete a pagar no destino",
    "CEP Destino",
    "Número do cliente",
    "Marca de pacote problemático",
    "Horário da entrega",
    "Cidade Destino",
    "UF Destino",
    "Tempo de registro de pacote problemático",
    "Motivos da anomalia",
    "Tempo de digitação",
    "Tempo de entrega",
    "PDD de Entrega",
    "Horário da última atualização",
    "Tempo de coleta",
    "Estação de coleta",
    "Marca de assinatura",
    "Horário da última operação",
    "Operação mais recente",
    "Nome do destinatário",
    "Estação de digitação",
    "Correio de coleta",
    "Peso Cubado",
    "Peso Faturado",
    "Chave da Fatura (NFe/DC/DIR)",
    "Remetente",
    "Método de remessa",
)

ABA_REMESSAS = "Exportar pedido JMS de envio"

# Nomes na tela do JMS, antes do renome da query. O export só manda
# a coluna que está ligada. As que o BI usa e a tela esconde ficam aqui.
COLUNAS_REMESSAS_NA_TELA: tuple[str, ...] = (
    "Encomenda No.",
    "Número de pedido JMS",
    "Nome do cliente",
    "Hora de envio",
    "Centro financeiro de remessa",
    "Base remetente",
    "Origem",
    "Base de entrega",
    "Cidade Destino",
    "Cidade",
    "Quantidade de volumes",
    "Prazo de Vencimento",
    "Frete total",
    "Frete peso",
    "Valor Mercadoria",
    "Outras taxas a receber",
    "Taxa de artesanato",
    "Frete a pagar no destino",
    "CEP Destino",
    "Número do cliente",
    "Marca de pacote problemático",
    "Horário da entrega",
    "UF Destino",
    "Tempo de registro de pacote problemático",
    "Motivos da anomalia",
    "Tempo de digitação",
    "Tempo de entrega",
    "PDD de Entrega",
    "Horário atualização de tempo",
    "Tempo de coleta",
    "Estação de coleta",
    "Marca de assinatura",
    "Horário da última operação",
    "Operação mais recente",
    "Nome do destinatário",
    "Estação de digitação",
    "Correio de coleta",
    "Peso Cubado",
    "Peso Faturado",
    "Chave da Fatura (NFe/DC/DIR)",
    "Remetente",
    "Método de remessa",
)

# Query Handover - 29-11.xlsx, aba sheet1.
COLUNAS_HANDOVER: tuple[str, ...] = (
    "运单号",
    "出仓时间",
    "揽收时间",
    "包裹号",
    "取件地址",
)

ABA_HANDOVER = "sheet1"

# Uma consulta só, com os cinco códigos juntos.
CLIENTES_REMESSAS: tuple[str, ...] = (
    "J0086024023",
    "J0086024026",
    "J0086028597",
    "J0086030149",
    "J0086030186",
)

# O grid da Consulta das bipagens aceita até este total por consulta.
LIMITE_GRID_BIPAGEM = 200_000
# 199 mil ainda cabe no teto, mas a grade não devolve o arquivo. Abaixo disso, baixa.
PERTO_DO_TETO_BIPAGEM = 190_000
