"""Reescreve o export do JMS como a Power Query que alimenta o Power BI.

O nome da aba e a ordem das colunas são os do arquivo já depositado.
Código longo sai como texto. Coluna que o export não trouxe fica vazia.
"""

from __future__ import annotations

import hashlib
import math
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from src.reports.sla_clientes.sharepoint.consolidar import classificar_colunas
from src.reports.sla_shein.colunas import ABA_ENTREGAS, ABA_HANDOVER, ABA_REMESSAS

# A query filtra o nome, não o código.
_CLIENTES = (
    "IN GLOW BRASIL INTERMEDIACAO DE NEGOCIOS LTDA",
    "IN GLOW BRASIL INTERMEDIAÇÕES LTDA",
    "FLOGISTICS BRASIL LOGISTICA E TRANSPORTE LTDA",
    "CEVA LOGISTICS LTDA",
)

# Colunas que a query marca como texto. Número longo não pode virar número.
_TEXTO = {
    "Número de pedido JMS",
    "Número do pedido JMS",
    "Tipo de bipagem",
    "Base de escaneamento",
    "Base remetente",
    "Digitalizador",
    "Correio de coleta ou entrega",
    "Signatário",
    "Origem de dados",
    "Observações",
    "Dispositivo No.",
    "Município de Destino",
    "Estado da cidade de destino",
    "Unidade de destino",
    "Nome do cliente2",
    "Nome do Cliente",
    "运单号",
    "包裹号",
    "取件地址",
    "Encomenda No.",
    "Nome do cliente",
    "Centro financeiro de remessa",
    "Estação de origem",
    "Origem",
    "Base de entrega",
    "Destino",
    "Prazo de Vencimento",
    "Número do cliente",
    "Marca de pacote problemático",
    "Cidade Destino",
    "UF Destino",
    "Motivos da anomalia",
    "Estação de coleta",
    "Marca de assinatura",
    "Operação mais recente",
    "Nome do destinatário",
    "Estação de digitação",
    "Correio de coleta",
    "Chave da Fatura (NFe/DC/DIR)",
    "Remetente",
    "Método de remessa",
}

# O BI quebra o visual quando estas colunas vão como texto.
_DATAS = {
    "Tempo de digitalização",
    "Tempo de upload",
    "Hora de envio",
    "Horário da entrega",
    "Tempo de registro de pacote problemático",
    "Tempo de digitação",
    "Tempo de entrega",
    "Horário da última atualização",
    "Tempo de coleta",
    "Horário da última operação",
    "出仓时间",
    "揽收时间",
}

# Igual ao arquivo de 30/11 nas três pastas. A hora continua no número, o formato só mostra até o minuto.
_FORMATO_DATA = "m/d/yyyy h:mm"


def _ler(caminho: Path) -> pd.DataFrame:
    """Lê todas as abas. O JMS parte o dia em 500 mil linhas por aba."""
    try:
        folhas = pd.read_excel(caminho, sheet_name=None, engine="calamine")
    except Exception:  # noqa: BLE001
        folhas = pd.read_excel(caminho, sheet_name=None, engine="openpyxl")
    frames = [folha for folha in folhas.values() if folha is not None and not folha.empty]
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def _vazio(valor: Any) -> bool:
    if valor is None:
        return True
    if isinstance(valor, float) and math.isnan(valor):
        return True
    try:
        return bool(pd.isna(valor))
    except TypeError:
        return False


def _texto(valor: Any) -> str | None:
    """Texto estável. Inteiro longo não passa por notação científica."""
    if _vazio(valor):
        return None
    if isinstance(valor, bool):
        return str(valor)
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    texto = str(valor).strip()
    if texto.endswith(".0") and texto[:-2].lstrip("-").isdigit():
        return texto[:-2]
    return texto or None


def _antes_hifen(valor: Any) -> str | None:
    texto = _texto(valor)
    if texto is None:
        return None
    return texto.split("-", 1)[0]


def _serie(df: pd.DataFrame, nome: str) -> pd.Series | None:
    """Nome exato. Não junta Nome do Cliente com Nome do cliente."""
    if nome in df.columns:
        return df[nome]
    return None


