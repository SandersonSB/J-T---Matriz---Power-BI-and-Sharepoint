"""Inventário legível — Monitoramento de pacote problemático."""

from __future__ import annotations

from typing import Any

from src.reports.sla_clientes.pacote_problematico.campos import CATALOGO, COLUNAS_GRADE


def montar_inventario_txt(payload: dict[str, Any]) -> str:
    resolvido = payload.get("resolvido") or {}
    matched = resolvido.get("matched") or {}
    missing = resolvido.get("missing") or []
    ambiguous = resolvido.get("ambiguous") or {}
    novos = resolvido.get("labels_nao_catalogados") or []
    dump = payload.get("dump") or {}
    resumo = resolvido.get("resumo") or {}

    linhas = [
        "INVENTARIO DEFENSIVO — SLA Clientes / monitoramento_pacote_problematico",
        f"Coletado em: {payload.get('coletado_em') or ''}",
        f"URL: {payload.get('url') or ''}",
        f"Status fluxo: {payload.get('status_fluxo') or '?'}",
        "",
        "Como usar:",
        "  1) No fluxo, cite o campo pelo ID estável (ex.: tipo_nivel_i, btn_exportar_tudo).",
        "  2) Métodos de filtro/select/data reaproveitam o padrão do AgingReport.",
        "  3) Quando passar a instrução do fluxo, atualizamos acoes.py + download().",
        "",
        "=" * 72,
        "",
        f"Matched: {resumo.get('matched')} | Ambiguous: {resumo.get('ambiguous')} | "
        f"Missing: {resumo.get('missing')} | "
        f"Obrigatorios faltando: {resumo.get('obrigatorios_faltando') or []}",
        "",
        "### Campos reconhecidos (id → tela)",
    ]
    for cid, info in matched.items():
        snap = info.get("snapshot") or {}
        linhas.append(
            f"  [{cid}] {info.get('descricao')} | tipo={info.get('tipo')} "
            f"score={info.get('score')} | label={snap.get('label')!r} "
            f"value={snap.get('value')!r}"
        )

    if ambiguous:
        linhas.append("")
        linhas.append("### Ambíguos")
        for cid, info in ambiguous.items():
            linhas.append(f"  [{cid}] {info.get('descricao')} score={info.get('score')}")

    if missing:
        linhas.append("")
        linhas.append("### Não encontrados nesta captura")
        for m in missing:
            tag = "OBRIGATORIO" if not m.get("opcional") else "opcional"
            linhas.append(f"  [{tag}] [{m.get('id')}] {m.get('descricao')}")

    if novos:
        linhas.append("")
        linhas.append("### Labels na tela fora do catálogo")
        for lab in novos:
            linhas.append(f"  - {lab}")

    linhas.extend(["", "=" * 72, "", "### Catálogo completo (IDs disponíveis)"])
    for c in CATALOGO:
        linhas.append(f"  {c.id}: {c.descricao} ({c.tipo})")

    linhas.extend(["", "### Colunas da grade (referência)"])
    for col in COLUNAS_GRADE:
        linhas.append(f"  - {col}")

    form_items = dump.get("form_items") or []
    if form_items:
        linhas.extend(["", "### Form items brutos da captura"])
        for it in form_items:
            linhas.append(
                f"  [{it.get('i')}] {it.get('label')!r} kind={it.get('kind')}"
            )

    botoes = dump.get("botoes") or []
    if botoes:
        linhas.extend(["", "### Botões (sem Visualizar da grade)"])
        for b in botoes:
            linhas.append(f"  - {b.get('text')}")

    linhas.append("")
    return "\n".join(linhas)
