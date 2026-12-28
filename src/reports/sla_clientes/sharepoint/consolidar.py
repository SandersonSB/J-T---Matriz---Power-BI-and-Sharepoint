"""Consolida 1 mês (d-1) dos exports SLA → pasta Sharepoint SLA Clientes."""

from __future__ import annotations

import re
import shutil
import time
import warnings
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from dateutil.relativedelta import relativedelta
from openpyxl import Workbook, load_workbook

from src.reports.sla_clientes.armazenamento import calcular_janela
from src.reports.sla_clientes.sharepoint.colunas import (
    CHAVE_CRUZAMENTO,
    COLUNAS_CONCLUSAO_DESTINO,
    COLUNAS_PACOTE_DESTINO,
    COLUNAS_TAXA_DESTINO,
    COLUNAS_TICKETS_DESTINO,
    FILTROS_TAXA,
)

# prefixo → (colunas fixas do dia 17, nome da aba)
_MODELO_COPIA: dict[str, tuple[tuple[str, ...], str]] = {
    "pacote_problematico": (COLUNAS_PACOTE_DESTINO, "模板"),
    "conclusao_sistema": (COLUNAS_CONCLUSAO_DESTINO, "Sheet1"),
}

warnings.filterwarnings("ignore", message="Workbook contains no default style")

LogFn = Callable[[str, str, str], None]
# Acima disto o dia vira dois xlsx: "... - 1 arquivo" e "... - 2 arquivo".
LIMITE_LINHAS_ARQUIVO = 800_000

_NOME_DIA_RE = re.compile(
    r"^(?P<pre>.+?) - (?P<d1>\d{2}-\d{2}-\d{4})_(?P<d2>\d{2}-\d{2}-\d{4})"
    r"(?: - (?P<parte>[12]) arquivo)?\.(?P<ext>xlsx|csv)$",
    re.IGNORECASE,
)


def _acesso_negado(exc: BaseException) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if getattr(exc, "winerror", None) == 5:
        return True
    texto = str(exc).casefold()
    return "acesso negado" in texto or "access is denied" in texto or "winerror 5" in texto


def _colocar_no_lugar(
    origem: Path,
    destino: Path,
    log: LogFn | None = None,
) -> None:
    """Troca o arquivo final. O OneDrive trava o xlsx e o replace simples falha."""
    log = log or _noop
    ultimo: OSError | None = None
    avisou = False
    for i in range(12):
        try:
            if destino.exists():
                try:
                    destino.unlink()
                except OSError:
                    pass
            try:
                origem.replace(destino)
            except OSError:
                shutil.copy2(origem, destino)
                origem.unlink(missing_ok=True)
            if avisou:
                log(
                    "gravacao",
                    "ok",
                    f"Arquivo liberado depois de {i + 1} tentativa(s): {destino.name}. "
                    "O OneDrive tinha travado a gravação local. A cópia para o SharePoint segue.",
                )
            return
        except OSError as exc:
            ultimo = exc
            espera = min(1.5 * (i + 1), 8)
            if _acesso_negado(exc):
                if not avisou:
                    avisou = True
                    log(
                        "gravacao",
                        "erro",
                        "ACESSO NEGADO ao gravar "
                        f"{destino.name} em {destino.parent}. "
                        "O OneDrive travou este Excel local assim que ele foi criado, "
                        "porque a pasta do projeto está dentro do OneDrive. "
                        "Isso não é falha da pasta de homologação nem de produção: "
                        "a cópia para o SharePoint ainda não começou. "
                        "Feche este arquivo no Excel, se estiver aberto. "
                        "Se o ícone do OneDrive estiver sincronizando, pause a sincronização "
                        "por 2 horas e deixe o programa tentar de novo.",
                    )
                log(
                    "gravacao",
                    "running",
                    f"Acesso negado, tentativa {i + 1}/12 em {destino.name}. "
                    f"Nova tentativa em {espera:.0f}s. Não apague nem renomeie o arquivo.",
                )
            else:
                log(
                    "gravacao",
                    "erro",
                    f"Falha ao gravar {destino.name}: {exc}. Tentativa {i + 1}/12.",
                )
            time.sleep(espera)
    log(
        "gravacao",
        "erro",
        "ACESSO NEGADO definitivo. Não consegui substituir "
        f"{destino}. Feche o Excel e pause o OneDrive nesta pasta: {destino.parent}. "
        "A sincronização com o SharePoint foi interrompida antes da cópia. "
        f"Erro do Windows: {ultimo}",
    )
    raise OSError(
        f"Não consegui gravar {destino.name}. Feche o Excel e pause o OneDrive: {ultimo}"
    ) from ultimo


def _noop(step: str, status: str, message: str = "") -> None:
    print(f"[sharepoint] {step}={status} {message}".strip(), flush=True)


def fmt_br(dia: date) -> str:
    return dia.strftime("%d-%m-%Y")


def nome_arquivo_dia(
    prefixo: str, dia: date, *, ext: str = "xlsx", parte: int | None = None
) -> str:
    s = fmt_br(dia)
    base = f"{prefixo} - {s}_{s}"
    if parte in (1, 2):
        base = f"{base} - {parte} arquivo"
    return f"{base}.{ext.lstrip('.')}"


class TaxaIncompleta(RuntimeError):
    """O dia da taxa não tem os 8 filtros. Não pode ser unido nem enviado."""

    def __init__(self, dia: date, faltando: list[str]) -> None:
        self.dia = dia
        self.faltando = list(faltando)
        super().__init__(
            f"taxa {dia.isoformat()} incompleta: faltam {', '.join(faltando)}"
        )


def filtros_taxa_ausentes(taxa_root: Path, dia: date) -> list[str]:
    return [
        fid
        for fid in FILTROS_TAXA
        if not (
            taxa_root / "filtros" / fid / f"{fid}_{dia.isoformat()}.xlsx"
        ).is_file()
    ]


def planilha_zerada(caminho: Path) -> bool:
    """True quando o xlsx tem cabeçalho e nenhuma linha de dado."""
    if not caminho.is_file():
        return False
    try:
        wb = load_workbook(caminho, read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        return False
    try:
        if not wb.sheetnames:
            return False
        ws = wb[wb.sheetnames[0]]
        linha = next(ws.iter_rows(min_row=2, max_row=2, values_only=True), None)
        if linha is None:
            return True
        return not any(valor is not None and str(valor).strip() != "" for valor in linha)
    finally:
        wb.close()


def finais_do_dia(pasta: Path, prefixo: str, dia: date) -> list[Path]:
    """Arquivo único do dia, ou o par 1 arquivo + 2 arquivo.

    Um par incompleto (só o 1, ou só o 2) não conta: o dia é regravado.
    """
    plain = pasta / nome_arquivo_dia(prefixo, dia)
    p1 = pasta / nome_arquivo_dia(prefixo, dia, parte=1)
    p2 = pasta / nome_arquivo_dia(prefixo, dia, parte=2)
    if p1.exists() and p1.stat().st_size > 50 and p2.exists() and p2.stat().st_size > 50:
        return [p1, p2]
    if plain.exists() and plain.stat().st_size > 50 and not p1.exists() and not p2.exists():
        return [plain]
    return []


def _limpar_formato_oposto(
    pasta: Path, prefixo: str, dia: date, *, partido: bool
) -> None:
    plain = pasta / nome_arquivo_dia(prefixo, dia)
    partes = [
        pasta / nome_arquivo_dia(prefixo, dia, parte=1),
        pasta / nome_arquivo_dia(prefixo, dia, parte=2),
    ]
    alvos = [plain] if partido else partes
    for arq in alvos:
        if not arq.exists():
            continue
        try:
            arq.unlink()
        except OSError:
            pass


def janela_um_mes(agora: datetime | None = None) -> tuple[date, date, list[date]]:
    """Mesmo critério do SLA: fim=d-1; início = fim - 1 mês."""
    j = calcular_janela(agora=agora, meses=1)
    return j.inicio, j.fim, list(j.dias())


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().casefold())


def _abrir_ws(path: Path):
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    if hasattr(ws, "reset_dimensions"):
        ws.reset_dimensions()
    return wb, ws


def _header_map(header_row) -> dict[str, int]:
    out: dict[str, int] = {}
    for i, c in enumerate(header_row or []):
        if c is None:
            continue
        nome = str(c).strip()
        if not nome:
            continue
        out[_norm(nome)] = i
        out[nome] = i  # também chave original
    return out


def _cell(v):
    if v is None:
        return None
    if hasattr(v, "isoformat"):
        try:
            return v.isoformat(sep=" ", timespec="seconds")
        except TypeError:
            return v.isoformat()
    return v