def _renomear(df: pd.DataFrame, origem: str, destino: str) -> pd.DataFrame:
    if origem in df.columns and destino not in df.columns:
        return df.rename(columns={origem: destino})
    return df


def _montar(df: pd.DataFrame, colunas: tuple[str, ...], fontes: dict[str, pd.Series]) -> pd.DataFrame:
    n = len(df)
    out: dict[str, Any] = {}
    for nome in colunas:
        serie = fontes.get(nome)
        if serie is None:
            serie = _serie(df, nome)
        if serie is None:
            out[nome] = pd.Series([None] * n)
        else:
            out[nome] = serie.reset_index(drop=True)
    return pd.DataFrame(out)


def _query_entregas(df: pd.DataFrame, colunas: tuple[str, ...]) -> pd.DataFrame:
    """Corta o pedido no hífen, tira duplicado e põe o nome em Nome do cliente2."""
    if df is None or df.empty:
        return pd.DataFrame(columns=list(colunas))
    nome = _serie(df, "Nome do cliente")
    if nome is None:
        nome = _serie(df, "Nome do cliente.1")
    pedido = _serie(df, "Número de pedido JMS")
    if pedido is None:
        pedido = pd.Series([None] * len(df))
    base = pedido.map(_antes_hifen)
    trabalho = df.copy()
    trabalho["__pedido"] = base.to_numpy()
    trabalho["__nome2"] = None if nome is None else nome.reset_index(drop=True).to_numpy()
    trabalho = trabalho[trabalho["__nome2"].isin(_CLIENTES)]
    trabalho = trabalho.drop_duplicates("__pedido", keep="first")
    fontes = {
        "Número de pedido JMS": trabalho["__pedido"],
        "Nome do cliente2": trabalho["__nome2"],
    }
    return _montar(trabalho, colunas, fontes)


def _query_remessas(df: pd.DataFrame, colunas: tuple[str, ...]) -> pd.DataFrame:
    """Os renomes da query. Encomenda No. só filtra quando o export trouxe a coluna."""
    if df is None or df.empty:
        return pd.DataFrame(columns=list(colunas))
    trabalho = df.copy()
    trabalho = _renomear(trabalho, "Número de pedido JMS", "Número do pedido JMS")
    trabalho = _renomear(trabalho, "Base remetente", "Estação de origem")
    trabalho = _renomear(trabalho, "Cidade Destino", "Destino")
    trabalho = _renomear(trabalho, "Cidade", "Cidade Destino")
    trabalho = _renomear(trabalho, "Horário atualização de tempo", "Horário da última atualização")
    pedido = _serie(trabalho, "Número do pedido JMS")
    if pedido is not None:
        texto = pedido.map(_texto)
        fica = texto.map(lambda item: item is not None and "-" not in item)
        trabalho = trabalho.loc[fica].copy()
        trabalho["Número do pedido JMS"] = texto.loc[trabalho.index]
    nome = _serie(trabalho, "Nome do cliente")
    if nome is not None:
        trabalho = trabalho.loc[nome.isin(_CLIENTES)].copy()
    encomenda = _serie(trabalho, "Encomenda No.")
    if encomenda is not None:
        texto_enc = encomenda.map(_texto)
        trabalho = trabalho.loc[texto_enc.notna() & (texto_enc != "")].copy()
        trabalho["Encomenda No."] = texto_enc.loc[trabalho.index]
    return _montar(trabalho, colunas, {})


def _query_handover(df: pd.DataFrame, colunas: tuple[str, ...]) -> pd.DataFrame:
    """As cinco colunas da query, com o pacote em texto."""
    if df is None or df.empty:
        return pd.DataFrame(columns=list(colunas))
    remessa = _serie(df, "Número da Remessa")
    if remessa is None:
        remessa = _serie(df, "Remessa")
    coleta = _serie(df, "Horário de coleta")
    if coleta is None:
        coleta = _serie(df, "Horário de Coleta")
    fontes = {
        "运单号": None if remessa is None else remessa.map(_antes_hifen),
        "出仓时间": _serie(df, "Horário do start do prazo de coleta"),
        "揽收时间": coleta,
        "包裹号": None if _serie(df, "内部订单号") is None else _serie(df, "内部订单号").map(_texto),
        "取件地址": _serie(df, "Estação de agendamento"),
    }
    return _montar(df, colunas, fontes)


