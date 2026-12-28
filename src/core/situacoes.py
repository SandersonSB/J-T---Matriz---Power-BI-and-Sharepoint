"""Situação de cada relatório da faixa, lida no disco e nas pastas do SharePoint.

A fila só olha o passo que está executando. Este quadro é a visão do conjunto:
o que já está na nuvem, o que está no disco, o que a Central ainda não entregou
e o que nem foi consultado. A execução não fecha enquanto alguma linha estiver aberta.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path


@dataclass(frozen=True)
class Situacao:
    texto: str
    aberta: bool


def quadro(data_dir: Path | str, agora: datetime | None = None) -> list[Situacao]:
    """Uma linha por relatório e dia da faixa, mais o CSV de 30 dias."""
    from src.reports.sla_clientes.sharepoint.consolidar import finais_do_dia
    from src.reports.sla_clientes.sharepoint.destinos import destinos_upload
    from src.reports.sla_clientes.sharepoint.sync_local import (
        dia_local_zerado,
        dias_para_atualizar,
        dias_validacao,
        pastas_sync_padrao,
    )
    from src.reports.sla_shein.comum import dias_da_faixa
    from src.reports.sla_shein.plano import (
        PREFIXO_ENTREGAS,
        PREFIXO_HANDOVER,
        PREFIXO_REMESSAS,
        arquivo_local,
        nome_que_cobre,
        pasta_local,
        pastas_shein,
    )

    agora = agora or datetime.now()
    ate = agora.date() - timedelta(days=1)
    raiz = Path(data_dir)
    linhas: list[Situacao] = []

    pendente = _pendente(raiz)
    atalhos = pastas_shein()
    for prefixo, rotulo in (
        (PREFIXO_ENTREGAS, "bipagens"),
        (PREFIXO_REMESSAS, "gestão de remessas"),
        (PREFIXO_HANDOVER, "handover"),
    ):
        for dia in dias_da_faixa(agora):
            linhas.append(
                _shein(
                    raiz,
                    atalhos[prefixo],
                    prefixo,
                    rotulo,
                    dia,
                    pendente if prefixo == PREFIXO_ENTREGAS else None,
                    arquivo_local,
                    nome_que_cobre,
                    pasta_local,
                )
            )

    atalhos_clientes = pastas_sync_padrao()
    staging = raiz / "sla_clientes" / "Sharepoint SLA Clientes"
    for dest in destinos_upload():
        pasta = atalhos_clientes.get(dest.chave, Path())
        faltam = sorted(
            set(dias_para_atualizar(pasta, ate, dest.prefixo_arquivo))
            | {
                dia
                for dia in dias_validacao(ate)
                if not finais_do_dia(pasta, dest.prefixo_arquivo, dia)
                and not dia_local_zerado(staging, dest.chave, dest.prefixo_arquivo, dia)
            }
        )
        if not faltam:
            dias_txt = ", ".join(dia.strftime("%d/%m") for dia in dias_validacao(ate))
            linhas.append(
                Situacao(
                    f"{dest.chave}: no SharePoint {dias_txt}",
                    False,
                )
            )
            continue
        amostra = faltam[:6]
        for dia in amostra:
            local = finais_do_dia(staging / dest.pasta_local, dest.prefixo_arquivo, dia)
            if local:
                linhas.append(
                    Situacao(
                        f"{dest.chave} {dia:%d/%m}: no disco, falta depositar",
                        True,
                    )
                )
            else:
                linhas.append(
                    Situacao(f"{dest.chave} {dia:%d/%m}: falta baixar", True)
                )
        if len(faltam) > len(amostra):
            linhas.append(
                Situacao(
                    f"{dest.chave}: e mais {len(faltam) - len(amostra)} dia(s) fora do SharePoint",
                    True,
                )
            )

    abertas = [item.texto for item in linhas if item.aberta]
    if abertas:
        mostra = ", ".join(abertas[:6])
        if len(abertas) > 6:
            mostra += f" e mais {len(abertas) - 6}"
        linhas.append(
            Situacao(f"CSV do dia em Cx_Data_Hub: espera o SharePoint ({mostra})", True)
        )
    else:
        linhas.append(Situacao("CSV do dia em Cx_Data_Hub: pode gravar", False))
    return linhas


def abertas(linhas: list[Situacao]) -> list[str]:
    return [item.texto for item in linhas if item.aberta]


def _pendente(data_dir: Path) -> dict | None:
    from src.reports.sla_shein.plano import PREFIXO_ENTREGAS, pasta_local

    arquivo = pasta_local(data_dir, PREFIXO_ENTREGAS) / "pendente.json"
    if not arquivo.is_file():
        return None
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return dados if isinstance(dados, dict) else None


def _fim_das_fatias(backup: Path) -> datetime | None:
    arquivo = backup / "fatias.json"
    if not arquivo.is_file():
        return None
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    fatias = [item for item in (dados.get("fatias") or []) if isinstance(item, dict)]
    if not fatias:
        return None
    try:
        return datetime.strptime(str(fatias[-1].get("fim") or ""), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _shein(
    data_dir: Path,
    atalho: Path,
    prefixo: str,
    rotulo: str,
    dia: date,
    pendente: dict | None,
    arquivo_local,
    nome_que_cobre,
    pasta_local,
) -> Situacao:
    nome = nome_que_cobre(atalho, dia)
    if nome:
        return Situacao(f"{rotulo} {dia:%d/%m}: no SharePoint — {nome}", False)
    if arquivo_local(data_dir, prefixo, dia).is_file():
        return Situacao(f"{rotulo} {dia:%d/%m}: no disco, falta depositar", True)
    if pendente and str(pendente.get("dia") or "") == dia.isoformat():
        inicio = str(pendente.get("inicio") or "")
        fim = str(pendente.get("fim") or "")
        faixa = ""
        if len(inicio) >= 19 and len(fim) >= 19:
            faixa = f" {inicio[11:19]}–{fim[11:19]}"
        linha = pendente.get("linha") if isinstance(pendente.get("linha"), dict) else {}
        if str((linha or {}).get("resultado") or "") == "Concluído":
            return Situacao(
                f"{rotulo} {dia:%d/%m}: Central concluído, falta baixar{faixa}",
                True,
            )
        return Situacao(
            f"{rotulo} {dia:%d/%m}: Central processando{faixa}. "
            "Os outros seguem e a coleta volta nesta linha",
            True,
        )
    fim = _fim_das_fatias(pasta_local(data_dir, prefixo) / "backup" / dia.isoformat())
    if fim is not None and fim < datetime.combine(dia, time(23, 59, 59)):
        return Situacao(
            f"{rotulo} {dia:%d/%m}: fatias até {fim:%H:%M:%S}, falta consultar o resto",
            True,
        )
    return Situacao(f"{rotulo} {dia:%d/%m}: ainda não consultado", True)
