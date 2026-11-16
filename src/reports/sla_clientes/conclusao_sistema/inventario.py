"""Inventário legível — Consulta sobre a conclusão do sistema."""

from __future__ import annotations

from src.reports.sla_clientes.conclusao_sistema.campos import CATALOGO, COLUNAS_GRADE


def texto_inventario() -> str:
    linhas = [
        "INVENTARIO DEFENSIVO — SLA Clientes / conclusao_sistema",
        "URL: /app/serviceQualityIndex/endQuery",
        "Filtro produção: Tipo de horário = Data de finalização | Número da Remessa marcado",
        "Auditoria xlsx: coluna Data de finalização",
        "",
        "=== CAMPOS ===",
    ]
    for c in CATALOGO:
        linhas.append(f"- {c.id}: {c.descricao} ({c.tipo})")
    linhas.append("")
    linhas.append("=== COLUNAS GRADE ===")
    for h in COLUNAS_GRADE:
        linhas.append(f"- {h}")
    return "\n".join(linhas)


if __name__ == "__main__":
    print(texto_inventario())
