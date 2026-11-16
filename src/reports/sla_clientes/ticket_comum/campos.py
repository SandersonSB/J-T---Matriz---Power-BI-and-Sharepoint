"""Catálogo — Gerenciamento de ticket comum (ordinaryOrder).

Produção (aba Gestão de digitação):
  - data de registro (radio) marcado
  - Número da Remessa marcado
  - Estação de registro VAZIA (limpar HQ | 888888)
  - datas datetime 00:00:00 / 23:59:59
  - auditoria xlsx: ``data de registro``
"""

from __future__ import annotations

from src.reports.sla_clientes.campos import CampoDefesa

COLUNAS_GRADE: tuple[str, ...] = (
    "Número do ticket",
    "Número da Remessa",
    "Tipo de produto",
    "N° pedido do cliente",
    "Origem do Pedido",
    "Fonte dos dados do ticket",
    "Tipo de item problemático nível 1",
    "Tipo de item problemático nível 2",
    "Descrição de item problemático",
    "status de atendimento",
    "Estado de atualização",
    "Status de Chamado",
    "Estação de aceitação",
    "Estação de registro",
    "data de registro",
    "Data de processamento de retorno",
    "Hora de envio",
    "Operação",
    "Nº",
)

CATALOGO: tuple[CampoDefesa, ...] = (
    CampoDefesa(
        id="aba_gestao_digitacao",
        tipo="tab",
        descricao="Gestão de digitação",
        aliases_texto=("gestao de digitacao", "digitacao"),
        exigir_alias_min_len=6,
    ),
    CampoDefesa(
        id="radio_data_registro",
        tipo="radio",
        descricao="data de registro",
        aliases_texto=("data de registro",),
        aliases_value=("1",),
    ),
    CampoDefesa(
        id="radio_numero_remessa",
        tipo="radio",
        descricao="Número da Remessa",
        aliases_texto=("numero da remessa",),
        aliases_value=("1",),
    ),
    CampoDefesa(
        id="estacao_registro",
        tipo="select",
        descricao="Estação de registro",
        aliases_texto=("estacao de registro",),
    ),
    CampoDefesa(
        id="btn_consultar",
        tipo="button",
        descricao="Consultar",
        aliases_texto=("consultar",),
    ),
    CampoDefesa(
        id="btn_exportar",
        tipo="button",
        descricao="Exportar",
        aliases_texto=("exportar",),
    ),
    CampoDefesa(
        id="btn_limpar",
        tipo="button",
        descricao="Limpar",
        aliases_texto=("limpar",),
    ),
    CampoDefesa(
        id="btn_central_downloads",
        tipo="button",
        descricao="Central de Downloads",
        aliases_texto=("central de downloads",),
        exigir_alias_min_len=8,
    ),
)