def _aplicar(df: pd.DataFrame, colunas: tuple[str, ...], aba: str) -> pd.DataFrame:
    if aba == ABA_ENTREGAS:
        return _query_entregas(df, colunas)
    if aba == ABA_REMESSAS:
        return _query_remessas(df, colunas)
    if aba == ABA_HANDOVER:
        return _query_handover(df, colunas)
    return _montar(df, colunas, {})


def _data(valor: Any) -> Any:
    """Data de verdade. Texto e número de série do Excel não servem para o BI."""
    if _vazio(valor):
        return None
    if isinstance(valor, datetime):
        return valor
    if isinstance(valor, pd.Timestamp):
        return valor.to_pydatetime()
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if 20_000 <= float(valor) <= 80_000:
            return datetime(1899, 12, 30) + timedelta(days=float(valor))
        return None
    texto = str(valor).strip()
    for formato in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto, formato)
        except ValueError:
            continue
    return None


def _celula(valor: Any, coluna: str) -> Any:
    if coluna in _DATAS:
        return _data(valor)
    if coluna in _TEXTO:
        return _texto(valor)
    if _vazio(valor):
        return None
    if isinstance(valor, pd.Timestamp):
        return valor.to_pydatetime()
    return valor


def _coluna_no_arquivo(caminho: Path, aba: str, coluna: str) -> bool:
    import openpyxl

    wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    try:
        if aba not in wb.sheetnames:
            return False
        header = next(wb[aba].iter_rows(min_row=1, max_row=1, values_only=True), None)
        cols = ["" if c is None else str(c) for c in (header or ())]
        return coluna in cols
    finally:
        wb.close()


def coluna_data_preenchida(caminho: Path, aba: str, coluna: str) -> bool:
    """True quando o export trouxe valor nessa coluna, não só o cabeçalho do modelo."""
    if not caminho.is_file() or not _coluna_no_arquivo(caminho, aba, coluna):
        return False
    try:
        df = pd.read_excel(
            caminho, sheet_name=aba, usecols=[coluna], nrows=200, engine="calamine"
        )
    except Exception:  # noqa: BLE001
        df = pd.read_excel(
            caminho, sheet_name=aba, usecols=[coluna], nrows=200, engine="openpyxl"
        )
    return not pd.to_datetime(df[coluna], errors="coerce").dropna().empty


def _marcador_conferido(caminho: Path) -> Path:
    return caminho.with_name(caminho.name + ".layout_ok")


def _modelo_id(colunas: tuple[str, ...], aba: str) -> str:
    bruto = aba + "\n" + "\n".join(colunas)
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()[:12]


def ja_conferido(caminho: Path, dia: date, colunas: tuple[str, ...], aba: str) -> bool:
    """True se este mesmo arquivo já passou na conferência e não mudou depois."""
    marc = _marcador_conferido(caminho)
    if not caminho.is_file() or not marc.is_file():
        return False
    try:
        st = caminho.stat()
        campos = {
            linha.split("=", 1)[0]: linha.split("=", 1)[1]
            for linha in marc.read_text(encoding="utf-8").splitlines()
            if "=" in linha
        }
    except OSError:
        return False
    return (
        campos.get("size") == str(st.st_size)
        and campos.get("mtime_ns") == str(st.st_mtime_ns)
        and campos.get("dia") == dia.isoformat()
        and campos.get("aba") == aba
        and campos.get("modelo") == _modelo_id(colunas, aba)
    )


def _gravar_conferido(caminho: Path, dia: date, colunas: tuple[str, ...], aba: str) -> None:
    try:
        st = caminho.stat()
        _marcador_conferido(caminho).write_text(
            f"size={st.st_size}\n"
            f"mtime_ns={st.st_mtime_ns}\n"
            f"dia={dia.isoformat()}\n"
            f"aba={aba}\n"
            f"modelo={_modelo_id(colunas, aba)}\n",
            encoding="utf-8",
        )
    except OSError:
        return


