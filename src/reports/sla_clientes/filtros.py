"""Definição dos 8 filtros independentes — Taxa de cumprimento de prazo (Detalhes).

Cada filtro tem um ID estável (pasta/log/arquivo) e as regras de seleção.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FiltroSla:
    """Um conjunto de filtros a aplicar antes de Consultar → Exportar."""

    id: str
    nome_log: str
    # Valores exatos a marcar em Origem do pedido (None = não mexe / regra especial)
    origens: tuple[str, ...] | None = None
    # Critério de pontualidade (um valor)
    criterio_pontualidade: str | None = None
    # Cliente/código (ex.: filtro Mercado D2D)
    cliente_codigo: str | None = None
    # Origem vazia/nula
    origem_vazia: bool = False
    # Filtro 8: selecionar todos e excluir
    origem_todos_menos: tuple[str, ...] | None = None
    # Exclusão por substring case-insensitive (além da lista)
    origem_excluir_contem: tuple[str, ...] = ()
    # Comuns da aba Detalhes
    tipo_data: str = "previsao"  # coleta | entrega | previsao
    tipo_entrega: str = "Tentativa de entrega"
    aba: str = "detalhes"


# --- 8 filtros da especificação ---

FILTRO_CAINIAO = FiltroSla(
    id="cainiao_hangzhou",
    nome_log="FILTRO 1 – CAINIAO HANGZHOU",
    origens=("CAINIAO-HANGZHOU",),
    criterio_pontualidade="CAINIAOHANGZHOU",
)

FILTRO_KWAI = FiltroSla(
    id="kwai",
    nome_log="FILTRO 2 – KWAI",
    origens=("Kwai",),
    criterio_pontualidade="Kwai",
)

FILTRO_TEMU = FiltroSla(
    id="temu",
    nome_log="FILTRO 3 – TEMU",
    # Nomes EXATOS do dropdown (site: "TEMU LM (TUB)", NÃO "TEM LM (TUB)")
    origens=("TEMU CBT", "TEMU D2D", "TEMU LM", "TEMU LM (TUB)"),
    criterio_pontualidade="Temu_LM",
)

FILTRO_SHEIN = FiltroSla(
    id="shein",
    nome_log="FILTRO 4 – SHEIN",
    origens=("SHEIN NewD2D", "SHEIN-SR", "sheinDIR"),
    criterio_pontualidade="SHEIN",
)

FILTRO_SHOPEE = FiltroSla(
    id="shopee",
    nome_log="FILTRO 5 – SHOPEE",
    origens=("SHOPEE",),
    criterio_pontualidade="SHOPEE",
)

FILTRO_MERCADO = FiltroSla(
    id="mercado",
    nome_log="FILTRO 6 – MERCADO",
    origens=("MERCADO", "MERCADO CBT"),
    criterio_pontualidade="MERCADO DESAFIO",
)

FILTRO_MERCADO_D2D = FiltroSla(
    id="mercado_d2d",
    nome_log="FILTRO 7 – MERCADO D2D",
    origens=None,
    origem_vazia=True,
    criterio_pontualidade="Mercado D2D",
    cliente_codigo="J0086031854",
)

# Lista explícita de exclusão + substrings (site real: Kwai-R/Kwai-SR, NÃO Kway-*)
_EXCLUIR_ORIGENS_JT = (
    # Cainiao
    "cainiao",
    "CAINIAO-HANGZHOU",
    "Cainiao3PL",
    # Kwai (nomes EXATOS do dropdown)
    "Kwai",
    "Kwai-FM",
    "Kwai-R",
    "Kwai-SR",
    # Temu
    "Temu Cainiao GRU",
    "TEMU CBT",
    "TEMU D2D",
    "TEMU LM",
    "TEMU LM (TUB)",
    "TEMU LM2",
    "TEMU ReversaBR",
    "TEMU ReversaBRE",
    "Temu ReversaJTBR-BRE",
    "Temu-correios",
    "Temu-reversa",
    "TemuReversaJTBR",
    "TemuReversaJTBRE",
    # Shein
    "SHEIN",
    "SHEIN CC+LM",
    "SHEIN NewD2D",
    "SHEIN-FM",
    "SHEIN-SR",
    "SHEIND2D",
    "sheinDIR",
    # Shopee
    "SHOPEE",
    "SHOPEE CB",
    "SIM_SHOPEE",
    # Mercado (NÃO excluir MERCADOMOVEIS — não é o marketplace MERCADO)
    "MERCADO",
    "MERCADO CBT",
    "MERCADO NED",
    # TikTok
    "TikTok",
    "TIKTOK_RETURN",
    "TIKTOKBRASIL",
)

FILTRO_JT = FiltroSla(
    id="jt_exclusao",
    nome_log="FILTRO 8 – J&T (EXCLUSÃO DE ORIGENS)",
    origens=None,
    origem_todos_menos=_EXCLUIR_ORIGENS_JT,
    # substring pega variações (Kwai-*, TEMU*, SHEIN*, etc.)
    # sem 'mercado' aqui — senão excluía MERCADOMOVEIS; Mercado fica só na lista exata
    origem_excluir_contem=(
        "temu",
        "shein",
        "kwai",
        "cainiao",
        "shopee",
        "tiktok",
    ),
    criterio_pontualidade="J&T",
)

FILTROS_SLA: tuple[FiltroSla, ...] = (
    FILTRO_CAINIAO,
    FILTRO_KWAI,
    FILTRO_TEMU,
    FILTRO_SHEIN,
    FILTRO_SHOPEE,
    FILTRO_MERCADO,
    FILTRO_MERCADO_D2D,
    FILTRO_JT,
)


def filtro_por_id(filtro_id: str) -> FiltroSla:
    for f in FILTROS_SLA:
        if f.id == filtro_id:
            return f
    raise KeyError(f"Filtro desconhecido: {filtro_id}")