def _indice(hmap: dict[str, int], nome: str) -> int | None:
    if nome in hmap:
        return hmap[nome]
    return hmap.get(_norm(nome))


def _ler_linhas_mapeadas(
    path: Path, colunas_destino: tuple[str, ...]
) -> tuple[list[str], list[list]]:
    """Lê xlsx e devolve só as colunas destino (por nome)."""
    if not path.exists():
        return list(colunas_destino), []
    wb, ws = _abrir_ws(path)
    try:
        it = ws.iter_rows(values_only=True)
        try:
            header = next(it)
        except StopIteration:
            return list(colunas_destino), []
        hmap = _header_map(header)
        idxs = [_indice(hmap, c) for c in colunas_destino]
        rows: list[list] = []
        for row in it:
            if row is None or all(c is None or str(c).strip() == "" for c in row):
                continue
            vals = []
            for ix in idxs:
                if ix is None or ix >= len(row):
                    vals.append(None)
                else:
                    vals.append(_cell(row[ix]))
            rows.append(vals)
        return list(colunas_destino), rows
    finally:
        wb.close()


def _gravar_xlsx(
    destino: Path,
    headers: list[str],
    rows: list[list],
    log: LogFn | None = None,
) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title="dados")
    ws.append(headers)
    for r in rows:
        ws.append(list(r))
    tmp = destino.with_suffix(".tmp.xlsx")
    wb.save(tmp)
    _colocar_no_lugar(tmp, destino, log)


