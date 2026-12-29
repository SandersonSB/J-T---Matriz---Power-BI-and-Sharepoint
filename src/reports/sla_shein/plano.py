"""Quais dias ainda faltam nas três pastas do SLA SHEIN.

A janela é de 3 meses até d-1. Dia que já tem arquivo fica no lugar.
O nome novo é o nosso: prefixo - DD-MM-YYYY_DD-MM-YYYY.xlsx.
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from dateutil.relativedelta import relativedelta

# Igual ao título da aba no JMS. O arquivo local usa este nome.
PREFIXO_ENTREGAS = "Consulta das bipagens (tempo real)"
PREFIXO_REMESSAS = "Gestão de pedido JMS de remessa"
PREFIXO_HANDOVER = "Taxa de coleta no prazo"

# Igual ao arquivo que já está na pasta e que o Power BI lê.
PREFIXO_ATALHO = {
    PREFIXO_ENTREGAS: "Query shein entregas",
    PREFIXO_REMESSAS: "Query Gestão de Remessas",
    PREFIXO_HANDOVER: "Query Handover",
}

# O arquivo foi gravado com o fim 22-19. O intervalo vizinho é 19/11 a 22/11.
_NOME_HANDOVER_22_19 = "query handover - 19-11_22-19"

_DATA_RE = re.compile(
    r"(?P<a>\d{2}-\d{2}(?:-\d{4,5})?)"
    r"(?:\s*(?:_|a)\s*(?P<b>\d{2}-\d{2}(?:-\d{4,5})?))?",
    re.IGNORECASE,
)


def _token(token: str, ano: int) -> date | None:
    partes = token.split("-")
    try:
        if len(partes) == 2:
            return date(ano, int(partes[1]), int(partes[0]))
        if len(partes) == 3:
            ano_arq = int(partes[2])
            if ano_arq > 2100 and str(ano_arq).startswith("2026"):
                ano_arq = 2026
            return date(ano_arq, int(partes[1]), int(partes[0]))
    except ValueError:
        return None
    return None


def periodo_do_nome(nome: str, ano: int) -> tuple[date, date] | None:
    """Intervalo citado no nome, inclusive nos arquivos Query já depositados."""
    stem = Path(nome).stem.strip().casefold()
    if stem == _NOME_HANDOVER_22_19:
        return date(2026, 11, 19), date(2026, 11, 22)
    achado: tuple[date, date] | None = None
    for match in _DATA_RE.finditer(stem):
        inicio = _token(match.group("a"), ano)
        if inicio is None:
            continue
        fim = _token(match.group("b"), ano) if match.group("b") else inicio
        if fim is None:
            continue
        if fim < inicio:
            inicio, fim = fim, inicio
        achado = (inicio, fim)
    return achado


def nome_arquivo_dia(prefixo: str, dia: date) -> str:
    texto = dia.strftime("%d-%m-%Y")
    return f"{prefixo} - {texto}_{texto}.xlsx"


def nome_arquivo_atalho(prefixo: str, dia: date) -> str:
    """Nome da pasta do atalho: Query ... - DD-MM.xlsx, sem o ano."""
    base = PREFIXO_ATALHO.get(prefixo)
    if not base:
        raise KeyError(f"Prefixo SHEIN desconhecido: {prefixo}")
    return f"{base} - {dia.strftime('%d-%m')}.xlsx"


def eh_padrao_atalho(nome: str, prefixo: str) -> bool:
    """O Power BI lê o Query. Outro título na pasta não cobre o dia."""
    base = PREFIXO_ATALHO[prefixo].casefold()
    stem = Path(nome).stem.strip().casefold()
    return stem == base or stem.startswith(base + " - ")


def prefixo_da_pasta(pasta: Path) -> str | None:
    alvo = os.path.normcase(str(pasta)).rstrip("\\/")
    for prefixo, caminho in pastas_shein().items():
        if os.path.normcase(str(caminho)).rstrip("\\/") == alvo:
            return prefixo
    return None


def _planilhas(pasta: Path) -> list[Path]:
    if not pasta.is_dir():
        return []
    try:
        return [
            p
            for p in pasta.iterdir()
            if p.is_file()
            and p.suffix.lower() in {".xlsx", ".xls", ".csv"}
            and not p.name.startswith("~$")
            and p.name.lower() != "desktop.ini"
        ]
    except OSError:
        return []


def nomes_fora_do_padrao(pasta: Path, prefixo: str) -> list[str]:
    """Arquivos da pasta que a leitura ignora."""
    return [p.name for p in _planilhas(pasta) if not eh_padrao_atalho(p.name, prefixo)]


def nome_que_cobre(pasta: Path, dia: date) -> str | None:
    """Arquivo no padrão Query cujo intervalo inclui o dia."""
    prefixo = prefixo_da_pasta(pasta)
    for caminho in _planilhas(pasta):
        if prefixo is None:
            if not any(eh_padrao_atalho(caminho.name, item) for item in PREFIXO_ATALHO):
                continue
        elif not eh_padrao_atalho(caminho.name, prefixo):
            continue
        periodo = periodo_do_nome(caminho.name, dia.year)
        if periodo is None:
            continue
        if periodo[0] <= dia <= periodo[1]:
            return caminho.name
    return None


def pasta_local(data_dir: Path | str, prefixo: str) -> Path:
    """Onde o download deixa o arquivo final, antes de copiar o atalho."""
    temas = {
        PREFIXO_ENTREGAS: "entregas",
        PREFIXO_REMESSAS: "remessas",
        PREFIXO_HANDOVER: "handover",
    }
    if prefixo not in temas:
        raise KeyError(f"Prefixo SHEIN desconhecido: {prefixo}")
    pasta = Path(data_dir) / "sla_shein" / temas[prefixo]
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def arquivo_local(data_dir: Path | str, prefixo: str, dia: date) -> Path:
    return pasta_local(data_dir, prefixo) / nome_arquivo_dia(prefixo, dia)


def janela_tres_meses(agora: datetime | None = None) -> tuple[date, date]:
    """Fim = ontem. Início = o mesmo dia, três meses antes."""
    fim = (agora or datetime.now()).date() - timedelta(days=1)
    return fim - relativedelta(months=3), fim


def dias_cobertos(pasta: Path, inicio: date, fim: date) -> set[date]:
    cobertos: set[date] = set()
    prefixo = prefixo_da_pasta(pasta)
    nomes = []
    for caminho in _planilhas(pasta):
        if prefixo is None:
            if not any(eh_padrao_atalho(caminho.name, item) for item in PREFIXO_ATALHO):
                continue
        elif not eh_padrao_atalho(caminho.name, prefixo):
            continue
        nomes.append(caminho.name)
    for nome in nomes:
        periodo = None
        for ano in (fim.year, fim.year - 1):
            candidato = periodo_do_nome(nome, ano)
            if candidato is None:
                continue
            if periodo is None or candidato[1] > periodo[1]:
                periodo = candidato
        if periodo is None:
            continue
        dia = max(periodo[0], inicio)
        limite = min(periodo[1], fim)
        while dia <= limite:
            cobertos.add(dia)
            dia += timedelta(days=1)
    return cobertos


def dias_faltantes(pasta: Path, agora: datetime | None = None) -> list[date]:
    """Dias da janela de 3 meses que a pasta ainda não cobre."""
    inicio, fim = janela_tres_meses(agora)
    cobertos = dias_cobertos(pasta, inicio, fim)
    faltam: list[date] = []
    dia = inicio
    while dia <= fim:
        if dia not in cobertos:
            faltam.append(dia)
        dia += timedelta(days=1)
    return faltam


def _atalho_shein(nome_biblioteca: str, nome_antigo: str, env_key: str) -> Path:
    """Pasta do SLA Shein. .env se existir; senão a biblioteca nova; senão o atalho antigo."""
    env = (os.getenv(env_key) or "").strip()
    if env and Path(env).is_dir():
        return Path(env)
    from src.reports.sla_clientes.sharepoint.sync_local import _onedrives_jt

    candidatos: list[Path] = []
    for raiz in _onedrives_jt():
        atalhos = raiz / "Shortcuts"
        candidatos.append(atalhos / "SLA Shein - Documentos" / nome_biblioteca)
        candidatos.append(atalhos / nome_antigo)
    for candidato in candidatos:
        if candidato.is_dir():
            return candidato
    if env:
        return Path(env)
    return candidatos[0] if candidatos else Path()


def pasta_backup_shein() -> Path:
    """Backup do SLA Shein. Os dias mais antigos das três pastas vão para cá."""
    return _atalho_shein(
        "Backup",
        "SLA Shein - Backup",
        "SHAREPOINT_SYNC_FOLDER_SHEIN_BACKUP",
    )


def pastas_shein() -> dict[str, Path]:
    """Atalhos reais. O .env pode apontar outro caminho."""
    return {
        PREFIXO_ENTREGAS: _atalho_shein(
            "Entregas",
            "SLA Shein - Entregas",
            "SHAREPOINT_SYNC_FOLDER_SHEIN_ENTREGAS",
        ),
        PREFIXO_REMESSAS: _atalho_shein(
            "Gestão Remessas",
            "SLA Shein - Gestão Remessas",
            "SHAREPOINT_SYNC_FOLDER_SHEIN_REMESSAS",
        ),
        PREFIXO_HANDOVER: _atalho_shein(
            "Handover",
            "SLA Shein - Handover",
            "SHAREPOINT_SYNC_FOLDER_SHEIN_HANDOVER",
        ),
    }