def esquecer_conferido(caminho: Path) -> None:
    try:
        _marcador_conferido(caminho).unlink(missing_ok=True)
    except OSError:
        return


def validar_dia(
    caminho: Path,
    dia: date,
    colunas: tuple[str, ...],
    aba: str,
    coluna_data: str | None = None,
) -> list[str]:
    """Layout do Power BI e, quando a coluna de data veio no export, o dia do arquivo."""
    if ja_conferido(caminho, dia, colunas, aba):
        return []
    if caminho.is_file() and caminho.stat().st_size >= 1000:
        rapido = _conferir_calamine(caminho, dia, colunas, aba, coluna_data)
        if rapido is not None:
            if not rapido:
                _gravar_conferido(caminho, dia, colunas, aba)
            return rapido
    erros = validar_layout(caminho, colunas, aba)
    if erros or not coluna_data or _so_cabecalho(caminho, aba):
        if not erros:
            _gravar_conferido(caminho, dia, colunas, aba)
        return erros
    if coluna_data not in colunas and not _coluna_no_arquivo(caminho, aba, coluna_data):
        return erros
    try:
        df = pd.read_excel(
            caminho,
            sheet_name=aba,
            usecols=[coluna_data],
            nrows=200,
            engine="calamine",
        )
    except Exception:  # noqa: BLE001
        df = pd.read_excel(
            caminho,
            sheet_name=aba,
            usecols=[coluna_data],
            nrows=200,
            engine="openpyxl",
        )
    erros_data = _erros_amostra_data(df, caminho, dia, coluna_data)
    if erros_data:
        return erros_data
    _gravar_conferido(caminho, dia, colunas, aba)
    return []


def _erros_amostra_data(
    df: pd.DataFrame,
    caminho: Path,
    dia: date,
    coluna_data: str,
) -> list[str]:
    amostra = df[coluna_data].dropna().head(30)
    if amostra.empty:
        return [f"{caminho.name}: coluna {coluna_data} sem data"]
    if not any(isinstance(valor, (datetime, pd.Timestamp)) for valor in amostra):
        return [
            f"{caminho.name}: {coluna_data} está em texto. O BI precisa de data."
        ]
    datas = pd.to_datetime(df[coluna_data], errors="coerce").dt.date.dropna()
    if datas.empty:
        return [f"{caminho.name}: coluna {coluna_data} sem data"]
    outras = datas[datas != dia]
    if not outras.empty:
        fora = ", ".join(sorted({d.strftime("%d/%m") for d in outras.head(5)}))
        return [
            f"{caminho.name}: {int(len(outras))} datas fora de {dia:%d/%m} ({fora})"
        ]
    return []


def _conferir_calamine(
    caminho: Path,
    dia: date,
    colunas: tuple[str, ...],
    aba: str,
    coluna_data: str | None,
) -> list[str] | None:
    """None manda usar o caminho lento. Lista vazia é arquivo aceito."""
    try:
        livro = pd.ExcelFile(caminho, engine="calamine")
    except Exception:  # noqa: BLE001
        return None
    try:
        nomes = [str(nome) for nome in livro.sheet_names]
        if aba not in nomes or len(nomes) != 1:
            return None
        quadro = pd.read_excel(livro, sheet_name=aba, header=None, nrows=2)
        if quadro.shape[0] < 1:
            return None
        header = ["" if valor is None else str(valor) for valor in quadro.iloc[0].tolist()]
        if header != list(colunas):
            return None
        if quadro.shape[0] < 2 or not any(not _vazio(valor) for valor in quadro.iloc[1].tolist()):
            return []
        if not coluna_data:
            return []
        if coluna_data not in colunas:
            return None
        datas = pd.read_excel(
            livro, sheet_name=aba, usecols=[coluna_data], nrows=200
        )
    except Exception:  # noqa: BLE001
        return None
    finally:
        livro.close()
    return _erros_amostra_data(datas, caminho, dia, coluna_data)