def _copiar_renomeado(origem: Path, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(origem, destino)


def _arquivo_no_modelo(path: Path, headers: list[str], aba: str) -> bool:
    have = [_norm(h) for h in _ler_cabecalhos_xlsx(path)]
    if have != [_norm(c) for c in headers]:
        return False
    wb = load_workbook(path, read_only=True)
    try:
        return bool(wb.sheetnames) and wb.sheetnames[0] == aba
    finally:
        wb.close()


def _gravar_modelo_fixo(
    origem: Path,
    destino: Path,
    headers: list[str],
    aba: str,
    log: LogFn,
    prefixo: str,
    dia: date,
) -> None:
    """Grava só as colunas do modelo. Coluna nova do JMS fica de fora."""
    df = _ler_df_xlsx(origem)
    _log_mudanca_colunas(
        log,
        f"{prefixo} | {dia.isoformat()}",
        [str(c) for c in df.columns],
        headers,
    )
    _gravar_df_xlsx(
        destino, _df_alinhar_preservar(df, headers), sheet_name=aba, log=log
    )


def _garantir_aba_sheet1(destino: Path) -> None:
    """A aba do conclusão precisa se chamar Sheet1 (o JMS grava 模板)."""
    titulo = "Sheet1"
    wb = load_workbook(destino)
    try:
        ws = wb.active
        if ws is None or ws.title == titulo:
            return
        if titulo in wb.sheetnames:
            wb[titulo].title = f"{titulo}_2"
        ws.title = titulo
        wb.save(destino)
    finally:
        wb.close()


def _dias_presentes_sharepoint(pasta: Path) -> dict[date, Path]:
    achados: dict[date, Path] = {}
    if not pasta.is_dir():
        return achados
    # xlsx preferencial; csv antigo (taxa) ainda conta p/ backup/limpeza
    arquivos = list(pasta.glob("*.xlsx")) + list(pasta.glob("*.csv"))
    for arq in arquivos:
        m = _NOME_DIA_RE.match(arq.name)
        if not m:
            continue
        try:
            d1 = datetime.strptime(m.group("d1"), "%d-%m-%Y").date()
            d2 = datetime.strptime(m.group("d2"), "%d-%m-%Y").date()
        except ValueError:
            continue
        if d1 != d2:
            continue
        # se já tem xlsx do dia, não sobrescreve com csv
        if d1 in achados and achados[d1].suffix.lower() == ".xlsx":
            continue
        achados[d1] = arq
    return achados


def _arquivos_padrao_dia(pasta: Path, dia: date) -> list[Path]:
    """Todos os arquivos do padrão nesse dia (único, 1 arquivo e 2 arquivo)."""
    achados: list[Path] = []
    if not pasta.is_dir():
        return achados
    for arq in list(pasta.glob("*.xlsx")) + list(pasta.glob("*.csv")):
        m = _NOME_DIA_RE.match(arq.name)
        if not m:
            continue
        try:
            d1 = datetime.strptime(m.group("d1"), "%d-%m-%Y").date()
            d2 = datetime.strptime(m.group("d2"), "%d-%m-%Y").date()
        except ValueError:
            continue
        if d1 == d2 == dia:
            achados.append(arq)
    return achados


def _remover_dia_padrao(pasta: Path, dia: date, backup_dir: Path, log: LogFn) -> int:
    n = 0
    for arq in _arquivos_padrao_dia(pasta, dia):
        _backup_e_remove(arq, backup_dir, log)
        n += 1
    return n


def _backup_e_remove(arq: Path, backup_dir: Path, log: LogFn) -> None:
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / arq.name
    if dest.exists():
        dest = backup_dir / f"{arq.stem}_{datetime.now():%Y%m%d_%H%M%S}{arq.suffix}"
    shutil.move(str(arq), str(dest))
    log("backup", "ok", f"{arq.name} → {dest.name}")


# ---------------------------------------------------------------------------
# Pacote / Conclusão — só renomeia/copia o xlsx do dia
# ---------------------------------------------------------------------------


def consolidar_copia_diaria(
    *,
    origem_filtro_dir: Path,
    filtro_id: str,
    pasta_dest: Path,
    prefixo: str,
    dias: list[date],
    backup_dir: Path,
    log: LogFn | None = None,
    limpar_fora: bool = True,
) -> dict:
    log = log or _noop
    presentes = _dias_presentes_sharepoint(pasta_dest)
    necessarios = set(dias)
    feitos = 0
    pulados = 0
    removidos = 0

    # remove fora da janela (a atualização diária não apaga o que já está)
    if limpar_fora:
        for dia, _arq in list(presentes.items()):
            if dia not in necessarios:
                removidos += _remover_dia_padrao(pasta_dest, dia, backup_dir, log)
                presentes.pop(dia, None)

    modelo = _MODELO_COPIA.get(prefixo)
    for dia in dias:
        dest = pasta_dest / nome_arquivo_dia(prefixo, dia)
        src = origem_filtro_dir / f"{filtro_id}_{dia.isoformat()}.xlsx"
        finais = finais_do_dia(pasta_dest, prefixo, dia)
        if finais:
            no_modelo = (
                all(_arquivo_no_modelo(arq, list(modelo[0]), modelo[1]) for arq in finais)
                if modelo
                else True
            )
            base = min(arq.stat().st_mtime for arq in finais)
            if no_modelo and (not src.exists() or src.stat().st_mtime <= base + 1):
                pulados += 1
                continue
        if not src.exists():
            log("acao", "running", f"{prefixo} | {dia}: origem ausente — pulando")
            pulados += 1
            continue
        if modelo:
            _gravar_modelo_fixo(
                src,
                dest,
                list(modelo[0]),
                modelo[1],
                log,
                prefixo,
                dia,
            )
        else:
            _copiar_renomeado(src, dest)
        feitos += 1
        log("acao", "ok", f"{prefixo} | {dia.isoformat()} → {dest.name}")

    return {"feitos": feitos, "pulados": pulados, "removidos": removidos}


# ---------------------------------------------------------------------------
# Taxa — une os 8 filtros do dia COM AS MESMAS COLUNAS do download JMS → XLSX
# ---------------------------------------------------------------------------


def _ler_df_xlsx(path: Path):
    """Lê xlsx rápido (calamine → openpyxl)."""
    import pandas as pd

    if not path.exists() or path.stat().st_size < 50:
        return pd.DataFrame()
    try:
        return pd.read_excel(path, engine="calamine")
    except Exception:  # noqa: BLE001
        return pd.read_excel(path, engine="openpyxl")


def _ler_cabecalhos_xlsx(path: Path) -> list[str]:
    import pandas as pd

    if not path.exists() or path.stat().st_size < 50:
        return []
    try:
        df = pd.read_excel(path, engine="calamine", nrows=0)
    except Exception:  # noqa: BLE001
        try:
            df = pd.read_excel(path, engine="openpyxl", nrows=0)
        except Exception:  # noqa: BLE001
            return []
    return [str(c) for c in df.columns]


def _unir_cabecalhos(lista_headers: list[list[str]]) -> list[str]:
    """Ordem do 1º arquivo + colunas extras dos demais (sem duplicar por nome)."""
    out: list[str] = []
    vistos: set[str] = set()
    for headers in lista_headers:
        for h in headers:
            k = _norm(h)
            if not k or k in vistos:
                continue
            vistos.add(k)
            out.append(h)
    return out


def _ler_formatos_colunas(path: Path) -> dict[str, str]:
    """number_format por coluna (1ª linha de dados) — igual ao xlsx baixado."""
    if not path.exists():
        return {}
    wb = load_workbook(path, read_only=True, data_only=False)
    try:
        ws = wb.active
        if hasattr(ws, "reset_dimensions"):
            ws.reset_dimensions()
        it = ws.iter_rows(min_row=1, max_row=3)
        try:
            header_row = next(it)
            data_row = next(it)
        except StopIteration:
            return {}
        out: dict[str, str] = {}
        for h_cell, v_cell in zip(header_row, data_row):
            if h_cell is None or h_cell.value is None:
                continue
            nome = str(h_cell.value).strip()
            if not nome:
                continue
            fmt = (v_cell.number_format or "").strip() if v_cell is not None else ""
            if fmt and fmt not in {"General", "@"}:
                out[nome] = fmt
                out[_norm(nome)] = fmt
        return out
    finally:
        wb.close()


def _df_alinhar_preservar(df, headers: list[str]):
    """Reindexa para ``headers`` preservando tipos (datetime/número/texto).

    O arquivo final fica só com as colunas do modelo. Coluna extra do JMS
    é descartada. Coluna do modelo que o JMS não mandou sai vazia.
    """
    import pandas as pd

    if df is None or df.empty:
        return pd.DataFrame(columns=headers)
    mapa = {_norm(str(c)): c for c in df.columns}
    out = {}
    for h in headers:
        src = mapa.get(_norm(h))
        if src is None:
            out[h] = pd.Series([None] * len(df))
            continue
        # NÃO converter datetime → string (Data = yyyy-MM-dd no Excel)
        out[h] = df[src]
    return pd.DataFrame(out)


def _desvio_colunas_taxa(df, headers: list[str]) -> tuple[list[str], list[str]]:
    """Colunas do JMS fora do modelo do dia 17, e colunas do modelo ausentes."""
    if df is None:
        return [], list(headers)
    origem = {_norm(str(c)): str(c) for c in df.columns}
    modelo = {_norm(h) for h in headers}
    extras = [nome for chave, nome in origem.items() if chave and chave not in modelo]
    faltando = [h for h in headers if _norm(h) not in origem]
    return extras, faltando


def _cabecalho_em_branco(nome: str) -> bool:
    texto = (nome or "").strip()
    return not texto or texto.casefold().startswith("unnamed:")


def _evento(curto: str, titulo: str, itens: list[str]) -> dict[str, Any]:
    return {"curto": curto, "titulo": titulo, "itens": itens}


def classificar_colunas(
    nomes_jms: list[str],
    modelo: list[str],
    *,
    ignorar: list[str] | None = None,
) -> list[dict[str, Any]]:
    """O que mudou no cabeçalho do JMS em relação ao modelo.

    Não muda o arquivo. Lista vazia significa que os nomes bateram.
    Cada item tem um texto curto para o log e a lista de nomes para o TXT.
    """
    fora = {_norm(nome) for nome in (ignorar or [])}
    modelo_uso = [nome for nome in modelo if _norm(nome) not in fora]
    eventos: list[dict[str, Any]] = []
    vazias = [
        str(i)
        for i, nome in enumerate(nomes_jms, start=1)
        if _cabecalho_em_branco(str(nome))
    ]
    if vazias:
        eventos.append(
            _evento(
                "cabeçalho vazio na posição " + ", ".join(vazias),
                "Cabeçalho vazio, ignorado",
                [f"posição {pos}" for pos in vazias],
            )
        )

    vistos: set[str] = set()
    duplicadas: list[str] = []
    unicos: list[str] = []
    for nome in nomes_jms:
        texto = str(nome).strip()
        if _cabecalho_em_branco(texto):
            continue
        chave = _norm(texto)
        if chave in vistos:
            duplicadas.append(texto)
            continue
        vistos.add(chave)
        unicos.append(texto)
    if duplicadas:
        eventos.append(
            _evento(
                "nome duplicado: " + ", ".join(duplicadas),
                "Nome duplicado, fica a primeira",
                duplicadas,
            )
        )

    modelo_por_nome = {_norm(nome): nome for nome in modelo_uso}
    jms_por_nome = {_norm(nome): nome for nome in unicos}
    novas = [nome for nome in unicos if _norm(nome) not in modelo_por_nome]
    sumiram = [nome for nome in modelo_uso if _norm(nome) not in jms_por_nome]
    grafia = [
        f"{jms_por_nome[chave]}  =  {esperado}"
        for chave, esperado in modelo_por_nome.items()
        if chave in jms_por_nome and jms_por_nome[chave] != esperado
    ]
    if grafia:
        eventos.append(
            _evento(
                "grafia diferente, continua a mesma coluna",
                "Grafia diferente, continua a mesma coluna",
                grafia,
            )
        )

    ordem_jms = [_norm(nome) for nome in unicos if _norm(nome) in modelo_por_nome]
    ordem_modelo = [_norm(nome) for nome in modelo_uso if _norm(nome) in jms_por_nome]
    if ordem_jms and ordem_jms != ordem_modelo:
        eventos.append(
            _evento(
                "ordem diferente, arquivo final na ordem do modelo",
                "Ordem diferente no JMS",
                ["O arquivo final continua na ordem do modelo"],
            )
        )

    if len(novas) == 1 and len(sumiram) == 1:
        eventos.append(
            _evento(
                f"possível renomeação: '{sumiram[0]}' saiu, JMS mandou '{novas[0]}'",
                "Possível renomeação, o nome não foi trocado",
                [
                    f"saiu: {sumiram[0]}",
                    f"entrou: {novas[0]}",
                    "A antiga sai vazia e a nova fica de fora",
                ],
            )
        )
        return eventos
    if novas and sumiram and len(novas) == len(sumiram):
        eventos.append(
            _evento(
                f"pode ser troca de nome: saíram {len(sumiram)}, entraram {len(novas)}",
                "Pode ser troca de nome, não escolhi qual é qual",
                [f"saiu: {nome}" for nome in sumiram]
                + [f"entrou: {nome}" for nome in novas]
                + ["As novas ficam de fora e as antigas saem vazias"],
            )
        )
        return eventos
    if sumiram:
        eventos.append(
            _evento(
                (
                    f"coluna vazia: {sumiram[0]}"
                    if len(sumiram) == 1
                    else f"{len(sumiram)} colunas vazias"
                ),
                "Coluna do modelo sem origem, vazia",
                sumiram,
            )
        )
    if novas:
        eventos.append(
            _evento(
                (
                    f"coluna nova, ignorada: {novas[0]}"
                    if len(novas) == 1
                    else f"{len(novas)} colunas novas, ignoradas"
                ),
                "Coluna nova, ignorada",
                novas,
            )
        )
    if novas and sumiram:
        eventos.append(
            _evento(
                f"não tratei como troca de nome: saíram {len(sumiram)} e entraram {len(novas)}",
                "Não tratei como troca de nome",
                [f"Saíram {len(sumiram)} e entraram {len(novas)}"],
            )
        )
    return eventos


def _texto_curto_colunas(eventos: list[dict[str, Any]]) -> str:
    return "; ".join(str(evento["curto"]) for evento in eventos)


def _log_mudanca_colunas(
    log: LogFn,
    rotulo: str,
    nomes_jms: list[str],
    modelo: list[str],
    *,
    ignorar: list[str] | None = None,
) -> None:
    eventos = classificar_colunas(nomes_jms, modelo, ignorar=ignorar)
    if eventos:
        log("acao", "ok", f"{rotulo}: {_texto_curto_colunas(eventos)}")


def examinar_colunas_jms(
    fontes: list[tuple[str, Path]],
    modelo: list[str] | tuple[str, ...],
    *,
    ignorar: list[str] | None = None,
) -> list[tuple[str, list[dict[str, Any]]]]:
    """Lê o cabeçalho de cada arquivo e devolve o que mudou."""
    saida: list[tuple[str, list[dict[str, Any]]]] = []
    for rotulo, path in fontes:
        if not path.exists() or path.stat().st_size < 50:
            continue
        saida.append(
            (
                rotulo,
                classificar_colunas(
                    _ler_cabecalhos_xlsx(path), list(modelo), ignorar=ignorar
                ),
            )
        )
    return saida


def resumo_colunas_jms(
    analise: list[tuple[str, list[dict[str, Any]]]],
) -> str:
    """Uma frase curta para o log. Os nomes ficam no TXT."""
    if not analise:
        return ""
    iguais = [rotulo for rotulo, eventos in analise if not eventos]
    mudancas = [
        (rotulo, _texto_curto_colunas(eventos))
        for rotulo, eventos in analise
        if eventos
    ]
    if not mudancas:
        return "colunas do JMS iguais ao modelo"
    partes = [f"{rotulo}: {texto}" for rotulo, texto in mudancas]
    if iguais:
        partes.append(", ".join(iguais) + ": colunas iguais")
    return "JMS " + " | ".join(partes)


def linhas_colunas_jms(
    analise: list[tuple[str, list[dict[str, Any]]]],
) -> list[str]:
    """Bloco do TXT, com um nome de coluna por linha."""
    if not analise:
        return ["    JMS: arquivo de origem não encontrado"]
    grupos: list[tuple[list[str], list[dict[str, Any]]]] = []
    for rotulo, eventos in analise:
        chave = tuple(
            (evento["titulo"], tuple(evento["itens"])) for evento in eventos
        )
        if grupos and tuple(
            (evento["titulo"], tuple(evento["itens"])) for evento in grupos[-1][1]
        ) == chave:
            grupos[-1][0].append(rotulo)
        else:
            grupos.append(([rotulo], eventos))
    linhas: list[str] = []
    for rotulos, eventos in grupos:
        linhas.append("    JMS " + ", ".join(rotulos))
        if not eventos:
            linhas.append("      colunas iguais ao modelo")
            continue
        for evento in eventos:
            linhas.append(f"      {evento['titulo']}")
            for item in evento["itens"]:
                linhas.append(f"        - {item}")
    return linhas


def _excel_valor(v):
    """Normaliza valor pandas → Excel (mantém datetime; NaN/NaT → None)."""
    import math

    import pandas as pd

    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, float) and math.isnan(v):
        return None
    if hasattr(v, "to_pydatetime"):
        try:
            return v.to_pydatetime()
        except Exception:  # noqa: BLE001
            return v
    if isinstance(v, str) and v.strip() == "":
        return None
    return v


