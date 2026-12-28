"""O que os três downloads e o depósito compartilham."""

from __future__ import annotations

import json
import os
import shutil
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from src.reports.sla_shein.colunas import (
    ABA_ENTREGAS,
    ABA_HANDOVER,
    ABA_REMESSAS,
    COLUNAS_ENTREGAS,
    COLUNAS_HANDOVER,
    COLUNAS_REMESSAS,
)
from src.reports.sla_shein.plano import (
    PREFIXO_ENTREGAS,
    PREFIXO_HANDOVER,
    PREFIXO_REMESSAS,
    arquivo_local,
    dias_cobertos,
    dias_faltantes,
    janela_tres_meses,
    pasta_local,
    pastas_shein,
    periodo_do_nome,
)
from src.reports.sla_shein.transformar import esquecer_conferido, ja_conferido, validar_dia

_MODELO = {
    PREFIXO_ENTREGAS: (COLUNAS_ENTREGAS, ABA_ENTREGAS, "Tempo de digitalização"),
    PREFIXO_REMESSAS: (COLUNAS_REMESSAS, ABA_REMESSAS, "Tempo de digitação"),
    PREFIXO_HANDOVER: (COLUNAS_HANDOVER, ABA_HANDOVER, "出仓时间"),
}


def modelo(prefixo: str) -> tuple[tuple[str, ...], str, str | None]:
    """Colunas, aba e a coluna de data que o dia do arquivo tem de cumprir."""
    return _MODELO[prefixo]


def max_dias() -> int:
    """0 = buracos dos 3 meses. N = só os N dias até ontem (1 = só ontem)."""
    try:
        return int(os.getenv("SHEIN_MAX_DIAS", "1") or "1")
    except ValueError:
        return 1


def faixa_ativa(agora: datetime | None = None) -> tuple[date, date]:
    """Intervalo que esta execução olha. N>0 não sai caçando buraco antigo."""
    fim = (agora or datetime.now()).date() - timedelta(days=1)
    limite = max_dias()
    if limite <= 0:
        return janela_tres_meses(agora)
    return fim - timedelta(days=limite - 1), fim


def dias_alvo(pasta: Path, agora: datetime | None = None) -> list[date]:
    """Dias da faixa que a pasta ainda não cobre."""
    inicio, fim = faixa_ativa(agora)
    cobertos = dias_cobertos(pasta, inicio, fim)
    faltam: list[date] = []
    dia = inicio
    while dia <= fim:
        if dia not in cobertos:
            faltam.append(dia)
        dia += timedelta(days=1)
    return faltam


def dias_da_faixa(agora: datetime | None = None) -> list[date]:
    inicio, fim = faixa_ativa(agora)
    dias: list[date] = []
    dia = inicio
    while dia <= fim:
        dias.append(dia)
        dia += timedelta(days=1)
    return dias


def dias_pedidos(prefixo: str) -> list[date]:
    """N>0 = os dias da faixa. 0 = buracos dos 3 meses no atalho."""
    if max_dias() <= 0:
        return dias_faltantes(pastas_shein()[prefixo])
    return dias_da_faixa()


def fmt_eta(segundos: float) -> str:
    if segundos < 0 or segundos != segundos:
        return "?"
    s = int(segundos)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return f"{h}h{m:02d}m"
    if m:
        return f"{m}m{sec:02d}s"
    return f"{sec}s"


