"""CSV do SLA Clientes no layout do data.xlsx (15 colunas).

Um arquivo por dia em Cx_Data_Hub. A execução grava só o dia que
ainda não está na pasta e apaga o dia que saiu da janela.
"""

from __future__ import annotations

import csv
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from dateutil.relativedelta import relativedelta

from src.reports.base import BaseReport
from src.reports.sla_clientes.parquet_bi import (
    COLUNAS,
    _indice_tipos,
    _quadro_dia,
    _taxa_por_dia,
)

_LOG = "[sla_clientes_csv]"


def pasta_hub(data_dir: Path) -> Path:
    return data_dir / "sla_clientes" / "Cx_Data_Hub"


def nome_dia(dia: date) -> str:
    return f"data_{dia.strftime('%d-%m-%Y')}.csv"


_NOME_DIA = re.compile(r"^data_(\d{2})-(\d{2})-(\d{4})\.csv$", re.IGNORECASE)


def dia_do_arquivo(nome: str) -> date | None:
    achado = _NOME_DIA.match(nome)
    if achado is None:
        return None
    try:
        return date(int(achado.group(3)), int(achado.group(2)), int(achado.group(1)))
    except ValueError:
        return None


def _log_padrao(step: str, status: str, message: str = "") -> None:
    print(f"{_LOG} {step}={status} {message}".strip(), flush=True)


def _max_dias() -> int:
    """0 = 1 mês civil (padrão). N>0 = últimos N dias até ontem."""
    try:
        return int(os.getenv("SLA_CSV_MAX_DIAS", "0") or "0")
    except ValueError:
        return 0


def _janela(agora: datetime | None = None) -> tuple[date, date]:
    fim = (agora or datetime.now()).date() - timedelta(days=1)
    limite = _max_dias()
    if limite > 0:
        return fim - timedelta(days=limite - 1), fim
    return fim - relativedelta(months=1) + timedelta(days=1), fim


def _fmt_celula(nome: str, valor: object) -> str:
    if valor is None:
        return ""
    try:
        if valor != valor:  # NaN
            return ""
    except Exception:  # noqa: BLE001
        pass
    if hasattr(valor, "to_pydatetime"):
        valor = valor.to_pydatetime()
    if isinstance(valor, datetime):
        if nome == "Previsão de entrega" and valor.hour == 0 and valor.minute == 0 and valor.second == 0:
            return valor.strftime("%Y-%m-%d")
        return valor.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return valor.isoformat()
    texto = str(valor).strip()
    if texto.lower() in {"nan", "nat", "none"}:
        return ""
    return texto


def _pendencias_sharepoint(
    agora: datetime | None = None,
    data_dir: Path | None = None,
) -> list[str]:
    """Dias da faixa que ainda não estão na pasta do SharePoint.

    Dia zerado fica só na pasta local e não conta como falta.
    """
    from src.reports.sla_clientes.sharepoint.consolidar import finais_do_dia
    from src.reports.sla_clientes.sharepoint.sync_local import (
        classificar_sync,
        dia_local_zerado,
        dias_para_atualizar,
        dias_validacao,
        pastas_sync_padrao,
        sync_habilitado,
    )
    from src.reports.sla_shein.comum import dias_da_faixa, modelo
    from src.reports.sla_shein.plano import (
        PREFIXO_ENTREGAS,
        PREFIXO_HANDOVER,
        PREFIXO_REMESSAS,
        arquivo_local,
        nome_que_cobre,
        pastas_shein,
    )
    from src.reports.sla_shein.transformar import dia_zerado

    agora = agora or datetime.now()
    ate = agora.date() - timedelta(days=1)
    faltas: list[str] = []
    raiz_clientes = (
        None
        if data_dir is None
        else data_dir / "sla_clientes" / "Sharepoint SLA Clientes"
    )
    for chave, pasta in pastas_sync_padrao().items():
        dias = sorted(
            set(dias_para_atualizar(pasta, ate, chave)) | set(dias_validacao(ate))
        )
        for dia in dias:
            if raiz_clientes is not None and dia_local_zerado(
                raiz_clientes, chave, chave, dia
            ):
                continue
            arquivos = finais_do_dia(pasta, chave, dia)
            if arquivos:
                if sync_habilitado() and any(
                    classificar_sync(arq)[0] != "synced" for arq in arquivos
                ):
                    faltas.append(f"{chave} {dia:%d/%m} ainda na nuvem")
                continue
            faltas.append(f"{chave} {dia:%d/%m}")
    rotulos = {
        PREFIXO_ENTREGAS: "bipagens",
        PREFIXO_REMESSAS: "gestão de remessas",
        PREFIXO_HANDOVER: "handover",
    }
    shein = pastas_shein()
    for prefixo, rotulo in rotulos.items():
        pasta = shein[prefixo]
        _colunas, aba, _coluna_data = modelo(prefixo)
        for dia in dias_da_faixa(agora):
            nome = nome_que_cobre(pasta, dia)
            if nome:
                caminho = pasta / nome
                if (
                    sync_habilitado()
                    and caminho.is_file()
                    and classificar_sync(caminho)[0] != "synced"
                ):
                    faltas.append(f"{rotulo} {dia:%d/%m} ainda na nuvem")
                continue
            if data_dir is not None and dia_zerado(
                arquivo_local(data_dir, prefixo, dia), aba
            ):
                continue
            faltas.append(f"{rotulo} {dia:%d/%m}")
    return faltas