def _layout_calamine(caminho: Path, colunas: tuple[str, ...], aba: str) -> list[str] | None:
    """None quando não deu para ler. Lista vazia quando o cabeçalho fecha com o modelo."""
    try:
        livro = pd.ExcelFile(caminho, engine="calamine")
    except Exception:  # noqa: BLE001
        return None
    try:
        nomes = [str(nome) for nome in livro.sheet_names]
        if aba not in nomes or len(nomes) != 1:
            return None
        quadro = pd.read_excel(livro, sheet_name=aba, header=None, nrows=2)
    except Exception:  # noqa: BLE001
        return None
    finally:
        livro.close()
    if quadro.shape[0] < 1:
        return None
    header = ["" if valor is None else str(valor) for valor in quadro.iloc[0].tolist()]
    if header != list(colunas):
        return None
    if quadro.shape[0] < 2 or not any(not _vazio(valor) for valor in quadro.iloc[1].tolist()):
        return []
    return []


def dia_zerado(caminho: Path, aba: str) -> bool:
    """Dia confirmado vazio: o arquivo local tem só o cabeçalho do modelo."""
    return caminho.is_file() and _so_cabecalho(caminho, aba)


def _so_cabecalho(caminho: Path, aba: str) -> bool:
    """Dia zerado: o arquivo tem o cabeçalho do modelo e nenhuma linha."""
    try:
        quadro = pd.read_excel(caminho, sheet_name=aba, header=None, nrows=2, engine="calamine")
    except Exception:  # noqa: BLE001
        try:
            quadro = pd.read_excel(caminho, sheet_name=aba, header=None, nrows=2, engine="openpyxl")
        except Exception:  # noqa: BLE001
            return False
    if quadro.shape[0] < 2:
        return quadro.shape[0] == 1
    return not any(not _vazio(valor) for valor in quadro.iloc[1].tolist())


def validar_layout(caminho: Path, colunas: tuple[str, ...], aba: str) -> list[str]:
    """O que faria o Power BI quebrar: aba, ordem das colunas ou arquivo vazio."""
    import openpyxl

    if not caminho.is_file():
        return [f"arquivo não existe: {caminho.name}"]
    if caminho.stat().st_size >= 1000 and _layout_calamine(caminho, colunas, aba) == []:
        return []

    erros: list[str] = []
    try:
        wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        return [f"não abriu {caminho.name}: {exc}"]
    try:
        if aba not in wb.sheetnames:
            erros.append(f"aba {aba!r} não está em {caminho.name}; veio {wb.sheetnames}")
            return erros
        if len(wb.sheetnames) != 1:
            erros.append(f"{caminho.name} tem {len(wb.sheetnames)} abas; o modelo tem uma")
        ws = wb[aba]
        header = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), None)
        cols = ["" if c is None else str(c) for c in (header or ())]
        if cols != list(colunas):
            erros.append(
                f"colunas de {caminho.name} diferem do modelo "
                f"({len(cols)} contra {len(colunas)})"
            )
    finally:
        wb.close()
    return erros


def gravar_modelo(
    arquivos: list[Path],
    destino: Path,
    colunas: tuple[str, ...],
    aba: str,
) -> dict[str, Any]:
    """Empilha as fatias e grava só as colunas do modelo."""
    frames = [_ler(p) for p in arquivos if p.is_file()]
    bruto = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    nomes = [str(c) for c in bruto.columns]
    eventos = classificar_colunas(nomes, list(colunas)) if nomes else []
    alinhado = _aplicar(bruto, colunas, aba)
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists():
        destino.unlink()
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(aba)
    ws.append(list(colunas))

    def _saida(valor: Any, nome: str) -> Any:
        convertido = _celula(valor, nome)
        if nome in _DATAS and isinstance(convertido, datetime):
            celula = WriteOnlyCell(ws, value=convertido)
            celula.number_format = _FORMATO_DATA
            return celula
        return convertido

    for linha in alinhado.itertuples(index=False, name=None):
        ws.append([_saida(v, nome) for nome, v in zip(colunas, linha, strict=True)])
    wb.save(destino)
    return {
        "arquivo": str(destino),
        "linhas": int(len(alinhado)),
        "fatias": len(frames),
        "eventos": [ev.get("curto", "") for ev in eventos],
    }