def salvar_checkpoint(pasta: Path, estado: dict[str, Any]) -> None:
    """Progresso do dia, gravado antes de seguir. Uma execução interrompida mostra onde parou."""
    pasta.mkdir(parents=True, exist_ok=True)
    corpo = dict(estado)
    corpo["atualizado_em"] = datetime.now().isoformat(timespec="seconds")
    (pasta / "execucao_checkpoint.json").write_text(
        json.dumps(corpo, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def backup_fora_da_janela(
    data_dir: Path,
    prefixo: str,
    log: Callable[[str, str, str], None],
) -> list[str]:
    """Move da pasta local o arquivo final que ficou antes dos 3 meses. O atalho não é mexido."""
    inicio, _fim = janela_tres_meses()
    pasta = pasta_local(data_dir, prefixo)
    destino_backup = pasta / "backup_janela"
    movidos: list[str] = []
    for arq in list(pasta.iterdir()) if pasta.is_dir() else []:
        if not arq.is_file() or arq.suffix.lower() != ".xlsx":
            continue
        if not arq.name.startswith(prefixo):
            continue
        periodo = periodo_do_nome(arq.name, inicio.year)
        if periodo is None or periodo[1] >= inicio:
            continue
        destino_backup.mkdir(parents=True, exist_ok=True)
        alvo = destino_backup / arq.name
        if alvo.exists():
            alvo = destino_backup / (
                f"{arq.stem}_{datetime.now():%Y%m%d_%H%M%S}{arq.suffix}"
            )
        shutil.move(str(arq), alvo)
        movidos.append(arq.name)
        log("backup", "ok", f"{arq.name} saiu da janela de 3 meses → backup_janela")
    return movidos


def religar_sessao(report: Any) -> bool:
    """Se o JMS caiu, reloga e manda montar o filtro de novo. O Chrome do projeto fica aberto."""
    login = getattr(report, "login", None)
    if login is None:
        return False
    try:
        ok = login.esta_logado()
    except Exception:  # noqa: BLE001
        ok = False
    if ok:
        return False
    report._log("sessao", "running", "Sessão caiu — relogando e reabrindo a tela")
    login.garantir_sessao()
    report.driver = login.obter_driver()
    tela = getattr(report, "_tela", None)
    if tela is not None:
        tela.driver = report.driver
        central = getattr(tela, "_central", None)
        if central is not None:
            central.driver = report.driver
    report._filtros_prontos = False
    report._log("sessao", "ok", "Sessão ok — filtros serão montados de novo")
    return True


def dias_para_baixar(data_dir: Path, prefixo: str) -> list[date]:
    """Dias para extrair. Com N>0, baixa a faixa mesmo que o atalho já tenha o dia."""
    return [
        dia
        for dia in dias_pedidos(prefixo)
        if not arquivo_local(data_dir, prefixo, dia).is_file()
    ]


def auditar_faixa(data_dir: Path, prefixo: str, log: Callable[[str, str, str], None]) -> list[date]:
    """Tira da faixa o arquivo cuja data ou o layout não fecham. Ele volta a ser baixado."""
    colunas, aba, coluna_data = _MODELO[prefixo]
    removidos: list[date] = []
    ja = 0
    for dia in dias_pedidos(prefixo):
        caminho = arquivo_local(data_dir, prefixo, dia)
        if not caminho.is_file():
            continue
        if ja_conferido(caminho, dia, colunas, aba):
            ja += 1
            continue
        mb = caminho.stat().st_size / (1024 * 1024)
        log(
            "validacao",
            "running",
            f"{dia:%d/%m} conferindo {caminho.name} ({mb:.1f} MB)",
        )
        erros = validar_dia(caminho, dia, colunas, aba, coluna_data)
        if not erros:
            continue
        caminho.unlink()
        esquecer_conferido(caminho)
        removidos.append(dia)
        log("validacao", "error", f"{dia:%d/%m} removido para baixar de novo: {' | '.join(erros)}")
    if ja:
        log("validacao", "ok", f"{prefixo}: {ja} arquivo(s) já conferido(s)")
    return removidos


def baixar_com_verificacao(
    data_dir: Path,
    prefixo: str,
    baixar_dia: Callable[[date], dict[str, Any]],
    log: Callable[[str, str, str], None],
    on_erro: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Baixa a faixa e volta nos dias que ficaram sem arquivo válido."""
    backup_fora_da_janela(data_dir, prefixo, log)
    pasta = pasta_local(data_dir, prefixo)
    checkpoint = pasta / "execucao_checkpoint.json"
    if checkpoint.is_file():
        log("checkpoint", "ok", f"checkpoint anterior em {checkpoint.name}")
    try:
        pausa_s = max(0.0, float(os.getenv("SLA_VERIFICACAO_PAUSA_S", "15") or "15"))
    except ValueError:
        pausa_s = 15.0
    itens: list[dict[str, Any]] = []
    erros: list[dict[str, str]] = []
    rodada = 0
    sem_progresso = 0
    while True:
        auditar_faixa(data_dir, prefixo, log)
        dias = dias_para_baixar(data_dir, prefixo)
        if not dias:
            inicio, fim = faixa_ativa()
            salvar_checkpoint(
                pasta,
                {
                    "prefixo": prefixo,
                    "status": "ok",
                    "faixa": f"{inicio.isoformat()} {fim.isoformat()}",
                },
            )
            log(
                "verificacao",
                "ok",
                f"{prefixo} — verificação OK {inicio:%d/%m} a {fim:%d/%m} ({rodada} rodada(s))",
            )
            break
        rodada += 1
        antes = len(dias)
        texto = ", ".join(dia.strftime("%d/%m") for dia in dias)
        log(
            "verificacao" if rodada > 1 else "plano",
            "running" if rodada > 1 else "ok",
            f"{prefixo}: voltando para {texto}" if rodada > 1 else f"{prefixo}: {texto}",
        )
        t0 = time.time()
        for indice, dia in enumerate(dias, start=1):
            if arquivo_local(data_dir, prefixo, dia).is_file():
                continue
            decorrido = time.time() - t0
            if indice > 1 and decorrido > 0:
                falta = (decorrido / (indice - 1)) * (antes - indice + 1)
                eta = f"falta ~{fmt_eta(falta)}"
            else:
                eta = "falta ~?"
            log("plano", "running", f"{dia:%d/%m} {indice}/{antes} {eta}")
            salvar_checkpoint(
                pasta,
                {
                    "prefixo": prefixo,
                    "status": "baixando",
                    "dia": dia.isoformat(),
                    "indice": indice,
                    "total": antes,
                },
            )
            try:
                itens.append(baixar_dia(dia))
                sem_progresso = 0
                salvar_checkpoint(
                    pasta,
                    {
                        "prefixo": prefixo,
                        "status": "dia_ok",
                        "dia": dia.isoformat(),
                        "indice": indice,
                        "total": antes,
                    },
                )
            except Exception as exc:  # noqa: BLE001
                if on_erro is not None:
                    on_erro()
                erros.append({"dia": dia.isoformat(), "erro": str(exc)})
                salvar_checkpoint(
                    pasta,
                    {
                        "prefixo": prefixo,
                        "status": "erro",
                        "dia": dia.isoformat(),
                        "indice": indice,
                        "total": antes,
                        "erro": str(exc),
                    },
                )
                log(
                    "verificacao",
                    "error",
                    f"{dia:%d/%m} {exc} — volta neste dia até o arquivo fechar",
                )
                time.sleep(1.0)
        auditar_faixa(data_dir, prefixo, log)
        depois = len(dias_para_baixar(data_dir, prefixo))
        if depois == 0:
            continue
        if depois >= antes:
            sem_progresso += 1
            espera = pausa_s * min(sem_progresso, 6)
            log(
                "verificacao",
                "running",
                f"{prefixo} — sem progresso (ainda {depois}); pausa {espera:.0f}s e volta",
            )
            time.sleep(espera)
        else:
            sem_progresso = 0
            log("verificacao", "ok", f"{prefixo} — progresso {antes} → {depois} faltando")
    return {
        "prefixo": prefixo,
        "itens": itens,
        "erros": erros,
        "resumo": {
            "baixados": sum(1 for i in itens if not i.get("sem_dados")),
            "sem_dados": sum(1 for i in itens if i.get("sem_dados")),
            "erros": len(erros),
            "rodadas": rodada,
        },
    }


def passos_fatia() -> int:
    try:
        return max(4, int(os.getenv("SHEIN_FATIA_PASSOS", "10") or "10"))
    except ValueError:
        return 10


def meio(inicio: datetime, fim: datetime) -> datetime | None:
    if fim <= inicio + timedelta(seconds=1):
        return None
    ponto = inicio + (fim - inicio) / 2
    ponto = ponto.replace(microsecond=0)
    if ponto <= inicio:
        ponto = inicio + timedelta(seconds=1)
    if ponto >= fim:
        return None
    return ponto


def salvar_execucao(output_dir: Path, payload: dict[str, Any]) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(payload, ensure_ascii=False, indent=2)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    alvo = output_dir / f"execucao_{ts}.json"
    alvo.write_text(texto, encoding="utf-8")
    (output_dir / "execucao_atual.json").write_text(texto, encoding="utf-8")
    return alvo


def copiar_para_atalho(origem: Path, destino_pasta: Path, nome: str | None = None) -> Path:
    """Copia com o nome da pasta. Não substitui arquivo que já está lá."""
    destino_pasta.mkdir(parents=True, exist_ok=True)
    alvo = destino_pasta / (nome or origem.name)
    if alvo.exists():
        return alvo
    shutil.copy2(origem, alvo)
    return alvo


def bruto_do_dia(pasta: Path, dia: date) -> Path:
    """Pasta das fatias. Se a do dia estiver travada, usa outra ao lado."""
    base = pasta / "bruto"
    base.mkdir(parents=True, exist_ok=True)
    candidatos = [base / dia.isoformat()]
    candidatos.extend(base / f"{dia.isoformat()}-{n}" for n in range(2, 12))
    candidatos.append(base / f"{dia.isoformat()}-{int(time.time())}")
    ultimo_erro: OSError | None = None
    for destino in candidatos:
        if destino.exists():
            try:
                shutil.rmtree(destino)
            except OSError as exc:
                ultimo_erro = exc
                continue
        try:
            destino.mkdir(parents=True, exist_ok=True)
            return destino
        except OSError as exc:
            ultimo_erro = exc
    raise RuntimeError(f"Não abri a pasta das fatias de {dia:%d/%m}: {ultimo_erro}")
