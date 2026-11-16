"""Inventário legível do mapa defensivo (Resumo + Detalhes).

Serve para a IA / humano montar o fluxo de extração só passando o caminho,
e para ver rápido qual campo falhou quando a seleção não achar o controle.
"""

from __future__ import annotations

from typing import Any


def _bloco_aba(nome_aba: str, resolvido: dict[str, Any]) -> list[str]:
    resumo = resolvido.get("resumo") or {}
    linhas = [
        f"### Aba: {nome_aba.upper()}",
        f"Matched: {resumo.get('matched')} | Ambiguous: {resumo.get('ambiguous')} | "
        f"Missing: {resumo.get('missing')} | "
        f"Obrigatorios faltando: {resumo.get('obrigatorios_faltando') or []}",
        "",
        "Campos reconhecidos (id estável → o que a tela mostrou):",
    ]
    for cid, info in (resolvido.get("matched") or {}).items():
        snap = info.get("snapshot") or {}
        linhas.append(
            f"  [{cid}] {info.get('descricao')} "
            f"| tipo={info.get('tipo')} score={info.get('score')} "
            f"| label={snap.get('label')!r} value={snap.get('value')!r} "
            f"| css={snap.get('css_hint')!r}"
        )

    if resolvido.get("ambiguous"):
        linhas.append("")
        linhas.append("Ambíguos (precisa reforçar aliases):")
        for cid, info in resolvido["ambiguous"].items():
            linhas.append(f"  [{cid}] {info.get('descricao')} score={info.get('score')}")

    faltando = resolvido.get("missing") or []
    if faltando:
        linhas.append("")
        linhas.append("Não encontrados nesta aba:")
        for m in faltando:
            tag = "OBRIGATORIO" if not m.get("opcional") else "opcional"
            linhas.append(f"  [{tag}] [{m.get('id')}] {m.get('descricao')}")

    novos = resolvido.get("labels_nao_catalogados") or []
    if novos:
        linhas.append("")
        linhas.append("Labels na tela ainda fora do catálogo (cadastrar se forem usados):")
        for lab in novos:
            linhas.append(f"  - {lab}")

    linhas.append("")
    return linhas


def montar_inventario_txt(payload: dict[str, Any]) -> str:
    """Texto único: tema + Resumo + Detalhes + como usar nos fluxos."""
    tema = payload.get("tema") or "SLA Clientes"
    sub = payload.get("subtema") or ""
    quando = payload.get("coletado_em") or ""

    linhas = [
        f"INVENTARIO DEFENSIVO — {tema} / {sub}",
        f"Coletado em: {quando}",
        "",
        "Como usar depois:",
        "  1) Nos fluxos, referencie o campo pelo ID estável (ex.: criterios_pontualidade).",
        "  2) Se a seleção falhar, o erro cita esse ID + descrição para arrumar o catálogo.",
        "  3) Resumo e Detalhes fazem parte do mesmo subtema taxa_cumprimento_prazo.",
        "",
        "=" * 72,
        "",
    ]
    linhas.extend(_bloco_aba("resumo", (payload.get("resumo") or {}).get("resolvido") or {}))
    linhas.append("=" * 72)
    linhas.append("")
    linhas.extend(_bloco_aba("detalhes", (payload.get("detalhes") or {}).get("resolvido") or {}))

    # Índice único de IDs disponíveis no subtema
    ids: dict[str, dict[str, Any]] = {}
    for aba_nome in ("resumo", "detalhes"):
        matched = ((payload.get(aba_nome) or {}).get("resolvido") or {}).get("matched") or {}
        for cid, info in matched.items():
            ids.setdefault(
                cid,
                {
                    "descricao": info.get("descricao"),
                    "tipo": info.get("tipo"),
                    "abas": [],
                },
            )
            ids[cid]["abas"].append(aba_nome)

    linhas.append("=" * 72)
    linhas.append("")
    linhas.append("### Índice de IDs (para montar fluxo de extração)")
    for cid in sorted(ids):
        info = ids[cid]
        linhas.append(
            f"  {cid}: {info['descricao']} ({info['tipo']}) — abas: {', '.join(info['abas'])}"
        )
    linhas.append("")
    return "\n".join(linhas)


def montar_legivel_aba(tema: str, subtema: str, nome_aba: str, resolvido: dict[str, Any]) -> str:
    cabeca = [
        f"Tema: {tema}",
        f"Subtema: {subtema}",
        f"Aba: {nome_aba}",
        "",
    ]
    return "\n".join(cabeca + _bloco_aba(nome_aba, resolvido))

