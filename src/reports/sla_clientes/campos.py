"""Catálogo defensivo de campos da tela AgingReport (SLA Clientes).

Cada campo tem um ID estável nosso. Na tela, tentamos achar o controle por
várias pistas (rótulo, placeholder, value interno, class, texto parcial).
Se o JMS mudar um label, outras pistas ainda podem reconhecer o campo.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def _norm(texto: str | None) -> str:
    if not texto:
        return ""
    t = texto.casefold().strip()
    for a, b in (
        ("á", "a"),
        ("à", "a"),
        ("â", "a"),
        ("ã", "a"),
        ("é", "e"),
        ("ê", "e"),
        ("í", "i"),
        ("ó", "o"),
        ("ô", "o"),
        ("õ", "o"),
        ("ú", "u"),
        ("ç", "c"),
        ("：", ":"),
    ):
        t = t.replace(a, b)
    # tira pontuação residual de label
    t = t.replace(":", " ").replace("？", " ").replace("?", " ")
    return " ".join(t.split())


@dataclass(frozen=True)
class CampoDefesa:
    """Definição estável de um campo/controle da tela."""

    id: str
    tipo: str  # tab | radio | date | select | text | button
    descricao: str
    aliases_texto: tuple[str, ...] = ()
    aliases_value: tuple[str, ...] = ()
    aliases_class: tuple[str, ...] = ()
    aliases_placeholder: tuple[str, ...] = ()
    abas: tuple[str, ...] = ("resumo", "detalhes")
    obrigatorio_mapear: bool = False
    # Alias muito curto (ex.: "entrega") só vale com match exato no label
    exigir_alias_min_len: int = 6


# --- Abas internas do relatório ---
ABA_RESUMO = CampoDefesa(
    id="aba_resumo",
    tipo="tab",
    descricao="Aba Resumo",
    aliases_texto=("resumo", "summary", "汇总"),
    obrigatorio_mapear=True,
    exigir_alias_min_len=4,
)
ABA_DETALHES = CampoDefesa(
    id="aba_detalhes",
    tipo="tab",
    descricao="Aba Detalhes",
    aliases_texto=("detalhes", "detail", "details", "明细", "详情"),
    obrigatorio_mapear=True,
    exigir_alias_min_len=5,
)

# --- Tipo de data (radios) — preferir value interno estável ---
DATA_COLETA = CampoDefesa(
    id="radio_data_coleta",
    tipo="radio",
    descricao="Por data de coleta",
    aliases_texto=("por data de coleta", "data de coleta"),
    aliases_value=("buyoff",),
)
DATA_ENTREGA = CampoDefesa(
    id="radio_data_entrega",
    tipo="radio",
    descricao="Por data de entrega",
    aliases_texto=("por data de entrega", "data de entrega"),
    aliases_value=("signs",),
)
DATA_PREVISAO = CampoDefesa(
    id="radio_data_previsao",
    tipo="radio",
    descricao="Por data de previsão de entrega",
    aliases_texto=(
        "por data de previsao de entreg",
        "por data de previsao de entrega",
        "data de previsao de entrega",
    ),
    aliases_value=("plansigns",),
)

# --- Datas ---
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

# --- Filtros comuns / Resumo ---
TIPO_ENTREGA = CampoDefesa(
    id="tipo_entrega",
    tipo="select",
    descricao="Tipo de entrega",
    aliases_texto=("tipo de entrega", "delivery type"),
)
ORIGEM_PEDIDO = CampoDefesa(
    id="origem_pedido",
    tipo="select",
    descricao="Origem de Pedido",
    aliases_texto=("origem de pedido", "origem do pedido", "order source"),
)
DIMENSOES = CampoDefesa(
    id="dimensoes_estatisticas",
    tipo="select",
    descricao="Dimensões de estatísticas",
    aliases_texto=("dimensoes de estatisticas", "dimensoes de estatistica"),
    abas=("resumo",),
)
ESTADO_ORIGEM = CampoDefesa(
    id="estado_origem",
    tipo="select",
    descricao="Estado de Origem",
    aliases_texto=("estado de origem", "uf origem", "origin state"),
)
REGIONAL_ORIGEM = CampoDefesa(
    id="regional_origem",
    tipo="select",
    descricao="Regional de Origem",
    aliases_texto=("regional de origem", "origin region"),
)
BASE_ORIGEM = CampoDefesa(
    id="base_origem",
    tipo="select",
    descricao="Nome da base de origem",
    aliases_texto=("nome da base de origem", "base de origem"),
)
ESTADO_DESTINO = CampoDefesa(
    id="estado_destino",
    tipo="select",
    descricao="Estado de Destino",
    aliases_texto=("estado de destino", "uf destino"),
)
REGIONAL_DESTINO = CampoDefesa(
    id="regional_destino",
    tipo="select",
    descricao="Regional de Destino",
    aliases_texto=("regional de destino", "regional de destin"),
)
BASE_DESTINO = CampoDefesa(
    id="base_destino",
    tipo="select",
    descricao="Nome da base destino",
    aliases_texto=("nome da base destino", "base destino", "base de destino"),
)
CRITERIOS_PONTUALIDADE = CampoDefesa(
    id="criterios_pontualidade",
    tipo="select",
    descricao="Critérios de pontualidade",
    aliases_texto=("criterios de pontualidade", "criterio de pontualidade"),
)
PONTUALIDADE_PLATAFORMA = CampoDefesa(
    id="pontualidade_plataforma",
    tipo="select",
    descricao="Pontualidade da plataforma",
    aliases_texto=("pontualidade da plataforma",),
)
CLIENTE = CampoDefesa(
    id="cliente",
    tipo="select",
    descricao="Nome de cliente/Código",
    aliases_texto=("nome de cliente/codigo", "nome de cliente", "cliente/codigo"),
)
TIPO_PRODUTO = CampoDefesa(
    id="tipo_produto",
    tipo="select",
    descricao="Tipo de produto",
    aliases_texto=("tipo de produto", "product type"),
)
PARAMETRO_TEMPO = CampoDefesa(
    id="parametro_tempo",
    tipo="select",
    descricao="Parâmetro de tempo",
    aliases_texto=("parametro de tempo", "time parameter"),
)
TIPO_CIDADE = CampoDefesa(
    id="tipo_cidade",
    tipo="select",
    descricao="Tipo de Cidade",
    aliases_texto=("tipo de cidade", "city type"),
)

# --- Exclusivos / mais presentes em Detalhes ---
NUMERO_PEDIDO_JMS = CampoDefesa(
    id="numero_pedido_jms",
    tipo="text",
    descricao="Número de pedido JMS",
    aliases_texto=("numero de pedido jms", "pedido jms", "jms order"),
    abas=("detalhes",),
)
MUNICIPIO_ORIGEM = CampoDefesa(
    id="municipio_origem",
    tipo="select",
    descricao="Município de Origem",
    aliases_texto=("municipio de origem", "cidade de origem"),
    abas=("detalhes",),
)
MUNICIPIO_DESTINO = CampoDefesa(
    id="municipio_destino",
    tipo="select",
    descricao="Município de Destino",
    aliases_texto=("municipio de destino", "cidade de destino"),
    abas=("detalhes",),
)
ENTREGUE_NO_PRAZO = CampoDefesa(
    id="entregue_no_prazo",
    tipo="select",
    descricao="Entregue no Prazo?",
    aliases_texto=("entregue no prazo", "on time", "no prazo"),
    abas=("detalhes",),
)

# --- Ações ---
BTN_CONSULTAR = CampoDefesa(
    id="btn_consultar",
    tipo="button",
    descricao="Consultar",
    aliases_texto=("consultar", "query", "search", "查询"),
    aliases_class=("btn-query",),
    obrigatorio_mapear=True,
    exigir_alias_min_len=4,
)
BTN_EXPORTAR = CampoDefesa(
    id="btn_exportar",
    tipo="button",
    descricao="Exportar",
    aliases_texto=("exportar", "export", "导出"),
    obrigatorio_mapear=True,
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
BTN_AJUDA = CampoDefesa(
    id="btn_ajuda",
    tipo="button",
    descricao="Ajuda",
    aliases_texto=("ajuda", "help", "帮助"),
    exigir_alias_min_len=4,
)

CATALOGO: tuple[CampoDefesa, ...] = (
    ABA_RESUMO,
    ABA_DETALHES,
    DATA_COLETA,
    DATA_ENTREGA,
    DATA_PREVISAO,
    DATA_INICIO,
    DATA_TERMINO,
    TIPO_ENTREGA,
    ORIGEM_PEDIDO,
    DIMENSOES,
    ESTADO_ORIGEM,
    MUNICIPIO_ORIGEM,
    REGIONAL_ORIGEM,
    BASE_ORIGEM,
    ESTADO_DESTINO,
    MUNICIPIO_DESTINO,
    REGIONAL_DESTINO,
    BASE_DESTINO,
    CRITERIOS_PONTUALIDADE,
    PONTUALIDADE_PLATAFORMA,
    CLIENTE,
    TIPO_PRODUTO,
    PARAMETRO_TEMPO,
    TIPO_CIDADE,
    NUMERO_PEDIDO_JMS,
    ENTREGUE_NO_PRAZO,
    BTN_CONSULTAR,
    BTN_EXPORTAR,
    BTN_LIMPAR,
    BTN_CENTRAL_DOWNLOADS,
    BTN_AJUDA,
)


def _alias_encaixa(haystack: str, alias: str, min_len: int) -> str | None:
    """Retorna o alias se encaixar; exige igualdade para aliases curtos."""
    h = _norm(haystack)
    a = _norm(alias)
    if not h or not a:
        return None
    if len(a) < min_len:
        return a if h == a else None
    if h == a:
        return a
    if a in h or h in a:
        return a
    return None


def _melhor_alias(haystack: str, aliases: tuple[str, ...], min_len: int) -> tuple[str | None, int]:
    """Escolhe o alias mais longo que bate — evita 'entrega' ganhar de 'tipo de entrega'."""
    best: str | None = None
    for al in aliases:
        hit = _alias_encaixa(haystack, al, min_len)
        if hit and (best is None or len(hit) > len(best)):
            best = hit
    return best, (len(best) if best else 0)


def _score_candidato(campo: CampoDefesa, item: dict[str, Any], especie: str) -> int:
    score = 0
    label = str(item.get("label") or "")
    placeholder = str(item.get("placeholder") or "")
    value = str(item.get("value") or "")
    text = str(item.get("text") or "")
    class_name = str(item.get("className") or item.get("class_name") or "")
    tipo_item = str(item.get("type") or "").lower()
    min_len = campo.exigir_alias_min_len

    # --- value interno (radios Element UI costumam ser estáveis) ---
    if campo.aliases_value:
        vnorm = _norm(value).replace("_", "").replace("-", "")
        for av in campo.aliases_value:
            if _norm(av).replace("_", "").replace("-", "") == vnorm:
                score += 80
                break

    # --- label / texto principal ---
    lab_alias, lab_len = _melhor_alias(label, campo.aliases_texto, min_len)
    txt_alias, txt_len = _melhor_alias(text, campo.aliases_texto, min_len)
    if lab_alias:
        score += 50 + min(lab_len, 20)
        if _norm(label) == _norm(lab_alias):
            score += 25  # igualdade exata no label
    if txt_alias and not lab_alias:
        score += 40 + min(txt_len, 15)

    # --- placeholder ---
    ph_alias, _ = _melhor_alias(
        placeholder,
        campo.aliases_placeholder or campo.aliases_texto,
        min_len,
    )
    if ph_alias:
        score += 30 if campo.tipo == "date" else 15

    # --- class CSS ---
    if campo.aliases_class:
        cn = _norm(class_name).replace(" ", "")
        for ac in campo.aliases_class:
            if _norm(ac).replace(" ", "") in cn:
                score += 50

    # --- coerência de tipo (evita radio casar com select "Tipo de entrega") ---
    if campo.tipo == "radio":
        if especie != "input" or tipo_item != "radio":
            return 0
        score += 15
    if campo.tipo == "button" and especie != "botao":
        return 0
    if campo.tipo == "tab" and especie != "aba":
        return 0
    if campo.tipo in {"select", "text", "date"}:
        if especie != "input":
            return 0
        if tipo_item == "radio":
            return 0
        if campo.tipo == "date" and ph_alias:
            score += 10

    return score


def resolver_campos(
    tela: dict[str, Any],
    catalogo: tuple[CampoDefesa, ...] = CATALOGO,
    aba_atual: str | None = None,
) -> dict[str, Any]:
    """Cruza dump bruto da tela com o catálogo semântico."""
    candidatos: list[tuple[str, dict[str, Any]]] = []
    for inp in tela.get("inputs") or []:
        candidatos.append(("input", inp))
    for btn in tela.get("botoes") or []:
        candidatos.append(("botao", btn))
    catalogo_tem_abas_custom = any(
        c.tipo == "tab"
        and not any(
            a in {"resumo", "detalhes"} for a in (c.abas or ())
        )
        for c in catalogo
    )
    for aba in tela.get("abas") or []:
        # Aging: só Resumo/Detalhes (evita menu global).
        # Outros catálogos (ex.: pacote problemático): aceita as abas já filtradas no dump.
        txt = _norm(str(aba.get("text") or ""))
        if (
            txt in {"resumo", "detalhes", "summary", "details", "detail"}
            or "resumo" in txt
            or "detalh" in txt
        ):
            candidatos.append(("aba", aba))
        elif catalogo_tem_abas_custom:
            candidatos.append(("aba", aba))

    matched: dict[str, Any] = {}
    ambiguous: dict[str, Any] = {}
    missing: list[dict[str, Any]] = []
    usados: set[tuple[str, int]] = set()

    for campo in catalogo:
        if aba_atual and campo.abas and aba_atual not in campo.abas:
            continue

        ranked: list[tuple[int, str, dict[str, Any]]] = []
        for especie, item in candidatos:
            idx = int(item.get("i", -1))
            if (especie, idx) in usados:
                continue
            sc = _score_candidato(campo, item, especie)
            if sc >= 45:
                ranked.append((sc, especie, item))

        ranked.sort(key=lambda x: x[0], reverse=True)
        if not ranked:
            missing.append(
                {
                    "id": campo.id,
                    "descricao": campo.descricao,
                    "tipo": campo.tipo,
                    "opcional": not campo.obrigatorio_mapear,
                    "aliases_texto": list(campo.aliases_texto),
                }
            )
            continue

        best_score, best_esp, best_item = ranked[0]
        if len(ranked) > 1 and ranked[1][0] >= best_score - 3:
            ambiguous[campo.id] = {
                "descricao": campo.descricao,
                "score": best_score,
                "candidatos": [
                    {"score": s, "especie": e, "item": it} for s, e, it in ranked[:3]
                ],
            }
            continue

        usados.add((best_esp, int(best_item.get("i", -1))))
        matched[campo.id] = {
            "descricao": campo.descricao,
            "tipo": campo.tipo,
            "score": best_score,
            "especie": best_esp,
            "snapshot": {
                "i": best_item.get("i"),
                "label": best_item.get("label") or best_item.get("text"),
                "placeholder": best_item.get("placeholder"),
                "value": best_item.get("value"),
                "text": best_item.get("text"),
                "className": best_item.get("className"),
                "type": best_item.get("type"),
                "checked": best_item.get("checked"),
                "css_hint": best_item.get("css_hint"),
            },
        }

    # Labels da tela que não casaram com nenhum campo do catálogo (novidade no JMS)
    labels_tela = [_norm(x) for x in (tela.get("form_labels") or []) if _norm(x)]
    labels_matched = {
        _norm(str((info.get("snapshot") or {}).get("label") or ""))
        for info in matched.values()
    }
    labels_novos = [
        lab
        for lab in (tela.get("form_labels") or [])
        if _norm(lab) and _norm(lab) not in labels_matched
        and not any(_norm(lab) == _norm(m.get("descricao")) for m in matched.values())
    ]

    return {
        "aba": aba_atual,
        "matched": matched,
        "ambiguous": ambiguous,
        "missing": missing,
        "labels_nao_catalogados": labels_novos,
        "resumo": {
            "matched": len(matched),
            "ambiguous": len(ambiguous),
            "missing": len(missing),
            "obrigatorios_faltando": [
                m["id"] for m in missing if not m.get("opcional")
            ],
            "labels_nao_catalogados": len(labels_novos),
        },
    }


class CampoNaoEncontrado(RuntimeError):
    """Falhou ao usar/selecionar um campo do catálogo."""

    def __init__(
        self,
        campo_id: str,
        *,
        descricao: str = "",
        aba: str | None = None,
        motivo: str = "não encontrado na tela",
        aliases: tuple[str, ...] | list[str] | None = None,
    ) -> None:
        self.campo_id = campo_id
        self.descricao = descricao
        self.aba = aba
        self.motivo = motivo
        self.aliases = list(aliases or [])
        partes = [
            f"Campo [{campo_id}]",
            f"({descricao})" if descricao else "",
            f"na aba '{aba}'" if aba else "",
            f"— {motivo}.",
            "Arrume aliases/catálogo em src/reports/sla_clientes/campos.py.",
        ]
        if self.aliases:
            partes.append(f"Aliases atuais: {self.aliases}")
        super().__init__(" ".join(p for p in partes if p))


def catalogo_por_id(campo_id: str) -> CampoDefesa | None:
    for c in CATALOGO:
        if c.id == campo_id:
            return c
    return None


def obter_campo(campo_id: str) -> CampoDefesa | None:
    return catalogo_por_id(campo_id)


def exigir_campo(campo_id: str) -> CampoDefesa:
    c = catalogo_por_id(campo_id)
    if c is None:
        raise CampoNaoEncontrado(campo_id, motivo="id ausente no catálogo")
    return c

