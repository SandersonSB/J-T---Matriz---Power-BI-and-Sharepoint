"""Organização em disco: 3 meses (d-1), pasta por filtro, backup.

Estrutura:
  data/sla_clientes/taxa_cumprimento_prazo/
    filtros/<filtro_id>/<filtro_id>_YYYY-MM-DD.xlsx
    backup_sla_clientes/<filtro_id>/<filtro_id>_YYYY-MM-DD.xlsx
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from dateutil.relativedelta import relativedelta

from src.reports.sla_clientes.filtros import FILTROS_SLA, FiltroSla


_NOME_RE = re.compile(
    r"^(?P<filtro>.+)_(?P<data>\d{4}-\d{2}-\d{2})\.(?P<ext>\w+)$",
    re.IGNORECASE,
)

# Extensões que contam como “dia já resolvido” (não baixar de novo)
_EXT_PRESENTES = {"xlsx", "xls", "csv", "sem_dados"}


class OrigemFiltroErro(RuntimeError):
    """O xlsx não é do filtro que acabou de ser exportado.

    Não pode cair no fallback do openpyxl: a planilha do JMS declara
    dimensão A1 e o openpyxl só enxerga a coluna Data.
    """


_FILTROS_POR_ID = {f.id: f for f in FILTROS_SLA}
_COLUNA_ORIGEM = "Nome da origem do pedido"
_COLUNA_CLIENTE = "Código do cliente"


def _filtro_taxa(filtro_id: str | None) -> FiltroSla | None:
    if not filtro_id:
        return None
    return _FILTROS_POR_ID.get(filtro_id)


def _texto_celula(valor: object) -> str:
    if valor is None:
        return ""
    return " ".join(str(valor).casefold().split())


def _origem_excluida_jt(filtro: FiltroSla, origem: str) -> bool:
    if not origem:
        return False
    exatos = {_texto_celula(x) for x in (filtro.origem_todos_menos or ())}
    if origem in exatos:
        return True
    for pedaco in filtro.origem_excluir_contem:
        chave = _texto_celula(pedaco)
        if chave and chave in origem:
            return True
    return False


def _linha_do_filtro(filtro: FiltroSla, origem: str, cliente: str) -> bool:
    """True se esta linha pode pertencer ao filtro. Célula vazia não condena."""
    o = _texto_celula(origem)
    c = _texto_celula(cliente)
    if filtro.origem_vazia and filtro.cliente_codigo:
        if not c:
            return True
        return c == _texto_celula(filtro.cliente_codigo)
    if filtro.origem_todos_menos is not None:
        return not _origem_excluida_jt(filtro, o)
    if not o:
        return True
    esperadas = {_texto_celula(x) for x in (filtro.origens or ())}
    if o not in esperadas:
        return False
    # Mercado e Mercado D2D saem os dois com origem MERCADO.
    # O D2D é o cliente J0086031854. Essas linhas saem do arquivo do
    # Mercado antes da gravação. Se ainda aparecer uma, o arquivo é do outro filtro.
    if filtro.id == "mercado":
        d2d = _FILTROS_POR_ID.get("mercado_d2d")
        if d2d and d2d.cliente_codigo and c == _texto_celula(d2d.cliente_codigo):
            return False
    return True


def _colunas_do_filtro(filtro: FiltroSla) -> tuple[bool, bool]:
    """(precisa origem, precisa código do cliente)."""
    if filtro.origem_vazia and filtro.cliente_codigo:
        return False, True
    if filtro.id == "mercado":
        return True, True
    return True, False


def _validar_max_linhas() -> int:
    """Quantas linhas de data checar no xlsx (dia errado falha nas primeiras).

    Default 2000 — arquivos de 30–50MB levavam 4–6 min no scan completo.
    Override: ``SLA_VALIDAR_MAX_LINHAS`` (mín. 50).
    """
    try:
        return max(50, int(os.getenv("SLA_VALIDAR_MAX_LINHAS", "2000") or "2000"))
    except ValueError:
        return 2000


@dataclass(frozen=True)
class JanelaDias:
    """Janela [inicio .. fim] inclusiva; fim = hoje - 1 (d-1)."""

    inicio: date
    fim: date  # d-1

    def dias(self) -> list[date]:
        out: list[date] = []
        cur = self.inicio
        while cur <= self.fim:
            out.append(cur)
            cur += timedelta(days=1)
        return out


def hoje_ref(agora: datetime | None = None) -> date:
    return (agora or datetime.now()).date()


def calcular_janela(agora: datetime | None = None, meses: int = 3) -> JanelaDias:
    """Sempre: fim = d-1; inicio = fim - 3 meses (mesmo dia, relativedelta)."""
    d_hoje = hoje_ref(agora)
    fim = d_hoje - timedelta(days=1)
    inicio = fim - relativedelta(months=meses)
    return JanelaDias(inicio=inicio, fim=fim)


def nome_arquivo(filtro_id: str, dia: date, ext: str = "xlsx") -> str:
    return f"{filtro_id}_{dia.isoformat()}.{ext.lstrip('.')}"


class ArmazenamentoSla:
    """Controla pastas principais + backup e o que falta baixar."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self.filtros_dir = self.root / "filtros"
        self.backup_dir = self.root / "backup_sla_clientes"
        self.staging_dir = self.root / "_staging_downloads"
        self.filtros_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self.staging_dir.mkdir(parents=True, exist_ok=True)

    def pasta_filtro(self, filtro_id: str) -> Path:
        p = self.filtros_dir / filtro_id
        p.mkdir(parents=True, exist_ok=True)
        return p

    def pasta_backup(self, filtro_id: str) -> Path:
        p = self.backup_dir / filtro_id
        p.mkdir(parents=True, exist_ok=True)
        return p

    def caminho_dia(self, filtro_id: str, dia: date, ext: str = "xlsx") -> Path:
        return self.pasta_filtro(filtro_id) / nome_arquivo(filtro_id, dia, ext)

    def dias_presentes(self, filtro_id: str) -> dict[date, Path]:
        pasta = self.pasta_filtro(filtro_id)
        achados: dict[date, Path] = {}
        for arq in pasta.iterdir():
            if not arq.is_file():
                continue
            m = _NOME_RE.match(arq.name)
            if not m:
                continue
            if m.group("filtro").lower() != filtro_id.lower():
                continue
            ext = (m.group("ext") or "").lower()
            if ext not in _EXT_PRESENTES:
                continue
            try:
                dia = date.fromisoformat(m.group("data"))
            except ValueError:
                continue
            # Prefere xlsx real sobre marcador .sem_dados
            if dia in achados and ext == "sem_dados":
                continue
            achados[dia] = arq
        return achados

    def dias_faltando_janela(
        self,
        filtro_id: str,
        *,
        agora: datetime | None = None,
        meses: int = 3,
    ) -> list[date]:
        """Dias da janela 3 meses (d-1) que ainda não estão na pasta do filtro."""
        janela = calcular_janela(agora=agora, meses=meses)
        presentes = set(self.dias_presentes(filtro_id))
        return sorted(set(janela.dias()) - presentes)

    def plano_inteligente(
        self,
        *,
        agora: datetime | None = None,
        filtros: tuple[FiltroSla, ...] = FILTROS_SLA,
        meses: int = 3,
    ) -> dict:
        """Calcula faltantes e expirados para cada filtro."""
        janela = calcular_janela(agora=agora, meses=meses)
        necessarios = set(janela.dias())
        plano: dict[str, dict] = {}
        for f in filtros:
            presentes = self.dias_presentes(f.id)
            set_presentes = set(presentes)
            faltando = sorted(necessarios - set_presentes)
            expirados = sorted(set_presentes - necessarios)
            plano[f.id] = {
                "nome_log": f.nome_log,
                "faltando": [d.isoformat() for d in faltando],
                "expirados": [d.isoformat() for d in expirados],
                "presentes": sorted(d.isoformat() for d in set_presentes),
                "qtd_faltando": len(faltando),
                "qtd_expirados": len(expirados),
            }
        return {
            "janela": {
                "inicio": janela.inicio.isoformat(),
                "fim_d1": janela.fim.isoformat(),
                "dias": len(necessarios),
            },
            "filtros": plano,
        }

    def aplicar_backup_expirados(
        self,
        *,
        agora: datetime | None = None,
        filtros: tuple[FiltroSla, ...] = FILTROS_SLA,
        meses: int = 3,
    ) -> list[dict]:
        """Move dias fora da janela de 3 meses para backup_sla_clientes/."""
        janela = calcular_janela(agora=agora, meses=meses)
        necessarios = set(janela.dias())
        movidos: list[dict] = []
        for f in filtros:
            presentes = self.dias_presentes(f.id)
            for dia, caminho in presentes.items():
                if dia in necessarios:
                    continue
                dest = self.pasta_backup(f.id) / caminho.name
                if dest.exists():
                    dest.unlink()
                shutil.move(str(caminho), str(dest))
                movidos.append(
                    {
                        "filtro": f.id,
                        "dia": dia.isoformat(),
                        "de": str(caminho),
                        "para": str(dest),
                    }
                )
        return movidos

    def excluir_cliente_d2d(self, arquivo: Path) -> int:
        """Tira do xlsx do Mercado as linhas do cliente do Mercado D2D.

        Devolve quantas linhas saíram. Se o arquivo inteiro for esse cliente,
        a exportação é do filtro 7 e não pode virar o dia do Mercado.
        """
        import pandas as pd

        d2d = _FILTROS_POR_ID.get("mercado_d2d")
        codigo = _texto_celula(d2d.cliente_codigo) if d2d and d2d.cliente_codigo else ""
        if not codigo:
            return 0
        caminho = Path(arquivo)
        livro = pd.ExcelFile(caminho, engine="calamine")
        try:
            aba = livro.sheet_names[0] if livro.sheet_names else "Sheet1"
            quadro = pd.read_excel(livro, sheet_name=aba)
        finally:
            livro.close()
        coluna = next(
            (
                nome
                for nome in quadro.columns
                if self._header_casa(nome, _COLUNA_CLIENTE)
            ),
            None,
        )
        if coluna is None:
            return 0

        def _e_d2d(valor: object) -> bool:
            if valor is None:
                return False
            try:
                if pd.isna(valor):
                    return False
            except (TypeError, ValueError):
                pass
            return _texto_celula(valor) == codigo

        mascara = quadro[coluna].map(_e_d2d)
        tiradas = int(mascara.sum())
        if tiradas == 0:
            return 0
        resto = quadro.loc[~mascara]
        if resto.empty:
            raise OrigemFiltroErro(
                f"FILTRO 6 – MERCADO não confere no arquivo {caminho.name}: "
                f"as {tiradas} linhas são do cliente {d2d.cliente_codigo}. "
                "A Central não separa o filtro; esta exportação é de outro."
            )
        tmp = caminho.with_name(caminho.stem + ".sem_d2d.xlsx")
        try:
            resto.to_excel(tmp, index=False, sheet_name=str(aba)[:31] or "Sheet1")
            tmp.replace(caminho)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        return tiradas

    def registrar_download(
        self,
        filtro_id: str,
        dia: date,
        arquivo_baixado: Path,
        *,
        coluna: str = "Data",
    ) -> Path:
        """Renomeia padrão, valida coluna de data == dia, e guarda na pasta do filtro."""
        arquivo_baixado = Path(arquivo_baixado)
        # outExcel do JMS às vezes grava .xls mas o conteúdo é OOXML (PK/xlsx)
        ext = (arquivo_baixado.suffix.lstrip(".") or "xlsx").lower()
        try:
            magia = arquivo_baixado.read_bytes()[:4]
        except Exception:  # noqa: BLE001
            magia = b""
        if magia.startswith(b"PK"):
            ext = "xlsx"
            if arquivo_baixado.suffix.lower() != ".xlsx":
                corrigido = arquivo_baixado.with_suffix(".xlsx")
                if corrigido.exists():
                    corrigido.unlink()
                arquivo_baixado = arquivo_baixado.rename(corrigido)
        destino = self.caminho_dia(filtro_id, dia, ext=ext)
        destino.parent.mkdir(parents=True, exist_ok=True)
        if destino.exists():
            destino.unlink()
        # remove marcador sem_dados / sidecar de vazio se existirem
        marcador = self.caminho_dia(filtro_id, dia, ext="sem_dados")
        if marcador.exists():
            marcador.unlink()
        vazio_txt = Path(str(destino) + ".vazio.txt")
        if vazio_txt.exists():
            vazio_txt.unlink()
        # remove sidecar data_ok antigo
        try:
            self._marcador_data_ok(destino).unlink(missing_ok=True)
        except Exception:  # noqa: BLE001
            pass
        shutil.move(str(arquivo_baixado), str(destino))
        try:
            self.validar_coluna_data(
                destino, dia, coluna=coluna, filtro_id=filtro_id
            )
        except Exception:
            # arquivo errado não pode ficar com o nome do dia
            try:
                destino.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            try:
                self._marcador_data_ok(destino).unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            raise
        return destino

    # Cabeçalhos do export Detalhes (AgingReport) — xlsx vazio quando a grade não tem linhas
    CABECALHOS_DETALHES: tuple[str, ...] = (
        "Data",
        "Pedido",
        "Número da Remessa",
        "Quantidade de volumes",
        "Regional de Origem",
        "Código da regional de origem",
        "Nome SC Origem",
        "Código SC Origem",
        "Nome da base de origem",
        "Código da base de origem",
        "Estado de Origem",
        "Município de Origem",
        "CEP de origem",
        "目的城市类型",
        "Parâmetro de tempo",
        "Regional de destino",
        "Código da regional de destino",
        "Nome SC Destino",
        "Código SC Destino",
        "Nome da base destino",
        "Código da base de destino",
        "Estado de Destino",
        "Município de Destino",
        "CEP destino",
        "Nome da origem do pedido",
        "Tipo de produto",
        "Nome do cliente",
        "Código do cliente",
        "Horário da confirmação do pedido",
        "Horário de coleta",
        "Horário do pacote chegado da base destino",
        "Horário da entrega",
        "网点到件-签收时间操作耗时",
        "Data prevista de entrega",
        "Shipping time (d)",
        "Plataforma de e-commerce",
        "Prazo da plataforma",
        "Prazo extra",
        "Entrega no prazo?",
        "Primeiro Bipe",
        "Tentativa de entrega no prazo?",
        "Horário da primeira saída para entrega",
        "Motivo de insucesso na primeira saída para entrega",
        "Horário da segunda saída para entrega",
        "Motivo de insucesso na segunda saída para entrega",
        "Horário da terceira saída para entrega",
        "Motivo de insucesso na terceira saída para entrega",
    )

    def registrar_sem_dados(self, filtro_id: str, dia: date, motivo: str = "") -> Path:
        """Grade vazia: grava xlsx só com cabeçalhos (mesmo nome do dia) + .data_ok.

        Assim o dia conta como resolvido na janela e a verificação não fica em loop.
        """
        import openpyxl

        destino = self.caminho_dia(filtro_id, dia, ext="xlsx")
        destino.parent.mkdir(parents=True, exist_ok=True)
        if destino.exists():
            destino.unlink()
        # remove marcador antigo .sem_dados se houver
        antigo = self.caminho_dia(filtro_id, dia, ext="sem_dados")
        if antigo.exists():
            antigo.unlink()

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "sheet0"
        for col, nome in enumerate(self.CABECALHOS_DETALHES, start=1):
            ws.cell(1, col, nome)
        wb.save(destino)
        wb.close()

        # Cache de validação: 0 linhas de Data = ok (arquivo propositalmente vazio)
        self._escrever_marcador_data_ok(destino, dia, linhas=0)
        # Sidecar legível do motivo
        Path(str(destino) + ".vazio.txt").write_text(
            f"sem_dados\ndia={dia.isoformat()}\nmotivo={motivo or 'grid_vazia'}\n"
            "arquivo=xlsx_somente_cabecalhos\n",
            encoding="utf-8",
        )
        return destino

    @staticmethod
    def validar_arquivo_baixado(arquivo: Path, *, min_bytes: int = 64) -> None:
        """Garante que o download não é vazio/corrompido (xlsx = zip)."""
        import zipfile

        path = Path(arquivo)
        if not path.is_file():
            raise RuntimeError(f"Arquivo baixado inexistente: {path}")
        size = path.stat().st_size
        if size < min_bytes:
            raise RuntimeError(f"Arquivo baixado muito pequeno ({size} bytes): {path}")
        # HTML de erro Azure (502) às vezes “baixa” no lugar do xlsx
        try:
            cabeca = path.read_bytes()[:4000].lower()
        except Exception:  # noqa: BLE001
            cabeca = b""
        if (
            b"502 bad gateway" in cabeca
            or b"microsoft-azure-application-gateway" in cabeca
            or (b"<html" in cabeca and b"bad gateway" in cabeca)
        ):
            raise RuntimeError(f"Download 502 Bad Gateway (HTML no lugar do xlsx): {path}")
        suf = path.suffix.lower()
        if suf in {".xlsx", ".xlsm"}:
            if not zipfile.is_zipfile(path):
                raise RuntimeError(f"XLSX inválido (não é zip): {path}")
            with zipfile.ZipFile(path, "r") as zf:
                nomes = zf.namelist()
                if not any(n.startswith("xl/") for n in nomes):
                    raise RuntimeError(f"XLSX sem pasta xl/: {path}")

    @staticmethod
    def _parse_celula_data(valor: object) -> date | None:
        """Converte célula da coluna Data para date (ignora vazio)."""
        if valor is None or valor == "":
            return None
        if isinstance(valor, datetime):
            return valor.date()
        if isinstance(valor, date):
            return valor
        if isinstance(valor, (int, float)):
            # Serial Excel (dias desde 1899-12-30)
            try:
                from openpyxl.utils.datetime import from_excel

                dt = from_excel(valor)
                return dt.date() if isinstance(dt, datetime) else dt
            except Exception:  # noqa: BLE001
                return None
        texto = str(valor).strip()
        if not texto:
            return None
        for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(texto[:19], fmt).date()
            except ValueError:
                continue
        try:
            return date.fromisoformat(texto[:10])
        except ValueError:
            return None

    @staticmethod
    def _marcador_data_ok(arquivo: Path) -> Path:
        return Path(str(arquivo) + ".data_ok")

    @staticmethod
    def _norm_header(texto: str | None) -> str:
        if not texto:
            return ""
        t = str(texto).casefold().strip()
        for a, b in (
            ("á", "a"),
            ("à", "a"),
            ("â", "a"),
            ("ã", "a"),
            ("é", "e"),
            ("ê", "e"),
            ("í", "i"),
            ("ó", "o"),
            ("ô", "o"),
            ("õ", "o"),
            ("ú", "u"),
            ("ç", "c"),
        ):
            t = t.replace(a, b)
        return " ".join(t.split())

    @classmethod
    def _escrever_marcador_data_ok(
        cls,
        arquivo: Path,
        dia: date,
        *,
        linhas: int,
        coluna: str = "Data",
        filtro_id: str | None = None,
    ) -> None:
        path = Path(arquivo)
        st = path.stat()
        marc = cls._marcador_data_ok(path)
        texto = (
            f"dia={dia.isoformat()}\n"
            f"coluna={coluna}\n"
            f"size={st.st_size}\n"
            f"mtime_ns={st.st_mtime_ns}\n"
            f"linhas={linhas}\n"
        )
        filtro = _filtro_taxa(filtro_id)
        if filtro is not None:
            texto += f"origem=ok\nfiltro={filtro.id}\n"
        marc.write_text(texto, encoding="utf-8")

    @classmethod
    def _ler_marcador_data_ok(
        cls,
        arquivo: Path,
        dia: date,
        *,
        coluna: str = "Data",
        filtro_id: str | None = None,
    ) -> dict | None:
        """Retorna info do cache se o xlsx não mudou e o dia/coluna batem; senão None."""
        path = Path(arquivo)
        marc = cls._marcador_data_ok(path)
        if not marc.is_file() or not path.is_file():
            return None
        try:
            meta = dict(
                linha.strip().split("=", 1)
                for linha in marc.read_text(encoding="utf-8").splitlines()
                if "=" in linha
            )
            st = path.stat()
            if meta.get("dia") != dia.isoformat():
                return None
            # Marcadores antigos sem coluna= valem só para "Data"
            col_meta = meta.get("coluna") or "Data"
            if cls._norm_header(col_meta) != cls._norm_header(coluna):
                return None
            filtro = _filtro_taxa(filtro_id)
            if filtro is not None and (
                meta.get("origem") != "ok" or meta.get("filtro") != filtro.id
            ):
                return None
            if meta.get("size") != str(st.st_size):
                return None
            if meta.get("mtime_ns") != str(st.st_mtime_ns):
                return None
            return {
                "ok": True,
                "linhas": int(meta.get("linhas") or 0),
                "dia": dia.isoformat(),
                "coluna": col_meta,
                "cache": True,
            }
        except Exception:  # noqa: BLE001
            return None

    @classmethod
    def _header_casa(cls, texto: object, coluna: str) -> bool:
        h = cls._norm_header(str(texto) if texto is not None else "")
        alvo = cls._norm_header(coluna)
        if not h or not alvo:
            return False
        return h == alvo or h.startswith(alvo) or alvo in h

    @classmethod
    def _validar_coluna_data_xml(
        cls,
        path: Path,
        dia_esperado: date,
        *,
        coluna: str = "Data",
        filtro_id: str | None = None,
    ) -> dict:
        """Validação rápida: stream do XML (para cedo; não lê o xlsx inteiro)."""
        import re
        import zipfile
        from xml.etree import ElementTree as ET

        ns_uri = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        ns = {"a": ns_uri}
        tag_row = f"{{{ns_uri}}}row"
        tag_c = f"{{{ns_uri}}}c"
        tag_v = f"{{{ns_uri}}}v"
        tag_t = f"{{{ns_uri}}}t"
        max_linhas = _validar_max_linhas()

        def col_idx(cell_ref: str) -> int:
            m = re.match(r"([A-Z]+)", cell_ref.upper())
            if not m:
                return -1
            n = 0
            for ch in m.group(1):
                n = n * 26 + (ord(ch) - 64)
            return n - 1

        def cell_valor(c, shared: list[str]) -> object | None:
            """Lê shared string, inlineStr (<is><t>) ou número."""
            tipo = (c.get("t") or "").lower()
            if tipo == "inlinestr":
                texts = [t.text or "" for t in c.iter(tag_t)]
                joined = "".join(texts).strip()
                return joined or None
            v_el = c.find(tag_v)
            if v_el is None or v_el.text is None:
                # fallback: qualquer <t> na célula
                texts = [t.text or "" for t in c.iter(tag_t)]
                joined = "".join(texts).strip()
                return joined or None
            raw = v_el.text
            if tipo == "s":
                try:
                    return shared[int(raw)]
                except Exception:  # noqa: BLE001
                    return raw
            try:
                return float(raw)
            except ValueError:
                return raw

        with zipfile.ZipFile(path, "r") as zf:
            sheets = sorted(
                n for n in zf.namelist() if n.startswith("xl/worksheets/sheet")
            )
            if not sheets:
                raise RuntimeError(f"Sem worksheet em {path.name}")
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                # sharedStrings deste export costuma ser minúsculo; ok carregar
                info = zf.getinfo("xl/sharedStrings.xml")
                if info.file_size < 5_000_000:
                    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                    for si in root.findall("a:si", ns):
                        texts = [t.text or "" for t in si.findall(".//a:t", ns)]
                        shared.append("".join(texts))

            filtro = _filtro_taxa(filtro_id)
            precisa_origem, precisa_cliente = (
                _colunas_do_filtro(filtro) if filtro is not None else (False, False)
            )
            data_col: int | None = None
            origem_col: int | None = None
            cliente_col: int | None = None
            linhas = 0
            datas_ok = 0
            estranhas: dict[str, int] = {}
            origens_vistas = 0
            clientes_vistos = 0
            origem_ruim = ""
            alvo_h = cls._norm_header(coluna)
            parado = False

            with zf.open(sheets[0]) as fp:
                for _event, elem in ET.iterparse(fp, events=("end",)):
                    if elem.tag != tag_row:
                        continue
                    rnum = elem.get("r")
                    cells = list(elem.findall(tag_c))
                    if data_col is None:
                        for c in cells:
                            ref = c.get("r") or ""
                            ci = col_idx(ref) if ref else -1
                            texto = cell_valor(c, shared)
                            if texto is None:
                                continue
                            if data_col is None and cls._header_casa(texto, coluna):
                                data_col = ci if ci >= 0 else 0
                            if precisa_origem and cls._header_casa(texto, _COLUNA_ORIGEM):
                                origem_col = ci
                            if precisa_cliente and cls._header_casa(texto, _COLUNA_CLIENTE):
                                cliente_col = ci
                        if data_col is None and (
                            rnum == "1" or rnum is None
                        ):
                            if cls._norm_header(coluna) == "data":
                                data_col = 0
                            else:
                                elem.clear()
                                raise RuntimeError(
                                    f"Coluna {coluna!r} não encontrada em {path.name}"
                                )
                        if data_col is not None and filtro is not None:
                            if precisa_origem and origem_col is None:
                                elem.clear()
                                raise OrigemFiltroErro(
                                    f"Coluna {_COLUNA_ORIGEM!r} não encontrada em {path.name}"
                                )
                            if precisa_cliente and cliente_col is None:
                                elem.clear()
                                raise OrigemFiltroErro(
                                    f"Coluna {_COLUNA_CLIENTE!r} não encontrada em {path.name}"
                                )
                        elem.clear()
                        continue

                    if rnum == "1":
                        elem.clear()
                        continue

                    valor_data = None
                    valor_origem = ""
                    valor_cliente = ""
                    for c in cells:
                        ref = c.get("r") or ""
                        ci = col_idx(ref) if ref else -1
                        if ci != data_col and ci != origem_col and ci != cliente_col:
                            continue
                        valor = cell_valor(c, shared)
                        if ci == data_col:
                            valor_data = valor
                        elif ci == origem_col and valor is not None:
                            valor_origem = str(valor)
                        elif ci == cliente_col and valor is not None:
                            valor_cliente = str(valor)
                    if valor_data is None:
                        elem.clear()
                        continue
                    if (
                        isinstance(valor_data, str)
                        and cls._norm_header(valor_data) == alvo_h
                    ):
                        elem.clear()
                        continue
                    d = cls._parse_celula_data(valor_data)
                    if d is None:
                        elem.clear()
                        continue
                    linhas += 1
                    if valor_origem.strip():
                        origens_vistas += 1
                    if valor_cliente.strip():
                        clientes_vistos += 1
                    if filtro is not None and not _linha_do_filtro(
                        filtro, valor_origem, valor_cliente
                    ):
                        origem_ruim = (
                            f"origem={valor_origem.strip() or '-'} "
                            f"cliente={valor_cliente.strip() or '-'}"
                        )
                        parado = True
                    if d == dia_esperado:
                        datas_ok += 1
                    else:
                        chave = d.isoformat()
                        estranhas[chave] = estranhas.get(chave, 0) + 1
                        if sum(estranhas.values()) >= 3:
                            parado = True
                    if linhas >= max_linhas:
                        parado = True
                    elem.clear()
                    if parado:
                        break

        if data_col is None:
            raise RuntimeError(f"Coluna {coluna!r} não encontrada em {path.name}")

        if linhas == 0:
            return {
                "ok": True,
                "linhas": 0,
                "dia": dia_esperado.isoformat(),
                "coluna": coluna,
                "aviso": "sem_linhas_com_data",
                "via": "xml",
            }
        if filtro is not None and origem_ruim:
            raise OrigemFiltroErro(
                f"{filtro.nome_log} não confere no arquivo {path.name}: "
                f"visto {origem_ruim!r}. "
                "A Central não separa o filtro; esta exportação é de outro."
            )
        if estranhas:
            amostra = sorted(estranhas.items(), key=lambda x: -x[1])[:8]
            raise RuntimeError(
                f"Coluna {coluna!r} != nome do arquivo ({dia_esperado.isoformat()}): "
                f"{datas_ok}/{linhas} ok; outras={amostra} arquivo={path.name}"
            )
        if filtro is not None:
            if precisa_origem and origens_vistas == 0:
                raise OrigemFiltroErro(
                    f"{filtro.nome_log}: coluna {_COLUNA_ORIGEM!r} sem valor em {path.name}"
                )
            if precisa_cliente and clientes_vistos == 0:
                raise OrigemFiltroErro(
                    f"{filtro.nome_log}: coluna {_COLUNA_CLIENTE!r} sem valor em {path.name}"
                )
        return {
            "ok": True,
            "linhas": linhas,
            "dia": dia_esperado.isoformat(),
            "coluna": coluna,
            "outras": 0,
            "via": "xml",
            "amostra_max": max_linhas,
        }

    @classmethod
    def validar_coluna_data(
        cls,
        arquivo: Path,
        dia_esperado: date,
        *,
        forcar: bool = False,
        coluna: str = "Data",
        filtro_id: str | None = None,
    ) -> dict:
        """Garante que a coluna ``coluna`` do xlsx só contém ``dia_esperado``.

        Default ``coluna='Data'`` (Aging). Pacote problemático usa
        ``coluna='data de registro'``. Nos 8 filtros da taxa, ``filtro_id``
        também confere a origem do pedido (e o cliente, no Mercado D2D).
        """
        path = Path(arquivo)
        suf = path.suffix.lower()
        # .xls “falso” (OOXML) → trata como xlsx; .xls legado → falha (não pular)
        if suf not in {".xlsx", ".xlsm"}:
            if suf == ".xls" and zipfile.is_zipfile(path):
                novo = path.with_suffix(".xlsx")
                if novo.exists():
                    novo.unlink()
                path = path.rename(novo)
                suf = ".xlsx"
            else:
                raise RuntimeError(
                    f"Arquivo {path.name} não é xlsx validável "
                    f"(ext={suf}); validação não pode ser pulada"
                )

        if not forcar:
            cached = cls._ler_marcador_data_ok(
                path, dia_esperado, coluna=coluna, filtro_id=filtro_id
            )
            if cached:
                return cached

        try:
            info = cls._validar_coluna_data_xml(
                path, dia_esperado, coluna=coluna, filtro_id=filtro_id
            )
        except OrigemFiltroErro:
            raise
        except Exception as exc_xml:  # noqa: BLE001
            import warnings

            import openpyxl

            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                wb = openpyxl.load_workbook(path, data_only=True)
            try:
                ws = wb.active
                headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
                idx = next(
                    (
                        i
                        for i, h in enumerate(headers)
                        if cls._header_casa(h, coluna)
                    ),
                    None,
                )
                if idx is None:
                    raise RuntimeError(
                        f"Coluna {coluna!r} não encontrada em {path.name} "
                        f"(xml: {exc_xml}); headers={headers[:12]!r}"
                    )
                col = idx + 1
                linhas = 0
                datas_ok = 0
                estranhas: dict[str, int] = {}
                max_linhas = _validar_max_linhas()
                for row in ws.iter_rows(
                    min_row=2, min_col=col, max_col=col, values_only=True
                ):
                    d = cls._parse_celula_data(row[0] if row else None)
                    if d is None:
                        continue
                    linhas += 1
                    if d == dia_esperado:
                        datas_ok += 1
                    else:
                        chave = d.isoformat()
                        estranhas[chave] = estranhas.get(chave, 0) + 1
                        if sum(estranhas.values()) >= 3:
                            break
                    if linhas >= max_linhas:
                        break
            finally:
                wb.close()
            if linhas == 0:
                info = {
                    "ok": True,
                    "linhas": 0,
                    "dia": dia_esperado.isoformat(),
                    "coluna": coluna,
                    "aviso": "sem_linhas_com_data",
                    "via": "openpyxl",
                }
            elif estranhas:
                amostra = sorted(estranhas.items(), key=lambda x: -x[1])[:8]
                raise RuntimeError(
                    f"Coluna {coluna!r} != nome do arquivo ({dia_esperado.isoformat()}): "
                    f"{datas_ok}/{linhas} ok; outras={amostra} arquivo={path.name}"
                )
            else:
                info = {
                    "ok": True,
                    "linhas": linhas,
                    "dia": dia_esperado.isoformat(),
                    "coluna": coluna,
                    "outras": 0,
                    "via": "openpyxl",
                    "amostra_max": max_linhas,
                }

        cls._escrever_marcador_data_ok(
            path,
            dia_esperado,
            linhas=int(info.get("linhas") or 0),
            coluna=coluna,
            filtro_id=filtro_id,
        )
        return info

    def auditar_e_remover_data_errada(
        self,
        filtro_id: str,
        *,
        log: Callable[[str, str, str], None] | None = None,
        nome_log: str | None = None,
        coluna: str = "Data",
    ) -> list[dict]:
        """Varre xlsx do filtro; usa cache .data_ok e só relê o que mudou."""
        rotulo = nome_log or filtro_id
        tag = coluna if coluna != "Data" else "Data"
        removidos: list[dict] = []
        presentes = [
            (dia, caminho)
            for dia, caminho in sorted(
                self.dias_presentes(filtro_id).items(), key=lambda x: x[0]
            )
            if caminho.suffix.lower() in {".xlsx", ".xlsm"}
        ]
        total = len(presentes)
        if total == 0:
            if log is not None:
                log(
                    "validacao",
                    "ok",
                    f"[{tag}] {rotulo}: nenhum xlsx no disco para auditar",
                )
            return removidos

        com_cache: list[tuple[date, Path]] = []
        sem_cache: list[tuple[date, Path]] = []
        for dia, caminho in presentes:
            if self._ler_marcador_data_ok(
                caminho, dia, coluna=coluna, filtro_id=filtro_id
            ):
                com_cache.append((dia, caminho))
            else:
                sem_cache.append((dia, caminho))

        if log is not None:
            log(
                "validacao",
                "running",
                f"[{tag}] {rotulo}: {total} arquivo(s) — "
                f"{len(com_cache)} já OK (cache .data_ok), "
                f"{len(sem_cache)} para conferir agora",
            )

        ok_n = len(com_cache)
        if log is not None and com_cache and not sem_cache:
            log(
                "validacao",
                "ok",
                f"[{tag}] {rotulo}: auditoria concluída — todos {ok_n} no cache "
                "(nada para reler)",
            )
            return removidos

        for i, (dia, caminho) in enumerate(sem_cache, start=1):
            if log is not None:
                log(
                    "validacao",
                    "running",
                    f"[{tag}] {rotulo}: lendo {i}/{len(sem_cache)} "
                    f"{caminho.name} …",
                )
            try:
                info = self.validar_coluna_data(
                    caminho, dia, coluna=coluna, filtro_id=filtro_id
                )
                ok_n += 1
                if log is not None:
                    log(
                        "validacao",
                        "ok",
                        f"[{tag}] {rotulo}: {i}/{len(sem_cache)} OK {caminho.name} "
                        f"({info.get('linhas', '?')} linhas, via={info.get('via', '?')})",
                    )
            except Exception as exc:  # noqa: BLE001
                marc = self._marcador_data_ok(caminho)
                try:
                    caminho.unlink(missing_ok=True)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    marc.unlink(missing_ok=True)
                except Exception:  # noqa: BLE001
                    pass
                removidos.append(
                    {
                        "filtro": filtro_id,
                        "dia": dia.isoformat(),
                        "arquivo": str(caminho),
                        "motivo": str(exc),
                    }
                )
                if log is not None:
                    log(
                        "validacao",
                        "error",
                        f"[{tag}] {rotulo}: {i}/{len(sem_cache)} FALHOU "
                        f"{caminho.name} — removido | {str(exc)[:180]}",
                    )

        if log is not None:
            log(
                "validacao",
                "ok" if not removidos else "error",
                f"[Data] {rotulo}: auditoria concluída — "
                f"{ok_n} ok, {len(removidos)} removido(s) "
                f"(lidos agora {len(sem_cache)}, cache {len(com_cache)})",
            )
        return removidos