def _como_texto_id(v):
    """Identificador longo → texto, sem notação científica nem '.0'."""
    v = _excel_valor(v)
    if v is None:
        return None
    if isinstance(v, float):
        if v.is_integer():
            return str(int(v))
        return format(v, "f").rstrip("0").rstrip(".")
    if isinstance(v, int):
        return str(v)
    texto = str(v).strip()
    if texto.endswith(".0") and texto[:-2].isdigit():
        return texto[:-2]
    return texto or None


# No Ticket - DD-MM_DD-MM.xlsx estas colunas são texto. Remessa numérica
# quebra o Power BI: "cannot convert the value 8880... to type Text".
_TEXTO_TICKET = {
    _norm(nome)
    for nome in (
        "Número do ticket",
        "Número da Remessa",
        "Encomenda No.",
        "Tipo de item problemático nível 1",
        "Tipo de item problemático nível 2",
        "Manipulador final",
        "Nome do cliente",
        "UF Destino",
        "Cidade Destino",
        "Origem do Pedido",
        "Relatório",
        "canal",
        "Estação de aceitação",
        "Registrante",
    )
}
_DATA_TICKET = {
    _norm("data de registro"),
    _norm("Data de processamento de retorno"),
}
_FMT_DATA_TICKET = "mm-dd-yy"


def _como_data_ticket(v):
    """Data do modelo de tickets: datetime, formato mm-dd-yy."""
    v = _excel_valor(v)
    if v is None:
        return None
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    texto = str(v).strip()
    if not texto:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%Y",
    ):
        try:
            return datetime.strptime(texto[:19], fmt)
        except ValueError:
            continue
    return None


def _apagar_partes(destino: Path) -> None:
    for parte in (1, 2):
        extra = destino.with_name(
            f"{destino.stem} - {parte} arquivo{destino.suffix}"
        )
        if not extra.exists():
            continue
        try:
            extra.unlink()
        except OSError:
            pass


def _gravar_tickets_xlsx(destino: Path, df, log: LogFn | None = None) -> None:
    """Aba Export no modelo do BI: IDs em texto e datas em mm-dd-yy.

    Acima de 800 mil linhas grava dois arquivos, ``1 arquivo`` e ``2 arquivo``.
    """
    n = 0 if df is None else len(df)
    if n <= LIMITE_LINHAS_ARQUIVO:
        _gravar_tickets_um(destino, df, log)
        _apagar_partes(destino)
        return
    p1 = destino.with_name(f"{destino.stem} - 1 arquivo{destino.suffix}")
    p2 = destino.with_name(f"{destino.stem} - 2 arquivo{destino.suffix}")
    parte1 = df.iloc[:LIMITE_LINHAS_ARQUIVO]
    parte2 = df.iloc[LIMITE_LINHAS_ARQUIVO:]
    excel_max = 1_048_575
    if len(parte2) > excel_max:
        if log:
            log(
                "acao",
                "error",
                f"{destino.stem}: {n} linhas não cabem em dois arquivos do Excel; "
                "o restante ficou de fora",
            )
        parte2 = parte2.iloc[:excel_max]
    _gravar_tickets_um(p1, parte1, log)
    _gravar_tickets_um(p2, parte2, log)
    if destino.exists():
        try:
            destino.unlink()
        except OSError:
            pass
    if log:
        log(
            "acao",
            "ok",
            f"{destino.stem}: {n} linhas — dividido em {p1.name} e {p2.name}",
        )


def _gravar_tickets_um(destino: Path, df, log: LogFn | None = None) -> None:
    import xlsxwriter

    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp.xlsx")
    headers = [str(c) for c in df.columns]
    wb = xlsxwriter.Workbook(
        tmp,
        {
            "strings_to_urls": False,
            "strings_to_numbers": False,
            "constant_memory": True,
        },
    )
    ws = wb.add_worksheet("Export")
    fmt_data = wb.add_format({"num_format": _FMT_DATA_TICKET})
    for col, nome in enumerate(headers):
        ws.write_string(0, col, nome)
    for linha, row in enumerate(df.itertuples(index=False, name=None), start=1):
        for col, nome in enumerate(headers):
            chave = _norm(nome)
            valor = row[col] if col < len(row) else None
            if chave in _DATA_TICKET:
                data = _como_data_ticket(valor)
                if data is None:
                    continue
                ws.write_datetime(linha, col, data, fmt_data)
                continue
            if chave in _TEXTO_TICKET:
                texto = _como_texto_id(valor)
                if texto is None:
                    continue
                ws.write_string(linha, col, texto)
    wb.close()
    _colocar_no_lugar(tmp, destino, log)


def _gravar_df_xlsx(
    destino: Path, df, *, sheet_name: str = "sheet1", log: LogFn | None = None
) -> None:
    """Grava DataFrame → xlsx (xlsxwriter).

    Acima de 800 mil linhas grava ``- 1 arquivo`` e ``- 2 arquivo``
    no lugar do nome único.
    """
    import pandas as pd

    destino.parent.mkdir(parents=True, exist_ok=True)
    n = 0 if df is None else len(df)
    if n <= LIMITE_LINHAS_ARQUIVO:
        _gravar_um_df(destino, df, sheet_name=sheet_name, log=log)
        _apagar_partes(destino)
        return
    p1 = destino.with_name(destino.stem + " - 1 arquivo" + destino.suffix)
    p2 = destino.with_name(destino.stem + " - 2 arquivo" + destino.suffix)
    parte2 = df.iloc[LIMITE_LINHAS_ARQUIVO:]
    excel_max = 1_048_575
    if len(parte2) > excel_max:
        if log:
            log(
                "acao",
                "error",
                f"{destino.stem}: {n} linhas não cabem em dois arquivos do Excel; "
                "o restante ficou de fora",
            )
        parte2 = parte2.iloc[:excel_max]
    _gravar_um_df(p1, df.iloc[:LIMITE_LINHAS_ARQUIVO], sheet_name=sheet_name, log=log)
    _gravar_um_df(p2, parte2, sheet_name=sheet_name, log=log)
    if destino.exists():
        try:
            destino.unlink()
        except OSError:
            pass
    if log:
        log(
            "acao",
            "ok",
            f"{destino.stem}: {n} linhas — dividido em {p1.name} e {p2.name}",
        )


def _gravar_um_df(destino: Path, df, *, sheet_name: str, log: LogFn | None) -> None:
    import pandas as pd

    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp.xlsx")
    with pd.ExcelWriter(
        tmp,
        engine="xlsxwriter",
        engine_kwargs={"options": {"strings_to_urls": False}},
    ) as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)
    _colocar_no_lugar(tmp, destino, log)


