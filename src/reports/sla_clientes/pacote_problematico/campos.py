"""Catálogo defensivo — Monitoramento de pacote problemático.

IDs estáveis para montar o fluxo depois. Aliases cobrem PT + variações do JMS.
Reusa CampoDefesa / resolver_campos do módulo pai (AgingReport).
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

# ---------------------------------------------------------------------------
# Abas internas da tela (não o menu global do JMS)
# ---------------------------------------------------------------------------
ABA_REGISTRADOS = CampoDefesa(
    id="aba_registrados",
    tipo="tab",
    descricao="Monitoramento de pacotes problemáticos registrados",
    aliases_texto=(
        "monitoramento de pacotes problematicos registrados",
        "pacotes problematicos registrados",
    ),
    abas=("registrados",),
    obrigatorio_mapear=True,
    exigir_alias_min_len=10,
)
ABA_RECEBIMENTO = CampoDefesa(
    id="aba_recebimento",
    tipo="tab",
    descricao="Recebimento de Pacotes Problemáticos",
    aliases_texto=(
        "recebimento de pacotes problematicos",
        "recebimento de pacote problematico",
    ),
    abas=("recebimento",),
    exigir_alias_min_len=10,
)
ABA_NUMERO_EMBALAGEM = CampoDefesa(
    id="aba_numero_embalagem",
    tipo="tab",
    descricao="Monitoramento do número da embalagem",
    aliases_texto=(
        "monitoramento do numero da embalagem",
        "numero da embalagem",
    ),
    abas=("numero_embalagem",),
    exigir_alias_min_len=10,
)

# Sub-abas / filtros de lista (registrados)
SUBABA_TODOS = CampoDefesa(
    id="subaba_todos",
    tipo="tab",
    descricao="Todos os pacotes problemáticos",
    aliases_texto=("todos os pacotes problematicos", "todos"),
    exigir_alias_min_len=5,
)
SUBABA_PARTE_REGISTROU = CampoDefesa(
    id="subaba_parte_registrou",
    tipo="tab",
    descricao="Parte registrada registrou",
    aliases_texto=("parte registrada registrou",),
    exigir_alias_min_len=10,
)
SUBABA_PARTE_RESPONDEU = CampoDefesa(
    id="subaba_parte_respondeu",
    tipo="tab",
    descricao="Parte registrada respondeu",
    aliases_texto=("parte registrada respondeu",),
    exigir_alias_min_len=10,
)
SUBABA_DESTINATARIO_RESPONDEU = CampoDefesa(
    id="subaba_destinatario_respondeu",
    tipo="tab",
    descricao="Destinatário respondeu",
    aliases_texto=("destinatario respondeu",),
    exigir_alias_min_len=10,
)
SUBABA_ACABADO = CampoDefesa(
    id="subaba_acabado",
    tipo="tab",
    descricao="Acabado",
    aliases_texto=("acabado", "finalizado"),
    exigir_alias_min_len=5,
)

# ---------------------------------------------------------------------------
# Tipo de data (radios) + intervalo
# ---------------------------------------------------------------------------
RADIO_DATA_REGISTRO = CampoDefesa(
    id="radio_data_registro",
    tipo="radio",
    descricao="data de registro",
    aliases_texto=("data de registro",),
    aliases_value=("1",),
    exigir_alias_min_len=8,
)
RADIO_TEMPO_DIGITALIZACAO = CampoDefesa(
    id="radio_tempo_digitalizacao",
    tipo="radio",
    descricao="Tempo de digitalização",
    aliases_texto=("tempo de digitalizacao",),
    aliases_value=("2",),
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

# ---------------------------------------------------------------------------
# Filtros do formulário
# ---------------------------------------------------------------------------
NUMERO_REMESSA = CampoDefesa(
    id="numero_remessa",
    tipo="text",
    descricao="Número da Remessa",
    aliases_texto=("numero da remessa", "remessa"),
    aliases_placeholder=(
        "ate 2.000 itens",
        "separados por virgula",
        "até 2.000 itens",
    ),
    exigir_alias_min_len=6,
)
TIPO_OPERACAO = CampoDefesa(
    id="tipo_operacao",
    tipo="select",
    descricao="Tipo de operação",
    aliases_texto=("tipo de operacao",),
)
TIPO_NIVEL_I = CampoDefesa(
    id="tipo_nivel_i",
    tipo="select",
    descricao="Tipo de nível I de pacote problemático",
    aliases_texto=(
        "tipo de nivel i de pacote problematico",
        "nivel i de pacote problematico",
        "tipo de nivel i",
    ),
    exigir_alias_min_len=8,
)
TIPO_NIVEL_II = CampoDefesa(
    id="tipo_nivel_ii",
    tipo="select",
    descricao="Tipo de nível II de pacote problemático",
    aliases_texto=(
        "tipo de nivel ii de pacote problematico",
        "nivel ii de pacote problematico",
        "tipo de nivel ii",
    ),
    exigir_alias_min_len=8,
)
ESTADO_PACOTE = CampoDefesa(
    id="estado_pacote_problematico",
    tipo="select",
    descricao="Estado de pacote problemático",
    aliases_texto=(
        "estado de pacote problematico",
        "estado do pacote problematico",
    ),
    exigir_alias_min_len=8,
)
ESTACAO_REGISTRO = CampoDefesa(
    id="estacao_registro",
    tipo="text",
    descricao="Estação de registro",
    aliases_texto=("estacao de registro",),
    aliases_placeholder=("digite palavras-chave para a consulta",),
)
ESTACAO_RECEBIMENTO = CampoDefesa(
    id="estacao_recebimento",
    tipo="text",
    descricao="Estação de recebimento",
    aliases_texto=("estacao de recebimento",),
    aliases_placeholder=("digite palavras-chave para a consulta",),
)
NOME_CLIENTE = CampoDefesa(
    id="nome_cliente",
    tipo="select",
    descricao="Nome do Cliente",
    aliases_texto=("nome do cliente", "cliente"),
    exigir_alias_min_len=6,
)
N_PEDIDO_CLIENTE = CampoDefesa(
    id="n_pedido_cliente",
    tipo="text",
    descricao="N° pedido do cliente",
    aliases_texto=(
        "n pedido do cliente",
        "numero pedido do cliente",
        "n° pedido do cliente",
        "pedido do cliente",
    ),
    exigir_alias_min_len=8,
)
ORIGEM_PEDIDO = CampoDefesa(
    id="origem_pedido",
    tipo="select",
    descricao="Origem do Pedido",
    aliases_texto=("origem do pedido", "origem"),
    exigir_alias_min_len=6,
)
REGIAO_REGISTRO = CampoDefesa(
    id="regiao_registro",
    tipo="text",
    descricao="Região de registro",
    aliases_texto=("regiao de registro",),
    aliases_placeholder=("digite palavras-chave para a consulta",),
)

# ---------------------------------------------------------------------------
# Ações
# ---------------------------------------------------------------------------
BTN_CONSULTAR = CampoDefesa(
    id="btn_consultar",
    tipo="button",
    descricao="Consultar",
    aliases_texto=("consultar", "query", "search", "查询"),
    obrigatorio_mapear=True,
    exigir_alias_min_len=4,
)
BTN_EXPORTAR_TUDO = CampoDefesa(
    id="btn_exportar_tudo",
    tipo="button",
    descricao="Exportar tudo",
    aliases_texto=("exportar tudo", "export all", "exportar"),
    obrigatorio_mapear=True,
    exigir_alias_min_len=6,
)
BTN_LIMPAR = CampoDefesa(
    id="btn_limpar",
    tipo="button",
    descricao="Limpar",
    aliases_texto=("limpar", "clear", "reset", "清空"),
    exigir_alias_min_len=4,
)
BTN_CENTRAL_DOWNLOADS = CampoDefesa(
    id="btn_central_downloads",
    tipo="button",
    descricao="Central de Downloads",
    aliases_texto=("central de downloads", "download center", "下载中心"),
    obrigatorio_mapear=True,
)
BTN_COPIAR_CARTA_PORTE = CampoDefesa(
    id="btn_copiar_carta_porte",
    tipo="button",
    descricao="Copiar número de carta de porte",
    aliases_texto=(
        "copiar numero de carta de porte",
        "copiar numero da carta de porte",
    ),
    exigir_alias_min_len=10,
)
BTN_PECAS_RESIDUOS = CampoDefesa(
    id="btn_pecas_residuos_transito",
    tipo="button",
    descricao="Peças de resíduos de trânsito",
    aliases_texto=("pecas de residuos de transito", "residuos de transito"),
    exigir_alias_min_len=10,
)
BTN_CONSULTAS_IMPORTACAO = CampoDefesa(
    id="btn_consultas_por_importacao",
    tipo="button",
    descricao="Consultas por importação",
    aliases_texto=("consultas por importacao", "consulta por importacao"),
    exigir_alias_min_len=10,
)
BTN_RECOLHER = CampoDefesa(
    id="btn_recolher",
    tipo="button",
    descricao="Recolher",
    aliases_texto=("recolher", "collapse", "收起"),
    exigir_alias_min_len=5,
)

CATALOGO: tuple[CampoDefesa, ...] = (
    ABA_REGISTRADOS,
    ABA_RECEBIMENTO,
    ABA_NUMERO_EMBALAGEM,
    SUBABA_TODOS,
    SUBABA_PARTE_REGISTROU,
    SUBABA_PARTE_RESPONDEU,
    SUBABA_DESTINATARIO_RESPONDEU,
    SUBABA_ACABADO,
    RADIO_DATA_REGISTRO,
    RADIO_TEMPO_DIGITALIZACAO,
    DATA_INICIO,
    DATA_TERMINO,
    NUMERO_REMESSA,
    TIPO_OPERACAO,
    TIPO_NIVEL_I,
    TIPO_NIVEL_II,
    ESTADO_PACOTE,
    ESTACAO_REGISTRO,
    ESTACAO_RECEBIMENTO,
    NOME_CLIENTE,
    N_PEDIDO_CLIENTE,
    ORIGEM_PEDIDO,
    REGIAO_REGISTRO,
    BTN_CONSULTAR,
    BTN_EXPORTAR_TUDO,
    BTN_LIMPAR,
    BTN_CENTRAL_DOWNLOADS,
    BTN_COPIAR_CARTA_PORTE,
    BTN_PECAS_RESIDUOS,
    BTN_CONSULTAS_IMPORTACAO,
    BTN_RECOLHER,
)

# Colunas da grade (referência; não são campos de filtro)
COLUNAS_GRADE: tuple[str, ...] = (
    "Número de pedido JMS",
    "N° pedido do cliente",
    "Tipo de operação",
    "Tipo de nível I de pacote problemático",
    "Tipo de nível II de pacote problemático",
    "Estação de recebimento",
    "Área de Recebimento",
    "Centro de recebimento",
    "Motivos dos pacotes problemáticos",
    "Imagem de pacote problmeático",
    "Vídeo da pacote problemático",
    "Registrante",
    "Estação de registro",
    "Região de registro",
    "Centro de registro",
    "data de registro",
    "Duração de resposta",
    "Duração de resposta restante",
    "Tempo de digitalização",
    "Estado de pacote problemático",
    "Fonte de registro",
    "Código de cliente remetente",
    "Nome do Cliente",
    "Hora de envio",
    "Base remetente",
    "Região do remetente",
    "Base de entrega",
    "Área de Entrega",
    "Marca de assinatura",
    "Horário da entrega",
    "Origem do Pedido",
    "Data de finalização",
    "O dano ocorre no local do nome principal",
    "O dano ocorre no local do nome secundário",
    "Especificação do produto",
    "Nº",
    "Operação",
)


def dump_bruto_para_tela(dump: dict[str, Any]) -> dict[str, Any]:
    """Converte o dump do script de mapeamento → formato de resolver_campos."""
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
            # datas embutidas no mesmo form-item
            for inp in item.get("inputs") or []:
                if str(inp.get("ph") or "").strip():
                    inputs.append(
                        {
                            "i": idx,
                            "label": inp.get("ph"),
                            "placeholder": inp.get("ph"),
                            "value": inp.get("value"),
                            "type": "text",
                            "className": inp.get("cls") or "el-date-editor",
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
        # ignora Visualizar repetidos da grade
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

    # só abas da própria tela (não menu global)
    abas_interesse = (
        "monitoramento de pacotes problematicos registrados",
        "recebimento de pacotes problematicos",
        "monitoramento do numero da embalagem",
        "todos os pacotes problematicos",
        "parte registrada registrou",
        "parte registrada respondeu",
        "destinatario respondeu",
        "acabado",
    )
    abas = []
    for a in dump.get("abas") or []:
        txt = str(a.get("text") or "")
        low = txt.casefold()
        for chave in abas_interesse:
            # normalize accents lightly
            n = (
                low.replace("á", "a")
                .replace("é", "e")
                .replace("í", "i")
                .replace("ó", "o")
                .replace("ú", "u")
                .replace("ã", "a")
                .replace("õ", "o")
                .replace("ç", "c")
            )
            if chave in n or n in chave:
                abas.append({"i": int(a.get("i", 0)), "text": txt})
                break

    return {
        "inputs": inputs,
        "botoes": botoes,
        "abas": abas,
        "form_labels": list(dump.get("form_labels") or []),
        "table_headers": list(dump.get("table_headers") or []),
    }


def resolver_dump(dump: dict[str, Any]) -> dict[str, Any]:
    """Resolve o dump bruto contra o catálogo desta tela."""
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
