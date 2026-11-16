"""Catálogo defensivo — Consulta sobre a conclusão do sistema (endQuery).

Filtro de produção (confirmado no dump live):
  - Radio: Número da Remessa (marcado)
  - Tipo de horário: Data de finalização
  - Datas: início 00:00:00 / término 23:59:59 do mesmo dia
  - Auditoria xlsx: coluna ``Data de finalização``
"""

from __future__ import annotations

from typing import Any

from src.reports.sla_clientes.campos import (
    CampoDefesa,
    CampoNaoEncontrado,
    exigir_campo,
    obter_campo,
    resolver_campos,
)

RADIO_NUMERO_REMESSA = CampoDefesa(
    id="radio_numero_remessa",
    tipo="radio",
    descricao="Número da Remessa",
    aliases_texto=("numero da remessa",),
    aliases_value=("1",),
    exigir_alias_min_len=6,
)
RADIO_PEDIDO_CLIENTE = CampoDefesa(
    id="radio_pedido_cliente",
    tipo="radio",
    descricao="N° pedido do cliente",
    aliases_texto=("pedido do cliente", "n pedido do cliente"),
    aliases_value=("2",),
    exigir_alias_min_len=6,
)

TIPO_HORARIO = CampoDefesa(
    id="tipo_horario",
    tipo="select",
    descricao="Tipo de horário",
    aliases_texto=("tipo de horario",),
    exigir_alias_min_len=8,
)
DATA_INICIO = CampoDefesa(
    id="data_inicio",
    tipo="date",
    descricao="Data de início",
    aliases_texto=("data de inicio",),
    aliases_placeholder=("data de inicio", "start date"),
)
DATA_TERMINO = CampoDefesa(
    id="data_termino",
    tipo="date",
    descricao="Data de término",
    aliases_texto=("data de termino",),
    aliases_placeholder=("data de termino", "end date"),
)

TIPO_FINALIZACAO = CampoDefesa(
    id="tipo_finalizacao",
    tipo="select",
    descricao="Tipo de finalização",
    aliases_texto=("tipo de finalizacao",),
)
STATUS_ATIVACAO = CampoDefesa(
    id="status_ativacao",
    tipo="select",
    descricao="Status de ativação",
    aliases_texto=("status de ativacao",),
)
ORIGEM_DADOS = CampoDefesa(
    id="origem_dados",
    tipo="select",
    descricao="Origem de dados",
    aliases_texto=("origem de dados",),
)
MARCA_ASSINATURA = CampoDefesa(
    id="marca_assinatura",
    tipo="select",
    descricao="Marca de assinatura",
    aliases_texto=("marca de assinatura",),
)
STATUS_ARBITRAGEM = CampoDefesa(
    id="status_arbitragem",
    tipo="select",
    descricao="Status de arbitragem",
    aliases_texto=("status de arbitragem",),
)
TIPO_NIVEL_I = CampoDefesa(
    id="tipo_nivel_i",
    tipo="select",
    descricao="Tipo de nível I de pacote problemático",
    aliases_texto=("tipo de nivel i de pacote problematico", "tipo de nivel i"),
    exigir_alias_min_len=8,
)
TIPO_NIVEL_II = CampoDefesa(
    id="tipo_nivel_ii",
    tipo="select",
    descricao="Tipo de nível II de pacote problemático",
    aliases_texto=("tipo de nivel ii de pacote problematico", "tipo de nivel ii"),
    exigir_alias_min_len=8,
)
BASE_RESPONSAVEL = CampoDefesa(
    id="base_responsavel",
    tipo="text",
    descricao="Base responsável",
    aliases_texto=("base responsavel",),
)
ORIGEM_PEDIDO = CampoDefesa(
    id="origem_pedido",
    tipo="select",
    descricao="Origem do Pedido",
    aliases_texto=("origem do pedido",),
)
NOME_CLIENTE = CampoDefesa(
    id="nome_cliente",
    tipo="select",
    descricao="Nome do cliente",
    aliases_texto=("nome do cliente", "cliente"),
    exigir_alias_min_len=6,
)
PAGAMENTO_OU_NAO = CampoDefesa(
    id="pagamento_ou_nao",
    tipo="select",
    descricao="Pagamento ou não",
    aliases_texto=("pagamento ou nao",),
)

BTN_CONSULTAR = CampoDefesa(
    id="btn_consultar",
    tipo="button",
    descricao="Consultar",
    aliases_texto=("consultar", "query"),
)
BTN_EXPORTAR = CampoDefesa(
    id="btn_exportar",
    tipo="button",
    descricao="Exportar",
    aliases_texto=("exportar",),
)
BTN_LIMPAR = CampoDefesa(
    id="btn_limpar",
    tipo="button",
    descricao="Limpar",
    aliases_texto=("limpar", "clear"),
)
BTN_CENTRAL_DOWNLOADS = CampoDefesa(
    id="btn_central_downloads",
    tipo="button",
    descricao="Central de Downloads",
    aliases_texto=("central de downloads", "download center"),
    exigir_alias_min_len=8,
)

CATALOGO: tuple[CampoDefesa, ...] = (
    RADIO_NUMERO_REMESSA,
    RADIO_PEDIDO_CLIENTE,
    TIPO_HORARIO,
    DATA_INICIO,
    DATA_TERMINO,
    TIPO_FINALIZACAO,
    STATUS_ATIVACAO,
    ORIGEM_DADOS,
    MARCA_ASSINATURA,
    STATUS_ARBITRAGEM,
    TIPO_NIVEL_I,
    TIPO_NIVEL_II,
    BASE_RESPONSAVEL,
    ORIGEM_PEDIDO,
    NOME_CLIENTE,
    PAGAMENTO_OU_NAO,
    BTN_CONSULTAR,
    BTN_EXPORTAR,
    BTN_LIMPAR,
    BTN_CENTRAL_DOWNLOADS,
)

