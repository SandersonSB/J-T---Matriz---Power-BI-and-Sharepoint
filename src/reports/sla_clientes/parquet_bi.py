"""Parquet do SLA Clientes no formato que o Power BI exporta.

O visual do BI corta em 150 mil linhas e num filtro (no arquivo de
referência, só Fora do Prazo). Aqui entram todos os dias e filtros
locais, nas mesmas 15 colunas.

No dia a dia só entra o que falta na taxa local e sai o dia que
caiu da janela. Remontagem completa: PARQUET_FULL_REBUILD=1.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from src.reports.base import BaseReport

COLUNAS: tuple[str, ...] = (
    "Número da Remessa",
    "Previsão de entrega",
    "Estado de Origem",
    "Município de Origem",
    "Nome SC Destino",
    "Nome da base destino",
    "Estado de Destino",
    "Regional de destino",
    "Município de Destino",
    "Nome do cliente",
    "SLA",
    "Data da entrega",
    "Status entrega",
    "Tipo problemático",
    "Tipo problemático II",
)

_COLUNAS_TAXA = (
    "Número da Remessa",
    "Data prevista de entrega",
    "Estado de Origem",
    "Município de Origem",
    "Nome SC Destino",
    "Nome da base destino",
    "Estado de Destino",
    "Regional de destino",
    "Município de Destino",
    "Nome do cliente",
    "Entrega no prazo?",
    "Horário da entrega",
)

_COLUNAS_PACOTE = (
    "Número de pedido JMS",
    "Tipo problemático",
    "Tipo de nível II de pacote problemático",
    "data de registro",
)

_NO_PRAZO = {"是", "sim", "s", "yes", "y", "no prazo", "dentro do prazo", "1", "true"}
_FORA_PRAZO = {"否", "nao", "não", "n", "no", "fora do prazo", "0", "false"}
_DIA_RE = re.compile(r"_(\d{4}-\d{2}-\d{2})\.xlsx$", re.IGNORECASE)

_SCHEMA = pa.schema(
    [
        ("Número da Remessa", pa.string()),
        ("Previsão de entrega", pa.timestamp("us")),
        ("Estado de Origem", pa.string()),
        ("Município de Origem", pa.string()),
        ("Nome SC Destino", pa.string()),
        ("Nome da base destino", pa.string()),
        ("Estado de Destino", pa.string()),
        ("Regional de destino", pa.string()),
        ("Município de Destino", pa.string()),
        ("Nome do cliente", pa.string()),
        ("SLA", pa.string()),
        ("Data da entrega", pa.timestamp("us")),
        ("Status entrega", pa.string()),
        ("Tipo problemático", pa.string()),
        ("Tipo problemático II", pa.string()),
    ]
)


def caminho_parquet(data_dir: Path) -> Path:
    return data_dir / "sla_clientes" / "sla_clientes.parquet"


def _log_padrao(step: str, status: str, message: str = "") -> None:
    print(f"[sla_clientes_parquet] {step}={status} {message}".strip(), flush=True)


def _texto(valor: object) -> str:
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return ""
    return " ".join(str(valor).split())


def _remessa(valor: object) -> str:
    if isinstance(valor, float) and valor.is_integer() and not pd.isna(valor):
        return str(int(valor))
    texto = _texto(valor)
    if texto.endswith(".0"):
        texto = texto[:-2]
    return texto


def _sla(valor: object) -> str | None:
    bruto = _texto(valor)
    if not bruto:
        return None
    chave = bruto.casefold()
    if chave in _NO_PRAZO or chave == "no prazo":
        return "No Prazo"
    if chave in _FORA_PRAZO:
        return "Fora do Prazo"
    return bruto


def _ler(caminho: Path, colunas: tuple[str, ...]) -> pd.DataFrame:
    quadro = pd.read_excel(caminho, engine="calamine", usecols=list(colunas))
    faltam = [nome for nome in colunas if nome not in quadro.columns]
    for nome in faltam:
        quadro[nome] = pd.NA
    return quadro.loc[:, list(colunas)]


def _indice_tipos(
    pacote_root: Path,
    log: Callable[[str, str, str], None],
    *,
    so_dias: set[str] | None = None,
) -> dict[str, tuple[str, str]]:
    """Último tipo problemático de cada remessa, pelo data de registro."""
    if not pacote_root.is_dir():
        return {}
    arquivos = [p for p in sorted(pacote_root.rglob("*.xlsx")) if not p.name.startswith("~$")]
    if so_dias is not None:
        arquivos = [
            p
            for p in arquivos
            if (achado := _DIA_RE.search(p.name)) is not None and achado.group(1) in so_dias
        ]
    log("parquet", "running", f"Pacote problemático: {len(arquivos)} arquivo(s)")
    pecas: list[pd.DataFrame] = []
    for caminho in arquivos:
        try:
            quadro = _ler(caminho, _COLUNAS_PACOTE)
        except Exception as exc:  # noqa: BLE001
            log("parquet", "running", f"Pacote ignorado {caminho.name}: {exc}")
            continue
        quadro["remessa"] = quadro["Número de pedido JMS"].map(_remessa)
        quadro["quando"] = pd.to_datetime(quadro["data de registro"], errors="coerce")
        quadro = quadro.loc[
            quadro["remessa"].ne(""),
            ["remessa", "Tipo problemático", "Tipo de nível II de pacote problemático", "quando"],
        ]
        if quadro.empty:
            continue
        pecas.append(quadro.sort_values("quando").drop_duplicates("remessa", keep="last"))
    if not pecas:
        return {}
    tudo = pd.concat(pecas, ignore_index=True).sort_values("quando").drop_duplicates(
        "remessa", keep="last"
    )
    return {
        remessa: (_texto(tipo), _texto(tipo2))
        for remessa, tipo, tipo2 in zip(
            tudo["remessa"],
            tudo["Tipo problemático"],
            tudo["Tipo de nível II de pacote problemático"],
            strict=True,
        )
    }


def _taxa_por_dia(data_dir: Path) -> dict[str, list[Path]]:
    taxa_root = data_dir / "sla_clientes" / "taxa_cumprimento_prazo" / "filtros"
    por_dia: dict[str, list[Path]] = {}
    if not taxa_root.is_dir():
        return por_dia
    for caminho in taxa_root.glob("*/*.xlsx"):
        if caminho.name.startswith("~$"):
            continue
        achado = _DIA_RE.search(caminho.name)
        if achado is None:
            continue
        por_dia.setdefault(achado.group(1), []).append(caminho)
    return por_dia


def _dias_no_parquet(caminho: Path) -> set[str]:
    tabela = pq.read_table(caminho, columns=["Previsão de entrega"])
    serie = tabela.column(0).to_pandas()
    datas = pd.to_datetime(serie, errors="coerce").dt.strftime("%Y-%m-%d")
    return {dia for dia in datas.dropna().unique().tolist() if dia}


def _full_rebuild() -> bool:
    bruto = (os.getenv("PARQUET_FULL_REBUILD") or "").strip().lower()
    return bruto in {"1", "true", "sim", "yes"}


def _quadro_dia(arquivos: list[Path], tipos: dict[str, tuple[str, str]]) -> pd.DataFrame:
    partes: list[pd.DataFrame] = []
    for caminho in arquivos:
        try:
            partes.append(_ler(caminho, _COLUNAS_TAXA))
        except Exception:  # noqa: BLE001
            continue
    if not partes:
        return pd.DataFrame(columns=list(COLUNAS))
    bruto = pd.concat(partes, ignore_index=True)
    remessa = bruto["Número da Remessa"].map(_remessa)
    mascara = remessa.ne("") & ~remessa.duplicated()
    bruto = bruto.loc[mascara]
    remessa = remessa.loc[mascara]
    previsao = pd.to_datetime(bruto["Data prevista de entrega"], errors="coerce").dt.normalize()
    entrega = pd.to_datetime(bruto["Horário da entrega"], errors="coerce")
    tipo = remessa.map(lambda item: tipos.get(item, ("", ""))[0])
    tipo2 = remessa.map(lambda item: tipos.get(item, ("", ""))[1])
    quadro = pd.DataFrame(
        {
            "Número da Remessa": remessa.to_numpy(),
            "Previsão de entrega": previsao.to_numpy(),
            "Estado de Origem": bruto["Estado de Origem"].map(_texto).to_numpy(),
            "Município de Origem": bruto["Município de Origem"].map(_texto).to_numpy(),
            "Nome SC Destino": bruto["Nome SC Destino"].map(_texto).to_numpy(),
            "Nome da base destino": bruto["Nome da base destino"].map(_texto).to_numpy(),
            "Estado de Destino": bruto["Estado de Destino"].map(_texto).to_numpy(),
            "Regional de destino": bruto["Regional de destino"].map(_texto).to_numpy(),
            "Município de Destino": bruto["Município de Destino"].map(_texto).to_numpy(),
            "Nome do cliente": bruto["Nome do cliente"].map(_texto).to_numpy(),
            "SLA": bruto["Entrega no prazo?"].map(_sla).to_numpy(),
            "Data da entrega": entrega.to_numpy(),
            "Status entrega": entrega.notna().map({True: "Entregue", False: "Não entregue"}).to_numpy(),
            "Tipo problemático": tipo.to_numpy(),
            "Tipo problemático II": tipo2.to_numpy(),
        }
    )
    for nome in COLUNAS:
        if quadro[nome].dtype == object:
            quadro[nome] = quadro[nome].replace("", pd.NA)
    return quadro


def _escrever_dias(
    destino: Path,
    por_dia: dict[str, list[Path]],
    dias: list[str],
    tipos: dict[str, tuple[str, str]],
    log: Callable[[str, str, str], None],
    *,
    base: Path | None = None,
    remover: set[str] | None = None,
) -> int:
    """Grava o parquet: opcionalmente parte da base existente (sem os dias removidos) + dias novos."""
    tmp = destino.with_suffix(".parquet.tmp")
    if tmp.exists():
        tmp.unlink()
    escritor: pq.ParquetWriter | None = None
    linhas = 0
    remover = remover or set()
    ok = False
    try:
        if base is not None and base.is_file():
            with pq.ParquetFile(base) as arquivo:
                for indice in range(arquivo.num_row_groups):
                    grupo = arquivo.read_row_group(indice)
                    if remover:
                        quadro = grupo.to_pandas()
                        marcas = pd.to_datetime(
                            quadro["Previsão de entrega"], errors="coerce"
                        ).dt.strftime("%Y-%m-%d")
                        fica = ~marcas.isin(remover)
                        if not bool(fica.any()):
                            continue
                        grupo = pa.Table.from_pandas(
                            quadro.loc[fica], schema=_SCHEMA, preserve_index=False
                        )
                    if grupo.num_rows == 0:
                        continue
                    if escritor is None:
                        escritor = pq.ParquetWriter(tmp, _SCHEMA)
                    escritor.write_table(grupo)
                    linhas += grupo.num_rows
        for dia in dias:
            log("parquet", "running", f"Montando dia {dia}")
            quadro = _quadro_dia(por_dia[dia], tipos)
            if quadro.empty:
                continue
            tabela = pa.Table.from_pandas(quadro, schema=_SCHEMA, preserve_index=False)
            if escritor is None:
                escritor = pq.ParquetWriter(tmp, _SCHEMA)
            escritor.write_table(tabela)
            linhas += tabela.num_rows
        if escritor is not None:
            escritor.close()
            escritor = None
            tmp.replace(destino)
            ok = True
    finally:
        if escritor is not None:
            escritor.close()
        if not ok and tmp.exists():
            tmp.unlink(missing_ok=True)
    return linhas


def atualizar_parquet(
    data_dir: Path,
    log: Callable[[str, str, str], None] | None = None,
) -> dict[str, Any]:
    """Atualiza o parquet: entra o dia que falta, sai o que caiu da janela local."""
    log = log or _log_padrao
    destino = caminho_parquet(data_dir)
    destino.parent.mkdir(parents=True, exist_ok=True)
    por_dia = _taxa_por_dia(data_dir)
    pacote_root = data_dir / "sla_clientes" / "pacote_problematico" / "filtros"
    log(
        "parquet",
        "running",
        f"Taxa local: {sum(len(v) for v in por_dia.values())} arquivo(s), {len(por_dia)} dia(s)",
    )
    if not por_dia:
        raise RuntimeError("Nenhum dia da taxa local para montar o parquet")

    dias_local = set(por_dia)
    incremental = (
        destino.is_file()
        and destino.stat().st_size > 1000
        and not _full_rebuild()
    )
    if incremental:
        try:
            dias_parquet = _dias_no_parquet(destino)
        except Exception as exc:  # noqa: BLE001
            log("parquet", "running", f"Parquet atual ilegível ({exc}); remontagem completa")
            incremental = False
            dias_parquet = set()
    else:
        dias_parquet = set()

    faltam = sorted(dias_local - dias_parquet)
    remover = sorted(dias_parquet - dias_local)

    if incremental and not faltam and not remover:
        linhas = int(pq.ParquetFile(destino).metadata.num_rows or 0)
        log(
            "parquet",
            "ok",
            f"Já sincronizado com a taxa local — {linhas} linhas, {len(dias_local)} dia(s)",
        )
        return {
            "arquivo": str(destino),
            "linhas": linhas,
            "dias": len(dias_local),
            "tipos": 0,
            "modo": "noop",
            "adicionados": [],
            "removidos": [],
        }

    # Buraco grande demais: mais barato remontar tudo do que filtrar quase o arquivo inteiro.
    if incremental and len(faltam) > max(5, len(dias_local) // 3):
        log(
            "parquet",
            "running",
            f"{len(faltam)} dia(s) faltando — remontagem completa",
        )
        incremental = False

    if not incremental:
        log("parquet", "running", "Remontagem completa da taxa local")
        tipos = _indice_tipos(pacote_root, log)
        log("parquet", "running", f"Tipos problemáticos distintos: {len(tipos)}")
        linhas = _escrever_dias(destino, por_dia, sorted(por_dia), tipos, log)
        modo = "full"
        adicionados = sorted(por_dia)
        removidos: list[str] = []
    else:
        if remover:
            log(
                "parquet",
                "running",
                "Saindo da janela: " + ", ".join(remover[:8])
                + (f" e mais {len(remover) - 8}" if len(remover) > 8 else ""),
            )
        if faltam:
            log("parquet", "running", "Entrando: " + ", ".join(faltam))
        tipos = _indice_tipos(pacote_root, log, so_dias=set(faltam) if faltam else set())
        log("parquet", "running", f"Tipos problemáticos (dias novos): {len(tipos)}")
        linhas = _escrever_dias(
            destino,
            por_dia,
            faltam,
            tipos,
            log,
            base=destino,
            remover=set(remover),
        )
        modo = "incremental"
        adicionados = faltam
        removidos = remover

    if linhas == 0:
        raise RuntimeError("Nenhuma linha da taxa local entrou no parquet")
    log(
        "parquet",
        "ok",
        f"{linhas} linhas em {destino.name} ({modo}; +{len(adicionados)} −{len(removidos)} dia(s))",
    )
    return {
        "arquivo": str(destino),
        "linhas": linhas,
        "dias": len(dias_local),
        "tipos": len(tipos),
        "modo": modo,
        "adicionados": adicionados,
        "removidos": removidos,
    }


class SlaClientesParquet(BaseReport):
    """Roda depois dos SharePoints, sem Chrome.

    Incremental: só o dia novo da taxa e remove o que saiu da janela.
    """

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
        return atualizar_parquet(self.data_dir, self._log)