def _gravar_dia(destino: Path, quadro: Any) -> int:
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".csv.tmp")
    if tmp.exists():
        tmp.unlink()
    linhas = 0
    try:
        with tmp.open("w", encoding="utf-8-sig", newline="") as saida:
            writer = csv.DictWriter(saida, fieldnames=list(COLUNAS), extrasaction="ignore")
            writer.writeheader()
            for registro in quadro.itertuples(index=False, name=None):
                linha = {
                    nome: _fmt_celula(nome, valor)
                    for nome, valor in zip(COLUNAS, registro, strict=True)
                }
                writer.writerow(linha)
                linhas += 1
        tmp.replace(destino)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return linhas


def atualizar_csv(
    data_dir: Path,
    log: Callable[[str, str, str], None] | None = None,
) -> dict[str, Any]:
    """Grava só o dia que ainda não está em Cx_Data_Hub. Tira o dia que saiu da janela."""
    log = log or _log_padrao
    inicio, fim = _janela()
    hub = pasta_hub(data_dir)
    hub.mkdir(parents=True, exist_ok=True)
    for antigo in (
        data_dir / "sla_clientes" / "sla_clientes_1m.csv",
        data_dir / "sla_clientes" / "sla_clientes.parquet",
    ):
        if antigo.is_file():
            antigo.unlink()
            log("csv", "ok", f"Formato antigo removido: {antigo.name}")
    saidos: list[str] = []
    for arq in hub.glob("data_*.csv"):
        dia_arq = dia_do_arquivo(arq.name)
        if dia_arq is None or inicio <= dia_arq <= fim:
            continue
        arq.unlink()
        saidos.append(arq.name)
        log("csv", "ok", f"{arq.name} saiu da janela")
    por_dia = _taxa_por_dia(data_dir)
    dias = sorted(
        dia
        for dia in por_dia
        if inicio <= date.fromisoformat(dia) <= fim
    )
    faltam = [
        dia
        for dia in dias
        if not (hub / nome_dia(date.fromisoformat(dia))).is_file()
    ]
    log(
        "csv",
        "ok",
        f"janela {inicio:%d/%m/%Y} a {fim:%d/%m/%Y} — "
        f"{len(faltam)} dia(s) para gravar em {hub.name}",
    )
    if not dias:
        raise RuntimeError(
            f"Nenhum dia da taxa local entre {inicio.isoformat()} e {fim.isoformat()}"
        )
    if not faltam:
        log("csv", "ok", "Os dias já estão em Cx_Data_Hub. Nada novo para gravar.")
        return {
            "pasta": str(hub),
            "arquivos": [],
            "sairam": saidos,
            "linhas": 0,
            "dias": 0,
            "inicio": inicio.isoformat(),
            "fim": fim.isoformat(),
        }

    pacote_root = data_dir / "sla_clientes" / "pacote_problematico" / "filtros"
    tipos = _indice_tipos(pacote_root, log, so_dias=set(faltam))
    log("csv", "running", f"Tipos problemáticos distintos: {len(tipos)}")

    linhas = 0
    gravados: list[str] = []
    for dia in faltam:
        log("csv", "running", f"Montando dia {dia}")
        quadro = _quadro_dia(por_dia[dia], tipos)
        if quadro.empty:
            continue
        destino = hub / nome_dia(date.fromisoformat(dia))
        do_dia = _gravar_dia(destino, quadro)
        linhas += do_dia
        gravados.append(destino.name)
        log(
            "csv",
            "ok",
            f"{destino.name}: {do_dia} linhas "
            f"({destino.stat().st_size / (1024 * 1024):.0f} MB)",
        )

    if linhas == 0:
        raise RuntimeError("Nenhuma linha entrou no CSV do dia")
    log("csv", "ok", f"{len(gravados)} dia(s) novo(s), {linhas} linhas em {hub.name}")
    return {
        "pasta": str(hub),
        "arquivos": gravados,
        "sairam": saidos,
        "linhas": linhas,
        "dias": len(gravados),
        "inicio": inicio.isoformat(),
        "fim": fim.isoformat(),
        "tipos": len(tipos),
    }


class SlaClientesCsv(BaseReport):
    """Grava o dia que falta em Cx_Data_Hub, depois que a faixa já está no SharePoint."""

    requires_login = False

    def __init__(self, name: str, data_dir: Path | str) -> None:
        super().__init__(name=name, data_dir=data_dir)
        self.output_dir = self.data_dir / "sla_clientes"
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _log(self, step: str, status: str, message: str = "") -> None:
        logger = getattr(self, "_run_logger", None)
        if logger is not None:
            try:
                logger.log(report=self.name, step=step, status=status, message=message)
                return
            except Exception:  # noqa: BLE001
                pass
        _log_padrao(step, status, message)

    def prepare(self) -> None:
        return None

    def download(self) -> dict[str, Any]:
        faltas = _pendencias_sharepoint(data_dir=self.data_dir)
        if faltas:
            amostra = ", ".join(faltas[:8])
            if len(faltas) > 8:
                amostra += f" e mais {len(faltas) - 8}"
            self._log(
                "csv",
                "running",
                "O CSV do dia fica para depois do SharePoint. Ainda falta: " + amostra,
            )
            return {"status": "adiado", "faltas": faltas}
        return atualizar_csv(self.data_dir, self._log)
