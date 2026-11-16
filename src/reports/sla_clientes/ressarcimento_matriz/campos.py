"""Catálogo — Gestão de ressarcimento da matriz (claimManagement).

Produção:
  - Hora da consulta = data de registro
  - datas LocalDateTime (yyyy-MM-dd 00:00:00 / 23:59:59) — UI pode
    parecer só dia, mas export quebra com date-only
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
    "Tipo de item problemático nível 1",
    "Tipo de item problemático nível 2",
    "Status de Chamado",
    "Estado de atualização",
    "Estação de aceitação",
    "Estação de registro",
    "data de registro",
    "Data de processamento de retorno",
    "Hora de envio",
    "Operação",
)

CATALOGO: tuple[CampoDefesa, ...] = (
    CampoDefesa(
        id="hora_consulta",
        tipo="select",
        descricao="Hora da consulta",
        aliases_texto=("hora da consulta",),
    ),
    CampoDefesa(
        id="data_inicio",
        tipo="date",
        descricao="Horário de início",
        aliases_texto=("horario de inicio",),
        aliases_placeholder=("horario de inicio",),
    ),
    CampoDefesa(
        id="data_termino",
        tipo="date",
        descricao="Horário de término",
        aliases_texto=("horario de termino",),
        aliases_placeholder=("horario de termino",),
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