# Grade (dump live 2026-11-16) — auditoria usa Data de finalização
COLUNAS_GRADE: tuple[str, ...] = (
    "Número da Remessa",
    "Encomenda No.",
    "Excede 180 dias?",
    "Tipo de finalização",
    "Data de finalização",
    "Pagamento ou não",
    "Região de atuação",
    "Código da Regional",
    "Nome da filial",
    "Código da base",
    "Origem de dados",
    "Marca de assinatura",
    "Horário da entrega",
    "Frete total",
    "Valor Mercadoria",
    "Status de ativação",
    "Tempo de vigência",
    "Tempo de digitação",
    "Hora de envio",
    "Origem do Pedido",
    "Nome do cliente",
    "Remetente",
    "Horário da última operação",
    "Tipo da última operação",
    "Operação mais recente",
    "Tempo estimado de entrega",
    "Status de arbitragem",
    "Tipo de arbitragem de nível 1",
    "Tipo de arbitragem de nível 2",
    "Tipo de nível I de pacote problemático",
    "Tipo de nível II de pacote problemático",
    "resultado de tratamento",
    "Base responsável",
    "Estação responsável para transferir ordem",
    "Número da solicitação (OA)",
    "Número do pedido (TOTVS)",
    "Data de pagamento",
    "Nº",
    "Operação",
)


def dump_bruto_para_tela(dump: dict[str, Any]) -> dict[str, Any]:
    inputs: list[dict[str, Any]] = []
    idx = 0
    for item in dump.get("form_items") or []:
        label = str(item.get("label") or "")
        kind = str(item.get("kind") or "")
        if kind == "radio_group":
            for rad in item.get("radios") or []:
                inputs.append(
                    {
                        "i": idx,
                        "label": label or rad.get("text"),
                        "text": rad.get("text"),
                        "value": rad.get("value"),
                        "type": "radio",
                        "checked": rad.get("checked"),
                        "placeholder": "",
                        "className": "el-radio",
                    }
                )
                idx += 1
            for inp in item.get("inputs") or []:
                if str(inp.get("ph") or "").strip():
                    inputs.append(
                        {
                            "i": idx,
                            "label": inp.get("ph"),
                            "placeholder": inp.get("ph"),
                            "value": inp.get("value"),
                            "type": "text",
                            "className": inp.get("cls") or "",
                        }
                    )
                    idx += 1
            continue

        if kind == "date":
            # Tipo de horário (select) + datas no mesmo form-item
            for inp in item.get("inputs") or []:
                ph = str(inp.get("ph") or "")
                val = str(inp.get("value") or "")
                cls = str(inp.get("cls") or "")
                ph_n = (
                    ph.casefold()
                    .replace("á", "a")
                    .replace("é", "e")
                    .replace("í", "i")
                    .replace("ó", "o")
                    .replace("ú", "u")
                    .replace("ã", "a")
                    .replace("õ", "o")
                    .replace("ç", "c")
                )
                if "inicio" in ph_n or "termino" in ph_n:
                    inputs.append(
                        {
                            "i": idx,
                            "label": ph,
                            "placeholder": ph,
                            "value": val,
                            "type": "text",
                            "className": cls or "el-date-editor",
                        }
                    )
                    idx += 1
                elif val and not ph:
                    inputs.append(
                        {
                            "i": idx,
                            "label": label or "Tipo de horário",
                            "value": val,
                            "type": "text",
                            "className": cls or "el-select",
                            "kind": "select",
                        }
                    )
                    idx += 1
            continue

        ph = ""
        val = ""
        cls = ""
        itype = "text"
        for inp in item.get("inputs") or []:
            if inp.get("ph"):
                ph = str(inp.get("ph"))
            if inp.get("value"):
                val = str(inp.get("value"))
            if inp.get("cls"):
                cls = str(inp.get("cls"))
            if inp.get("type"):
                itype = str(inp.get("type"))
        inputs.append(
            {
                "i": idx,
                "label": label,
                "placeholder": ph,
                "value": val,
                "type": itype,
                "className": cls,
                "kind": kind,
            }
        )
        idx += 1

    botoes = []
    for b in dump.get("botoes") or []:
        txt = str(b.get("text") or "").strip()
        if txt.lower() == "visualizar":
            continue
        botoes.append(
            {
                "i": int(b.get("i", 0)),
                "text": txt,
                "className": b.get("cls"),
                "label": txt,
            }
        )

    return {
        "inputs": inputs,
        "botoes": botoes,
        "abas": [],
        "form_labels": list(dump.get("form_labels") or []),
        "table_headers": list(dump.get("table_headers") or []),
    }


def resolver_dump(dump: dict[str, Any]) -> dict[str, Any]:
    return resolver_campos(dump_bruto_para_tela(dump), catalogo=CATALOGO)


__all__ = [
    "CATALOGO",
    "COLUNAS_GRADE",
    "CampoDefesa",
    "CampoNaoEncontrado",
    "dump_bruto_para_tela",
    "exigir_campo",
    "obter_campo",
    "resolver_campos",
    "resolver_dump",
]