# No Query Sla estas colunas são texto (t=s). Pedido e remessa como número
# quebram o Power BI: "cannot convert the value 8880... to type Text".
_TEXTO_TAXA = {
    _norm(nome)
    for nome in (
        "Pedido",
        "Número da Remessa",
        "Regional de Origem",
        "Nome SC Origem",
        "Nome da base de origem",
        "Estado de Origem",
        "Município de Origem",
        "Regional de destino",
        "Nome SC Destino",
        "Nome da base destino",
        "Estado de Destino",
        "Município de Destino",
        "Nome da origem do pedido",
        "Nome do cliente",
        "Código do cliente",
        "Plataforma de e-commerce",
        "Entrega no prazo?",
        "Tentativa de entrega no prazo?",
        "Motivo de insucesso na primeira saída para entrega",
        "Motivo de insucesso na segunda saída para entrega",
        "Motivo de insucesso na terceira saída para entrega",
    )
}

# No Query Sla estes horários ficam como serial General, sem formato de data.
_SERIAL_TAXA = {
    _norm(nome)
    for nome in (
        "Primeiro Bipe",
        "Horário da primeira saída para entrega",
        "Horário da segunda saída para entrega",
        "Horário da terceira saída para entrega",
    )
}

# Formatos do modelo Query Sla (aba sheet1). O resto fica General.
_FMT_TAXA_MODELO: dict[str, str] = {
    "Data": "m/d/yyyy",
    "Horário da confirmação do pedido": "m/d/yyyy h:mm",
    "Horário de coleta": "m/d/yyyy h:mm",
    "Horário da entrega": "m/d/yyyy h:mm",
    "Data prevista de entrega": "m/d/yyyy h:mm",
}
_COLUNA_AMARELA = _norm("Data prevista de entrega")
_FILL_CABECALHO_VERDE = None
_FILL_AMARELO = None
_FONTE_CABECALHO = None


def _estilos_taxa():
    """Cabeçalho verde do Query Sla (#4EA72E) e a coluna prevista em amarelo."""
    global _FILL_CABECALHO_VERDE, _FILL_AMARELO, _FONTE_CABECALHO
    if _FONTE_CABECALHO is not None:
        return _FONTE_CABECALHO, _FILL_CABECALHO_VERDE, _FILL_AMARELO
    from openpyxl.styles import Font, PatternFill

    _FONTE_CABECALHO = Font(name="Aptos Narrow", bold=True, color="FFFFFFFF", size=11)
    _FILL_CABECALHO_VERDE = PatternFill("solid", fgColor="4EA72E")
    _FILL_AMARELO = PatternFill("solid", fgColor="FFFF00")
    return _FONTE_CABECALHO, _FILL_CABECALHO_VERDE, _FILL_AMARELO


def _excel_serial(v):
    """Datetime → serial Excel (General), como Primeiro Bipe no Query Sla."""
    v = _excel_valor(v)
    if v is None:
        return None
    if isinstance(v, datetime):
        return (v - datetime(1899, 12, 30)).total_seconds() / 86400
    if isinstance(v, date):
        return (datetime(v.year, v.month, v.day) - datetime(1899, 12, 30)).days
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def _como_numero(v):
    v = _excel_valor(v)
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def _anexar_tabela_querys(
    path: Path, n_linhas: int, headers: list[str], log: LogFn | None = None
) -> None:
    """Tabela Querys + TableStyleMedium7: o verde do Query Sla."""
    import zipfile
    from xml.sax.saxutils import escape

    from openpyxl.utils import get_column_letter

    ultima = get_column_letter(len(headers))
    ref = f"A1:{ultima}{max(n_linhas, 1)}"
    cols = "".join(
        f'<tableColumn id="{i}" name="{escape(nome)}"/>'
        for i, nome in enumerate(headers, start=1)
    )
    table_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<table xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'id="1" name="Querys" displayName="Querys" ref="{ref}" totalsRowShown="0">'
        f'<autoFilter ref="{ref}"/>'
        f'<tableColumns count="{len(headers)}">{cols}</tableColumns>'
        '<tableStyleInfo name="TableStyleMedium7" showFirstColumn="0" '
        'showLastColumn="0" showRowStripes="1" showColumnStripes="0"/>'
        "</table>"
    ).encode("utf-8")
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/table" '
        'Target="../tables/table1.xml"/>'
        "</Relationships>"
    ).encode("utf-8")
    override = (
        '<Override PartName="/xl/tables/table1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.table+xml"/>'
    )
    parte = b'<tableParts count="1"><tablePart r:id="rId1"/></tableParts></worksheet>'
    tmp = path.with_suffix(".tbl.xlsx")
    if tmp.exists():
        tmp.unlink()
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(
        tmp, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            nome = item.filename
            if nome in (
                "xl/tables/table1.xml",
                "xl/worksheets/_rels/sheet1.xml.rels",
            ):
                continue
            if nome == "[Content_Types].xml":
                xml = zin.read(nome).decode("utf-8")
                if override not in xml:
                    xml = xml.replace("</Types>", override + "</Types>")
                zout.writestr(nome, xml.encode("utf-8"))
                continue
            if nome == "xl/worksheets/sheet1.xml":
                info = zipfile.ZipInfo(nome)
                info.compress_type = zipfile.ZIP_DEFLATED
                marcador = b"</worksheet>"
                ns_r = (
                    b' xmlns:r="http://schemas.openxmlformats.org/'
                    b'officeDocument/2006/relationships"'
                )
                pending = b""
                abriu = False
                with zin.open(item) as src, zout.open(info, "w") as dst:
                    while True:
                        bloco = src.read(1024 * 1024)
                        if not bloco:
                            if marcador not in pending:
                                raise RuntimeError("planilha sem </worksheet>")
                            pre, _, pos = pending.rpartition(marcador)
                            dst.write(pre)
                            dst.write(parte)
                            dst.write(pos)
                            break
                        pending += bloco
                        if not abriu:
                            ini = pending.find(b"<worksheet")
                            fim = pending.find(b">", ini) if ini >= 0 else -1
                            if ini < 0 or fim < 0:
                                continue
                            tag = pending[ini : fim + 1]
                            if b"xmlns:r=" not in tag:
                                tag = tag[:-1] + ns_r + b">"
                                pending = pending[:ini] + tag + pending[fim + 1 :]
                            abriu = True
                        if len(pending) > len(marcador) + 1024 * 1024:
                            corte = len(pending) - len(marcador)
                            dst.write(pending[:corte])
                            pending = pending[corte:]
                continue
            zout.writestr(nome, zin.read(nome))
        zout.writestr("xl/tables/table1.xml", table_xml)
        zout.writestr("xl/worksheets/_rels/sheet1.xml.rels", rels_xml)
    _colocar_no_lugar(tmp, path, log)


def consolidar_taxa_dia(
    *,
    taxa_root: Path,
    pasta_dest: Path,
    dia: date,
    log: LogFn | None = None,
) -> Path:
    """Um XLSX/dia: 8 filtros empilhados no modelo do Query Sla do dia 17.

    Aba ``sheet1``, as 42 colunas daquele arquivo, tabela ``Querys`` no estilo
    verde (TableStyleMedium7). Coluna nova do JMS não entra.
    """
    import xlsxwriter

    log = log or _noop
    dest = pasta_dest / nome_arquivo_dia("taxa_cumprimento_prazo", dia, ext="xlsx")
    pasta_dest.mkdir(parents=True, exist_ok=True)

    # remove CSV/legado/tmp do mesmo dia (não deixar lixo ao lado do XLSX)
    dia_br = fmt_br(dia)
    faltando = filtros_taxa_ausentes(taxa_root, dia)
    if faltando:
        for antigo in pasta_dest.glob(f"taxa_cumprimento_prazo - {dia_br}_{dia_br}*"):
            try:
                antigo.unlink()
            except OSError:
                pass
        log(
            "acao",
            "error",
            f"taxa | {dia.isoformat()} — não uno: faltam "
            f"{', '.join(faltando)}. Esse dia não fica pronto para o SharePoint.",
        )
        raise TaxaIncompleta(dia, faltando)
    for antigo in pasta_dest.glob(f"taxa_cumprimento_prazo - {dia_br}_{dia_br}*"):
        if antigo.resolve() == dest.resolve():
            continue
        try:
            antigo.unlink()
        except Exception:  # noqa: BLE001
            pass
    fontes: list[tuple[str, Path]] = []
    for fid in FILTROS_TAXA:
        src = taxa_root / "filtros" / fid / f"{fid}_{dia.isoformat()}.xlsx"
        fontes.append((fid, src))

    headers = list(COLUNAS_TAXA_DESTINO)
    fmt_map = {
        nome: fmt for nome, fmt in _FMT_TAXA_MODELO.items()
    }
    fmt_map.update({_norm(nome): fmt for nome, fmt in _FMT_TAXA_MODELO.items()})
    log(
        "acao",
        "running",
        f"taxa | {dia.isoformat()} — unindo {len(fontes)} filtros → XLSX "
        f"sheet1 ({len(headers)} cols, tabela Querys)",
    )

    def _fmt_col(nome: str) -> str | None:
        return fmt_map.get(nome) or fmt_map.get(_norm(nome))

    kinds: list[str] = []
    for h in headers:
        chave = _norm(h)
        if chave in _TEXTO_TAXA:
            kinds.append("texto")
        elif chave in _SERIAL_TAXA:
            kinds.append("serial")
        else:
            kinds.append("numero")

    # constant_memory não volta atrás: ao passar de 800 mil, fecha o
    # 1 arquivo e abre o 2 arquivo com o mesmo cabeçalho.
    livro: dict[str, object] = {}

    def _abrir(caminho: Path) -> None:
        if caminho.exists():
            caminho.unlink()
        wb = xlsxwriter.Workbook(
            str(caminho),
            {
                "constant_memory": True,
                "strings_to_urls": False,
                "strings_to_numbers": False,
            },
        )
        ws = wb.add_worksheet("sheet1")
        cab_verde = wb.add_format(
            {
                "font_name": "Aptos Narrow",
                "bold": True,
                "font_color": "#FFFFFF",
                "font_size": 11,
                "bg_color": "#4EA72E",
            }
        )
        cab_amarelo = wb.add_format(
            {
                "font_name": "Aptos Narrow",
                "bold": True,
                "font_color": "#FFFFFF",
                "font_size": 11,
                "bg_color": "#FFFF00",
            }
        )
        formatos: list = []
        for h in headers:
            chave = _norm(h)
            props: dict[str, str] = {}
            fmt = _fmt_col(h)
            if fmt:
                props["num_format"] = fmt
            if chave == _COLUNA_AMARELA:
                props["bg_color"] = "#FFFF00"
            formatos.append(wb.add_format(props) if props else None)
            ws.write(
                0,
                len(formatos) - 1,
                h,
                cab_amarelo if chave == _COLUNA_AMARELA else cab_verde,
            )
        livro["wb"] = wb
        livro["ws"] = ws
        livro["formatos"] = formatos
        livro["tmp"] = caminho
        livro["row_i"] = 1
        livro["nesta"] = 0

    def _fechar(destino_final: Path) -> None:
        livro["wb"].close()
        _colocar_no_lugar(livro["tmp"], destino_final, log)
        _anexar_tabela_querys(destino_final, int(livro["nesta"]) + 1, headers, log)

    if not headers:
        _abrir(dest.with_suffix(".tmp.xlsx"))
        _fechar(dest)
        _limpar_formato_oposto(
            pasta_dest, "taxa_cumprimento_prazo", dia, partido=False
        )
        log("acao", "ok", f"taxa | {dia.isoformat()} → {dest.name} (0 linhas)")
        return dest

    _abrir(dest.with_suffix(".tmp.xlsx"))
    parte = 1
    total = 0
    cortado = False
    n_cols = len(headers)
    excel_max = 1_048_575

    for fid, src in fontes:
        if cortado:
            break
        t0 = datetime.now()
        df = _ler_df_xlsx(src)
        if df is None or df.empty:
            log("acao", "ok", f"taxa | {dia} + {fid}: 0 linhas")
            continue
        _log_mudanca_colunas(
            log,
            f"taxa | {dia} + {fid}",
            [str(c) for c in df.columns],
            headers,
        )
        df2 = _df_alinhar_preservar(df, headers)
        del df
        n = 0
        for rec in df2.itertuples(index=False, name=None):
            if parte == 1 and int(livro["nesta"]) >= LIMITE_LINHAS_ARQUIVO:
                p1 = pasta_dest / nome_arquivo_dia(
                    "taxa_cumprimento_prazo", dia, parte=1
                )
                _fechar(p1)
                parte = 2
                _abrir(pasta_dest / f".{dest.stem}.parte2.tmp.xlsx")
                log(
                    "acao",
                    "ok",
                    f"taxa | {dia.isoformat()} passou de {LIMITE_LINHAS_ARQUIVO} "
                    f"linhas — {p1.name}",
                )
            if parte == 2 and int(livro["nesta"]) >= excel_max:
                cortado = True
                log(
                    "acao",
                    "error",
                    f"taxa | {dia.isoformat()} não cabe em dois arquivos do Excel; "
                    "o restante deste dia ficou de fora",
                )
                break
            ws = livro["ws"]
            formatos = livro["formatos"]
            row_i = int(livro["row_i"])
            for c in range(n_cols):
                raw = rec[c]
                kind = kinds[c]
                if kind == "texto":
                    val = _como_texto_id(raw)
                elif kind == "serial":
                    val = _excel_serial(raw)
                else:
                    val = _como_numero(raw)
                if val is None:
                    continue
                fmt = formatos[c]
                if fmt is None:
                    ws.write(row_i, c, val)
                else:
                    ws.write(row_i, c, val, fmt)
            livro["row_i"] = row_i + 1
            livro["nesta"] = int(livro["nesta"]) + 1
            n += 1
            total += 1
        del df2
        dt = (datetime.now() - t0).total_seconds()
        log(
            "acao",
            "ok",
            f"taxa | {dia} + {fid}: {n} linhas ({dt:.1f}s) acum={total}",
        )

    if parte == 1:
        _fechar(dest)
        _limpar_formato_oposto(
            pasta_dest, "taxa_cumprimento_prazo", dia, partido=False
        )
        log("acao", "ok", f"taxa | {dia.isoformat()} → {dest.name} ({total} linhas)")
        return dest

    p2 = pasta_dest / nome_arquivo_dia("taxa_cumprimento_prazo", dia, parte=2)
    _fechar(p2)
    _limpar_formato_oposto(pasta_dest, "taxa_cumprimento_prazo", dia, partido=True)
    p1 = pasta_dest / nome_arquivo_dia("taxa_cumprimento_prazo", dia, parte=1)
    log(
        "acao",
        "ok",
        f"taxa | {dia.isoformat()} → {p1.name} + {p2.name} ({total} linhas)",
    )
    return p1


def _tem_tabela_querys(path: Path) -> bool:
    import zipfile

    try:
        with zipfile.ZipFile(path) as z:
            if "xl/tables/table1.xml" not in z.namelist():
                return False
            xml = z.read("xl/tables/table1.xml")
    except (OSError, zipfile.BadZipFile):
        return False
    return b'name="Querys"' in xml and b"TableStyleMedium7" in xml


def _taxa_no_modelo(path: Path) -> bool:
    """True se a aba é sheet1, as 42 colunas do dia 17 batem, a tabela Querys existe,
    Data está em m/d/yyyy e remessa/pedido/cliente estão em texto.
    """
    have = [_norm(h) for h in _ler_cabecalhos_xlsx(path)]
    if have != [_norm(c) for c in COLUNAS_TAXA_DESTINO]:
        return False
    wb = load_workbook(path, read_only=True)
    try:
        if not wb.sheetnames or wb.sheetnames[0] != "sheet1":
            return False
        ws = wb[wb.sheetnames[0]]
        linhas = ws.iter_rows(min_row=1, max_row=2, values_only=False)
        header = next(linhas, None)
        data = next(linhas, None)
        if header is None or data is None:
            return True
        idx = {
            _norm(str(c.value)): i
            for i, c in enumerate(header)
            if c.value is not None
        }
        i_data = idx.get("data")
        if i_data is None or i_data >= len(data):
            return False
        fmt = (data[i_data].number_format or "").replace("\\", "").lower()
        if not (fmt.startswith("m/d/yyyy") and "h" not in fmt):
            return False
        if not _tem_tabela_querys(path):
            return False
        for nome in ("Número da Remessa", "Pedido", "Código do cliente"):
            i = idx.get(_norm(nome))
            if i is None or i >= len(data):
                return False
            cel = data[i]
            if cel.value is None or cel.value == "":
                continue
            if cel.data_type != "s" or not isinstance(cel.value, str):
                return False
        return True
    finally:
        wb.close()


_COLUNAS_PROIBIDAS_TAXA = (
    "客户一级类型",
    "客户二级类型",
    "客户三级类型",
    "客户平台归属",
)


def problemas_taxa_dia(taxa_root: Path, pasta_dest: Path, dia: date) -> list[str]:
    """O que impede o dia de estar igual ao Query Sla do dia 17."""
    problemas: list[str] = []
    finais = finais_do_dia(pasta_dest, "taxa_cumprimento_prazo", dia)
    if not finais:
        problemas.append("arquivo final ausente")
    else:
        modelo = [_norm(c) for c in COLUNAS_TAXA_DESTINO]
        for dest in finais:
            have = [_norm(h) for h in _ler_cabecalhos_xlsx(dest)]
            if have != modelo:
                problemas.append(
                    f"{dest.name}: colunas diferentes do dia 17 "
                    f"({len(have)} no arquivo, {len(modelo)} no modelo)"
                )
            proibidas = [nome for nome in _COLUNAS_PROIBIDAS_TAXA if _norm(nome) in have]
            if proibidas:
                problemas.append(
                    f"{dest.name}: coluna nova do JMS entrou: " + ", ".join(proibidas)
                )
            if not _taxa_no_modelo(dest):
                if not any("colunas diferentes" in p for p in problemas):
                    problemas.append(
                        f"{dest.name}: aba, data ou texto fora do modelo do dia 17"
                    )
    faltando = [
        fid
        for fid in FILTROS_TAXA
        if not (taxa_root / "filtros" / fid / f"{fid}_{dia.isoformat()}.xlsx").exists()
    ]
    if faltando:
        problemas.append("filtros não baixados: " + ", ".join(faltando))
    return problemas


def problemas_relatorio_dia(
    origem: Path,
    pasta_dest: Path,
    prefixo: str,
    dia: date,
    *,
    aba: str | None = None,
    colunas: tuple[str, ...] | list[str] | None = None,
) -> list[str]:
    """Arquivo do dia existe, a aba bate e as colunas são as do modelo."""
    problemas: list[str] = []
    finais = finais_do_dia(pasta_dest, prefixo, dia)
    if not finais:
        if not origem.exists():
            problemas.append("origem ausente")
        else:
            problemas.append("arquivo final ausente")
        return problemas
    for dest in finais:
        if colunas:
            have = [_norm(h) for h in _ler_cabecalhos_xlsx(dest)]
            modelo = [_norm(c) for c in colunas]
            if have != modelo:
                problemas.append(
                    f"{dest.name}: colunas diferentes do modelo "
                    f"({len(have)} no arquivo, {len(modelo)} no modelo)"
                )
        if aba:
            wb = load_workbook(dest, read_only=True)
            try:
                atual = wb.sheetnames[0] if wb.sheetnames else ""
            finally:
                wb.close()
            if atual != aba:
                problemas.append(f"{dest.name}: aba é {atual or 'vazia'}, esperado {aba}")
    return problemas


def consolidar_taxa_mes(
    *,
    taxa_root: Path,
    pasta_dest: Path,
    dias: list[date],
    backup_dir: Path,
    log: LogFn | None = None,
    limpar_fora: bool = True,
) -> dict:
    """1 mês: 1 XLSX/dia juntando os 8 filtros (colunas iguais ao download)."""
    log = log or _noop
    feitos = pulados = removidos = 0
    incompletos: list[dict] = []
    necessarios = set(dias)
    pasta_dest.mkdir(parents=True, exist_ok=True)

    # limpa tentativa antiga (1 pasta por filtro) + CSV legado
    for fid in FILTROS_TAXA:
        sub = pasta_dest / fid
        if sub.is_dir():
            bkp = backup_dir / "_por_filtro" / fid
            bkp.mkdir(parents=True, exist_ok=True)
            for arq in sub.glob("*.xlsx"):
                _backup_e_remove(arq, bkp, log)
                removidos += 1
            try:
                sub.rmdir()
            except OSError:
                pass
    for csv_old in pasta_dest.glob("taxa_cumprimento_prazo - *.csv"):
        _backup_e_remove(csv_old, backup_dir, log)
        removidos += 1

    if limpar_fora:
        presentes = _dias_presentes_sharepoint(pasta_dest)
        for dia, _arq in list(presentes.items()):
            if dia not in necessarios:
                removidos += _remover_dia_padrao(pasta_dest, dia, backup_dir, log)

    presentes = _dias_presentes_sharepoint(pasta_dest)
    for dia in dias:
        # CSV do mesmo dia → força regenerar em XLSX
        csv_dia = pasta_dest / nome_arquivo_dia(
            "taxa_cumprimento_prazo", dia, ext="csv"
        )
        if csv_dia.exists():
            _backup_e_remove(csv_dia, backup_dir, log)
            removidos += 1
            presentes.pop(dia, None)

        ausentes = filtros_taxa_ausentes(taxa_root, dia)
        if ausentes:
            try:
                consolidar_taxa_dia(
                    taxa_root=taxa_root, pasta_dest=pasta_dest, dia=dia, log=log
                )
            except TaxaIncompleta as exc:
                incompletos.append(
                    {"dia": exc.dia.isoformat(), "filtros": exc.faltando}
                )
                presentes.pop(dia, None)
                continue
        finais = finais_do_dia(pasta_dest, "taxa_cumprimento_prazo", dia)
        if finais and dia in presentes:
            precisa = any(not _taxa_no_modelo(arq) for arq in finais)
            if not precisa:
                base = min(arq.stat().st_mtime for arq in finais)
                for fid in FILTROS_TAXA:
                    src = (
                        taxa_root
                        / "filtros"
                        / fid
                        / f"{fid}_{dia.isoformat()}.xlsx"
                    )
                    if src.exists() and src.stat().st_mtime > base + 1:
                        precisa = True
                        break
            if not precisa:
                pulados += 1
                continue
        try:
            consolidar_taxa_dia(
                taxa_root=taxa_root, pasta_dest=pasta_dest, dia=dia, log=log
            )
        except TaxaIncompleta as exc:
            incompletos.append({"dia": exc.dia.isoformat(), "filtros": exc.faltando})
            presentes.pop(dia, None)
            continue
        feitos += 1
    return {
        "feitos": feitos,
        "pulados": pulados,
        "removidos": removidos,
        "incompletos": incompletos,
    }


# ---------------------------------------------------------------------------
# Tickets — modelo aba Export: ticket comum e ressarcimento empilhados
# ---------------------------------------------------------------------------


def _indice_por_chave(path: Path) -> tuple[list[str], dict[str, dict[str, object]]]:
    """Retorna (headers_originais, {remessa: {col_original + col_norm: valor}})."""
    if not path.exists():
        return [], {}
    wb, ws = _abrir_ws(path)
    try:
        it = ws.iter_rows(values_only=True)
        try:
            header = next(it)
        except StopIteration:
            return [], {}
        headers = [str(c).strip() if c is not None else "" for c in header]
        hmap = _header_map(header)
        ix_chave = _indice(hmap, CHAVE_CRUZAMENTO)
        if ix_chave is None:
            return headers, {}
        out: dict[str, dict[str, object]] = {}
        for row in it:
            if row is None or ix_chave >= len(row):
                continue
            chave = row[ix_chave]
            if chave is None or str(chave).strip() == "":
                continue
            k = str(chave).strip()
            bag: dict[str, object] = {}
            for i, h in enumerate(headers):
                if not h:
                    continue
                val = _cell(row[i]) if i < len(row) else None
                bag[h] = val
                bag[_norm(h)] = val
            out[k] = bag
        return headers, out
    finally:
        wb.close()


def _pegar(bag: dict[str, object] | None, nome: str):
    if not bag:
        return None
    if nome in bag and bag[nome] not in (None, ""):
        return bag[nome]
    return bag.get(_norm(nome))


def consolidar_tickets_dia(
    *,
    ticket_src: Path,
    ressarc_src: Path,
    pasta_dest: Path,
    dia: date,
    log: LogFn | None = None,
) -> Path:
    """Empilha ticket comum e ressarcimento no modelo da aba Export.

    16 colunas fixas. Cada fonte vira suas próprias linhas, com Relatório
    ``Ticket comum`` ou ``Ticket ressarcimento``.
    """
    import pandas as pd

    log = log or _noop
    t0 = datetime.now()
    df_t = _ler_df_xlsx(ticket_src) if ticket_src.exists() else pd.DataFrame()
    df_r = _ler_df_xlsx(ressarc_src) if ressarc_src.exists() else pd.DataFrame()
    colunas = list(COLUNAS_TICKETS_DESTINO)
    for rotulo, df in (("ticket comum", df_t), ("ressarcimento", df_r)):
        if df is None or df.empty:
            continue
        _log_mudanca_colunas(
            log,
            f"Ticket_e_Ressarcimento | {dia.isoformat()} {rotulo}",
            [str(c) for c in df.columns],
            colunas,
            ignorar=["Relatório"],
        )

    def _quadro(df: pd.DataFrame, rotulo: str) -> pd.DataFrame:
        if df is None or df.empty:
            return pd.DataFrame(columns=colunas)
        mapa = {_norm(str(c)): c for c in df.columns}
        n = len(df)
        out: dict[str, object] = {}
        for col in colunas:
            if _norm(col) == "relatório":
                out[col] = [rotulo] * n
                continue
            src = mapa.get(_norm(col))
            out[col] = df[src] if src is not None else pd.Series([None] * n, index=df.index)
        return pd.DataFrame(out)

    partes = [
        _quadro(df_t, "Ticket comum"),
        _quadro(df_r, "Ticket ressarcimento"),
    ]
    partes = [p for p in partes if not p.empty]
    final = (
        pd.concat(partes, ignore_index=True)
        if partes
        else pd.DataFrame(columns=colunas)
    )

    dest = pasta_dest / nome_arquivo_dia("Ticket_e_Ressarcimento", dia)
    _gravar_tickets_xlsx(dest, final, log=log)
    dt = (datetime.now() - t0).total_seconds()
    log(
        "acao",
        "ok",
        f"Ticket_e_Ressarcimento | {dia.isoformat()} → {dest.name} "
        f"({len(final)} linhas, {len(final.columns)} cols, {dt:.1f}s)",
    )
    return dest


def consolidar_tickets_mes(
    *,
    ticket_dir: Path,
    ressarc_dir: Path,
    pasta_dest: Path,
    dias: list[date],
    backup_dir: Path,
    log: LogFn | None = None,
    limpar_fora: bool = True,
) -> dict:
    log = log or _noop
    presentes = _dias_presentes_sharepoint(pasta_dest)
    necessarios = set(dias)
    feitos = pulados = removidos = 0

    if limpar_fora:
        for dia, _arq in list(presentes.items()):
            if dia not in necessarios:
                removidos += _remover_dia_padrao(pasta_dest, dia, backup_dir, log)

    def _schema_ok(path: Path, t_src: Path, r_src: Path) -> bool:
        """True se a aba é Export, as 16 colunas batem e os IDs estão em texto."""
        del t_src, r_src
        have = [_norm(h) for h in _ler_cabecalhos_xlsx(path)]
        if have != [_norm(c) for c in COLUNAS_TICKETS_DESTINO]:
            return False
        wb = load_workbook(path, read_only=True)
        try:
            if not wb.sheetnames or wb.sheetnames[0] != "Export":
                return False
            ws = wb[wb.sheetnames[0]]
            linhas = ws.iter_rows(min_row=1, max_row=2, values_only=False)
            header = next(linhas, None)
            data = next(linhas, None)
            if header is None or data is None:
                return True
            idx = {
                _norm(str(c.value)): i
                for i, c in enumerate(header)
                if c.value is not None
            }
            for nome in ("Número do ticket", "Número da Remessa", "Encomenda No."):
                i = idx.get(_norm(nome))
                if i is None or i >= len(data):
                    return False
                cel = data[i]
                if cel.value is None or cel.value == "":
                    continue
                if cel.data_type != "s" or not isinstance(cel.value, str):
                    return False
            for nome in ("data de registro", "Data de processamento de retorno"):
                i = idx.get(_norm(nome))
                if i is None or i >= len(data):
                    return False
                cel = data[i]
                if cel.value is None or cel.value == "":
                    continue
                fmt = (cel.number_format or "").replace("\\", "").lower()
                if cel.data_type != "d" or "mm-dd-yy" not in fmt:
                    return False
            return True
        finally:
            wb.close()

    presentes = _dias_presentes_sharepoint(pasta_dest)
    for dia in dias:
        t_src = ticket_dir / f"digitacao_{dia.isoformat()}.xlsx"
        r_src = ressarc_dir / f"data_registro_{dia.isoformat()}.xlsx"
        if not t_src.exists() and not r_src.exists():
            log("acao", "running", f"tickets | {dia}: sem origem — pulando")
            pulados += 1
            continue
        finais = finais_do_dia(pasta_dest, "Ticket_e_Ressarcimento", dia)
        if finais and all(_schema_ok(arq, t_src, r_src) for arq in finais):
            mtimes = []
            if t_src.exists():
                mtimes.append(t_src.stat().st_mtime)
            if r_src.exists():
                mtimes.append(r_src.stat().st_mtime)
            base = min(arq.stat().st_mtime for arq in finais)
            if mtimes and max(mtimes) <= base + 1:
                pulados += 1
                continue
        consolidar_tickets_dia(
            ticket_src=t_src,
            ressarc_src=r_src,
            pasta_dest=pasta_dest,
            dia=dia,
            log=log,
        )
        feitos += 1
    return {"feitos": feitos, "pulados": pulados, "removidos": removidos}


def rodar_consolidacao(
    *,
    sla_root: Path,
    agora: datetime | None = None,
    max_dias: int = 0,
    dias_alvo: list[date] | None = None,
    limpar_fora: bool = True,
    log: LogFn | None = None,
) -> dict:
    """Gera/atualiza a pasta Sharepoint SLA Clientes (janela 1 mês)."""
    log = log or _noop
    agora = agora or datetime.now()
    inicio, fim, dias = janela_um_mes(agora)
    if dias_alvo is not None:
        dias = sorted(dias_alvo)
        limpar_fora = False
        log(
            "plano",
            "ok",
            "Atualização até "
            f"{fim.strftime('%d/%m')}: "
            + (
                ", ".join(d.strftime("%d/%m") for d in dias)
                if dias
                else "pastas já em dia"
            ),
        )
    elif max_dias > 0:
        dias = sorted(dias, reverse=True)[:max_dias]
        dias = sorted(dias)
        log("plano", "ok", f"DEV: max_dias={max_dias} → {len(dias)} dia(s)")

    root = sla_root / "Sharepoint SLA Clientes"
    backup = root / "_backup"
    pastas = {
        "pacote_problematico": root / "pacote_problematico",
        "conclusao_sistema": root / "conclusao_sistema",
        "taxa_cumprimento_prazo": root / "taxa_cumprimento_prazo",
        "Ticket_e_Ressarcimento": root / "Ticket_e_Ressarcimento",
    }
    for p in pastas.values():
        p.mkdir(parents=True, exist_ok=True)

    log(
        "plano",
        "ok",
        f"Janela SharePoint 1 mês: {inicio.isoformat()} → {fim.isoformat()} "
        f"({len(dias)} dias) → {root}",
    )
    log(
        "plano",
        "ok",
        "Pastas: pacote_problematico | conclusao_sistema | "
        "taxa_cumprimento_prazo | Ticket_e_Ressarcimento",
    )

    log("filtro", "running", "1/4 pacote_problematico")
    r_pacote = consolidar_copia_diaria(
        origem_filtro_dir=sla_root
        / "pacote_problematico"
        / "filtros"
        / "entrega_nivel_i",
        filtro_id="entrega_nivel_i",
        pasta_dest=pastas["pacote_problematico"],
        prefixo="pacote_problematico",
        dias=dias,
        backup_dir=backup / "pacote_problematico",
        log=log,
        limpar_fora=limpar_fora,
    )
    log("filtro", "running", "2/4 conclusao_sistema")
    r_conc = consolidar_copia_diaria(
        origem_filtro_dir=sla_root
        / "conclusao_sistema"
        / "filtros"
        / "data_finalizacao",
        filtro_id="data_finalizacao",
        pasta_dest=pastas["conclusao_sistema"],
        prefixo="conclusao_sistema",
        dias=dias,
        backup_dir=backup / "conclusao_sistema",
        log=log,
        limpar_fora=limpar_fora,
    )
    log("filtro", "running", "3/4 taxa_cumprimento_prazo (1 arquivo = 8 filtros)")
    r_taxa = consolidar_taxa_mes(
        taxa_root=sla_root / "taxa_cumprimento_prazo",
        pasta_dest=pastas["taxa_cumprimento_prazo"],
        dias=dias,
        backup_dir=backup / "taxa_cumprimento_prazo",
        log=log,
        limpar_fora=limpar_fora,
    )
    log("filtro", "running", "4/4 Ticket_e_Ressarcimento (modelo Export)")
    r_tick = consolidar_tickets_mes(
        ticket_dir=sla_root / "ticket_comum" / "filtros" / "digitacao",
        ressarc_dir=sla_root / "ressarcimento_matriz" / "filtros" / "data_registro",
        pasta_dest=pastas["Ticket_e_Ressarcimento"],
        dias=dias,
        backup_dir=backup / "Ticket_e_Ressarcimento",
        log=log,
        limpar_fora=limpar_fora,
    )

    return {
        "root": str(root),
        "janela": {"inicio": inicio.isoformat(), "fim_d1": fim.isoformat()},
        "dias": [d.isoformat() for d in dias],
        "pacote_problematico": r_pacote,
        "conclusao_sistema": r_conc,
        "taxa_cumprimento_prazo": r_taxa,
        "Ticket_e_Ressarcimento": r_tick,
    }
