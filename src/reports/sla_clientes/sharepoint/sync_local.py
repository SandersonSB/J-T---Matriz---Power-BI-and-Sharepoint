"""Upload via pasta sincronizada do OneDrive/SharePoint (igual lógica da colega).

Copia o d-1 para pastas do OneDrive e **espera a sincronização na nuvem**
antes de liberar o programa (status no log a cada poll).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from src.reports.sla_clientes.armazenamento import calcular_janela
from src.reports.sla_clientes.sharepoint.consolidar import (
    finais_do_dia,
    planilha_zerada,
    problemas_taxa_dia,
)
from src.reports.sla_clientes.sharepoint.destinos import destinos_upload

LogFn = Callable[[str, str, str], None]

_PENDING_RE = re.compile(
    r"sync\s*pend|pending|a enviar|uploading|aguardando|"
    r"em andamento|progresso|não sincroniz|nao sincroniz|out of sync|"
    r"pendente|waiting|sincronizando",
    re.IGNORECASE,
)
_ERROR_RE = re.compile(
    r"erro|error|falha|failed|problem|conflito|conflict",
    re.IGNORECASE,
)
# Só frases que o OneDrive mostra depois que o arquivo está na nuvem.
# "Disponível quando online" e "Sempre disponível neste dispositivo".
_OK_RE = re.compile(
    r"sincronizado|synced|up to date|"
    r"dispon[ií]vel quando online|dispon[ií]vel neste dispositivo|"
    r"sempre dispon[ií]vel|always available|on this device|"
    r"available online|available on this device",
    re.IGNORECASE,
)


def _noop(step: str, status: str, message: str = "") -> None:
    print(f"[sharepoint] {step}={status} {message}".strip(), flush=True)


def _onedrive_rodando() -> bool:
    try:
        r = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq OneDrive.exe", "/NH"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "onedrive.exe" in (r.stdout or "").casefold()


def _caminho_onedrive_exe() -> Path | None:
    candidatos: list[Path] = []
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        candidatos.append(Path(local) / "Microsoft" / "OneDrive" / "OneDrive.exe")
    for chave in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(chave, "")
        if base:
            candidatos.append(Path(base) / "Microsoft OneDrive" / "OneDrive.exe")
    for caminho in candidatos:
        if caminho.is_file():
            return caminho
    return None


def garantir_onedrive_aberto(log: LogFn) -> bool:
    """Abre o OneDrive se o processo não estiver rodando.

    A pasta do atalho existe mesmo com o aplicativo fechado. Sem o
    processo, a cópia fica no disco e a nuvem não recebe.
    """
    if _onedrive_rodando():
        log("sync", "ok", "OneDrive já está aberto")
        return True
    exe = _caminho_onedrive_exe()
    if exe is None:
        log("sync", "error", "OneDrive.exe não encontrado para abrir")
        return False
    log("sync", "running", f"OneDrive fechado. Abrindo {exe}")
    try:
        subprocess.Popen(
            [str(exe)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    except OSError as exc:
        log("sync", "error", f"Falha ao abrir o OneDrive: {exc}")
        return False
    fim = time.time() + 20
    while time.time() < fim:
        if _onedrive_rodando():
            log("sync", "ok", "OneDrive aberto")
            time.sleep(3)
            return True
        time.sleep(1)
    log("sync", "error", "OneDrive não apareceu depois de abrir")
    return False


# Atalho novo: a biblioteca inteira vira uma pasta dentro de Shortcuts.
# Atalho antigo: cada pasta do site era um atalho solto em Shortcuts.
_SHOPEE_BIBLIOTECA = "SLA SHOPEE - Documentos"
_PASTAS_SHOPEE = {
    "Ticket_e_Ressarcimento": ("Tickets", "SLA SHOPEE - Tickets"),
    "taxa_cumprimento_prazo": ("Relatório SLA", "SLA SHOPEE - Relatório SLA"),
    "pacote_problematico": ("Insucesso na entrega", "SLA SHOPEE - Insucesso na entrega"),
    "conclusao_sistema": ("Perdas", "SLA SHOPEE - Perdas"),
}
_ENV_PASTAS_SHOPEE = {
    "Ticket_e_Ressarcimento": "SHAREPOINT_SYNC_FOLDER_TICKETS",
    "taxa_cumprimento_prazo": "SHAREPOINT_SYNC_FOLDER_TAXA",
    "pacote_problematico": "SHAREPOINT_SYNC_FOLDER_PACOTE",
    "conclusao_sistema": "SHAREPOINT_SYNC_FOLDER_CONCLUSAO",
}


def _onedrives_jt() -> list[Path]:
    """OneDrives da J&T no perfil. O que tem a biblioteca nova vem primeiro."""
    home = Path.home()
    brutos: list[Path] = []
    for nome in ("OneDriveCommercial", "OneDrive"):
        bruto = (os.environ.get(nome) or "").strip()
        if bruto:
            brutos.append(Path(bruto))
    brutos.extend(
        [
            home / "OneDrive - J&T EXPRESS BRAZIL LTDA",
            home / "J&T EXPRESS BRAZIL LTDA",
        ]
    )
    try:
        for p in home.iterdir():
            if not p.is_dir():
                continue
            n = p.name.casefold()
            if "j&t" in n or "jt express" in n:
                brutos.append(p)
    except OSError:
        pass
    env = (os.getenv("SHAREPOINT_SYNC_ROOT") or "").strip()
    if env:
        brutos.append(Path(env))

    vistos: list[Path] = []
    chaves: set[str] = set()
    for candidato in brutos:
        try:
            if not candidato.is_dir():
                continue
            chave = str(candidato.resolve()).casefold()
        except OSError:
            continue
        if chave in chaves:
            continue
        chaves.add(chave)
        vistos.append(candidato)

    def ordem(pasta: Path) -> tuple[int, str]:
        atalhos = pasta / "Shortcuts"
        if (atalhos / _SHOPEE_BIBLIOTECA).is_dir() or (
            atalhos / "SLA Shein - Documentos"
        ).is_dir():
            return (0, pasta.name.casefold())
        if (atalhos / "SLA SHOPEE - Relatório SLA").is_dir():
            return (1, pasta.name.casefold())
        return (2, pasta.name.casefold())

    vistos.sort(key=ordem)
    return vistos


def _onedrive_jt() -> Path | None:
    """OneDrive da J&T que tem os atalhos do SLA. A biblioteca nova ganha da antiga."""
    contas = _onedrives_jt()
    return contas[0] if contas else None


def _atalho_existente(candidatos: list[Path]) -> Path | None:
    for candidato in candidatos:
        try:
            if candidato.is_dir():
                return candidato
        except OSError:
            continue
    return None


def _atalho_shopee(nome_biblioteca: str, nome_antigo: str) -> Path | None:
    candidatos: list[Path] = []
    for root in _onedrives_jt():
        atalhos = root / "Shortcuts"
        candidatos.append(atalhos / _SHOPEE_BIBLIOTECA / nome_biblioteca)
        candidatos.append(atalhos / nome_antigo)
    return _atalho_existente(candidatos)


def pastas_sync_padrao() -> dict[str, Path]:
    """Mapeia chave do relatório → pasta do site SLA no OneDrive.

    O .env ganha quando a pasta existe. Senão vale o atalho novo
    (``Shortcuts\\SLA SHOPEE - Documentos\\...``) e, por último, o atalho antigo.
    """
    out: dict[str, Path] = {}
    for chave, (nome_biblioteca, nome_antigo) in _PASTAS_SHOPEE.items():
        env_path = (os.getenv(_ENV_PASTAS_SHOPEE[chave]) or "").strip()
        if env_path and Path(env_path).is_dir():
            out[chave] = Path(env_path)
            continue
        achado = _atalho_shopee(nome_biblioteca, nome_antigo)
        if achado is not None:
            out[chave] = achado
        elif env_path:
            out[chave] = Path(env_path)
        else:
            out[chave] = Path()
    return out


# Power BI Pro recusou em 26/11/2026 11:49: o modelo ficou com 1038 MB
# e o teto é 1024 MB. Nesse momento as quatro pastas tinham 44006 MB
# descompactados. A estimativa usa essa proporção.
_CALIBRACAO_MODELO_MB = 1038
_CALIBRACAO_DESCOMPACTADO_MB = 44006
LIMITE_MODELO_MB = 1024

_DATA_CHEIA_RE = re.compile(r"(?<!\d)(\d{2})-(\d{2})-(\d{4})(?!\d)")
_DATA_CURTA_RE = re.compile(r"(?<!\d)(\d{2})-(\d{2})(?!-\d)")


def pasta_backup() -> Path:
    """Backup do SLA SHOPEE, na biblioteca nova ou no atalho antigo."""
    env = (os.getenv("SHAREPOINT_SYNC_FOLDER_BACKUP") or "").strip()
    if env and Path(env).is_dir():
        return Path(env)
    achado = _atalho_shopee("Backup", "SLA SHOPEE - Backup")
    if achado is not None:
        return achado
    if env:
        return Path(env)
    return Path()


def limite_power_bi_pro() -> float:
    """Teto do modelo no Power BI Pro, em MB. O erro de hoje cita 1024."""
    bruto = (os.getenv("POWER_BI_PRO_LIMITE_MB") or "").strip()
    if not bruto:
        return float(LIMITE_MODELO_MB)
    try:
        mb = float(bruto.replace(",", "."))
    except ValueError:
        return float(LIMITE_MODELO_MB)
    if mb < 1:
        return float(LIMITE_MODELO_MB)
    return mb


def estimar_modelo_mb(descompactado_bytes: int) -> float:
    """Converte o tamanho das pastas no MB do modelo, pela atualização de 26/11."""
    descompactado_mb = descompactado_bytes / (1024 * 1024)
    return descompactado_mb * _CALIBRACAO_MODELO_MB / _CALIBRACAO_DESCOMPACTADO_MB


def data_mais_antiga_no_nome(nome: str, hoje: date | None = None) -> date | None:
    """Menor data achada no nome. Dia-mês sem ano usa o ano corrente."""
    hoje = hoje or date.today()
    texto = Path(nome).stem
    datas: list[date] = []
    ocupados: list[tuple[int, int]] = []
    for m in _DATA_CHEIA_RE.finditer(texto):
        try:
            datas.append(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
        except ValueError:
            continue
        ocupados.append((m.start(), m.end()))
    for m in _DATA_CURTA_RE.finditer(texto):
        if any(m.start() < fim and m.end() > ini for ini, fim in ocupados):
            continue
        try:
            candidata = date(hoje.year, int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        if candidata > hoje:
            try:
                candidata = date(hoje.year - 1, int(m.group(2)), int(m.group(1)))
            except ValueError:
                continue
        datas.append(candidata)
    if not datas:
        return None
    return min(datas)


def relatorios_mais_antigos(
    itens: list[tuple[Path, date | None]],
) -> list[Path]:
    """Arquivos da data mais antiga. A data mais nova do Relatório SLA fica."""
    com_data = [(arq, dia) for arq, dia in itens if dia is not None]
    if len({dia for _, dia in com_data}) < 2:
        return []
    antiga = min(dia for _, dia in com_data)
    return [arq for arq, dia in com_data if dia == antiga]


def _arquivos_medidos(pasta: Path) -> list[tuple[Path, int]]:
    if not pasta.is_dir():
        return []
    saida: list[tuple[Path, int]] = []
    try:
        entradas = list(pasta.rglob("*"))
    except OSError:
        return []
    for arq in entradas:
        if not arq.is_file():
            continue
        if arq.name.lower() == "desktop.ini" or arq.name.startswith("~$"):
            continue
        saida.append((arq, _bytes_descompactados(arq)))
    return saida


def _bytes_descompactados(arq: Path) -> int:
    """Tamanho que o Power BI lê. No xlsx, a soma de dentro do zip."""
    if arq.suffix.lower() == ".xlsx":
        try:
            with zipfile.ZipFile(arq) as zf:
                return sum(info.file_size for info in zf.infolist())
        except (OSError, zipfile.BadZipFile):
            pass
    try:
        return arq.stat().st_size
    except OSError:
        return 0


def _mover_para_backup(arq: Path, backup: Path) -> Path:
    backup.mkdir(parents=True, exist_ok=True)
    destino = backup / arq.name
    if destino.exists():
        destino = backup / (
            f"{arq.stem}_{datetime.now():%Y%m%d_%H%M%S}{arq.suffix}"
        )
    ultimo: Exception | None = None
    for _ in range(8):
        try:
            shutil.move(str(arq), str(destino))
            return destino
        except PermissionError as exc:
            ultimo = exc
            time.sleep(2)
    if ultimo is not None:
        raise ultimo
    raise OSError(f"não moveu {arq.name}")


def aliviar_power_bi_pro(log: LogFn | None = None) -> dict[str, Any]:
    """Se o modelo estimado passa de 1024 MB, tira a data mais antiga do Relatório SLA."""
    log = log or (lambda *_args: None)
    limite = limite_power_bi_pro()
    pastas = pastas_sync_padrao()
    backup = pasta_backup()
    por_pasta: dict[str, int] = {}
    descompactado = 0
    taxa_itens: list[tuple[Path, int, date | None]] = []
    for chave, pasta in pastas.items():
        log("validacao", "running", f"Power BI Pro: medindo {pasta.name}")
        medidos = _arquivos_medidos(pasta)
        soma = sum(n for _, n in medidos)
        por_pasta[chave] = soma
        descompactado += soma
        if chave == "taxa_cumprimento_prazo":
            taxa_itens = [
                (arq, n, data_mais_antiga_no_nome(arq.name)) for arq, n in medidos
            ]
    modelo = estimar_modelo_mb(descompactado)
    log(
        "validacao",
        "running" if modelo > limite else "ok",
        "Power BI Pro: "
        + ", ".join(
            f"{chave}={n / (1024 * 1024):.0f} MB" for chave, n in por_pasta.items()
        )
        + f" — modelo estimado {modelo:.0f} MB, limite {limite:.0f} MB",
    )
    movidos: list[str] = []

    def _resultado(*, dentro: bool) -> dict[str, Any]:
        return {
            "modelo_mb": modelo,
            "limite_mb": limite,
            "descompactado": descompactado,
            "movidos": movidos,
            "dentro": dentro,
        }

    if modelo <= limite:
        return _resultado(dentro=True)
    if not backup.is_dir():
        log(
            "validacao",
            "error",
            f"Power BI Pro: acima do limite e a pasta Backup não existe: {backup}",
        )
        info = _resultado(dentro=False)
        info["backup"] = str(backup)
        return info
    while modelo > limite:
        grupo = relatorios_mais_antigos([(arq, dia) for arq, _, dia in taxa_itens])
        if not grupo:
            log(
                "validacao",
                "error",
                "Power BI Pro: modelo estimado ainda "
                f"{modelo:.0f} MB. "
                "O dia mais novo do Relatório SLA ficou na pasta. "
                "O que passa do limite está nas outras pastas.",
            )
            break
        for arq in grupo:
            tamanho = next(n for caminho, n, _dia in taxa_itens if caminho == arq)
            try:
                destino = _mover_para_backup(arq, backup)
            except OSError as exc:
                log(
                    "validacao",
                    "error",
                    f"Power BI Pro: não moveu {arq.name} para Backup ({exc})",
                )
                return _resultado(dentro=False)
            descompactado -= tamanho
            modelo = estimar_modelo_mb(descompactado)
            taxa_itens = [item for item in taxa_itens if item[0] != arq]
            movidos.append(arq.name)
            log(
                "validacao",
                "ok",
                f"Power BI Pro: {arq.name} → Backup ({destino.parent.name})",
            )
        log(
            "validacao",
            "ok" if modelo <= limite else "running",
            "Power BI Pro: depois da mudança, "
            f"modelo estimado {modelo:.0f} MB",
        )
    return _resultado(dentro=modelo <= limite)


def _backup_producao_sharepoint(
    arq: Path,
    pasta_dest: Path,
    sharepoint_root: Path,
) -> Path:
    """Copia o arquivo tirado da pasta viva. Não apaga se a cópia falhar."""
    base = (
        sharepoint_root.parent
        / "backup producao sharepoint"
        / pasta_dest.name
    )
    base.mkdir(parents=True, exist_ok=True)
    destino = base / arq.name
    if destino.exists():
        destino = base / (
            f"{arq.stem}_{datetime.now():%Y%m%d_%H%M%S}{arq.suffix}"
        )
    shutil.copy2(arq, destino)
    return destino


def _mais_recente(arquivos: list[Path]) -> Path | None:
    melhor: Path | None = None
    melhor_mtime = -1.0
    for arq in arquivos:
        try:
            mtime = arq.stat().st_mtime
        except OSError:
            continue
        if mtime >= melhor_mtime:
            melhor = arq
            melhor_mtime = mtime
    return melhor


# Nosso depósito: "{prefixo} - 24-11-2026_24-11-2026.xlsx"
# ou, acima de 800 mil linhas, o mesmo nome com " - 1 arquivo" / " - 2 arquivo".
_PADRAO_DIA_RE = re.compile(
    r"^(?P<pre>.+?) - (?P<d1>\d{2}-\d{2}-\d{4})_(?P<d2>\d{2}-\d{2}-\d{4})"
    r"(?: - (?P<parte>[12]) arquivo)?$",
    re.IGNORECASE,
)


def _periodo_padrao(nome: str, prefixo: str) -> tuple[date, date] | None:
    """Intervalo só se o arquivo for do nosso padrão e deste relatório."""
    m = _PADRAO_DIA_RE.match(Path(nome).stem.strip())
    if not m or m.group("pre").casefold() != prefixo.casefold():
        return None
    try:
        inicio = datetime.strptime(m.group("d1"), "%d-%m-%Y").date()
        fim = datetime.strptime(m.group("d2"), "%d-%m-%Y").date()
    except ValueError:
        return None
    if fim < inicio:
        inicio, fim = fim, inicio
    return inicio, fim


def _planilhas(pasta: Path) -> list[Path]:
    if not pasta.is_dir():
        return []
    try:
        return [
            p
            for p in pasta.iterdir()
            if p.is_file()
            and p.suffix.lower() in {".xlsx", ".xls", ".csv"}
            and p.name.lower() != "desktop.ini"
        ]
    except OSError:
        return []


def nomes_fora_do_padrao(pasta: Path, prefixo: str) -> list[str]:
    """Arquivos da pasta que a leitura ignora."""
    return [
        p.name
        for p in _planilhas(pasta)
        if _periodo_padrao(p.name, prefixo) is None
    ]


def ultimo_dia_coberto(pasta: Path, ate: date, prefixo: str) -> date | None:
    """Dia mais recente completo, sem passar de ``ate``.

    Completo é o arquivo único do dia, ou o par ``1 arquivo`` + ``2 arquivo``.
    Só uma das partes não conta.
    """
    ultimo: date | None = None
    por_dia: dict[date, set[str]] = {}
    for arq in _planilhas(pasta):
        m = _PADRAO_DIA_RE.match(Path(arq.name).stem.strip())
        if not m or m.group("pre").casefold() != prefixo.casefold():
            continue
        try:
            inicio = datetime.strptime(m.group("d1"), "%d-%m-%Y").date()
            fim = datetime.strptime(m.group("d2"), "%d-%m-%Y").date()
        except ValueError:
            continue
        if fim < inicio:
            inicio, fim = fim, inicio
        parte = (m.group("parte") or "").strip()
        if inicio != fim:
            if parte or inicio > ate:
                continue
            fim_c = min(fim, ate)
            if ultimo is None or fim_c > ultimo:
                ultimo = fim_c
            continue
        if inicio > ate:
            continue
        por_dia.setdefault(inicio, set()).add(parte or "unico")
    for dia, papeis in por_dia.items():
        completo = ("1" in papeis and "2" in papeis) or (
            "unico" in papeis and "1" not in papeis and "2" not in papeis
        )
        if completo and (ultimo is None or dia > ultimo):
            ultimo = dia
    return ultimo


DIAS_VALIDACAO_CLIENTES = 3


def dias_validacao(ate: date) -> list[date]:
    """Os 3 últimos dias até d-1. A validação confere cada um na pasta."""
    inicio = ate - timedelta(days=DIAS_VALIDACAO_CLIENTES - 1)
    dias: list[date] = []
    cur = inicio
    while cur <= ate:
        dias.append(cur)
        cur += timedelta(days=1)
    return dias


def dias_para_atualizar(pasta: Path, ate: date, prefixo: str) -> list[date]:
    """Dias depois do último arquivo nosso, até ``ate`` (d-1).

    Sem arquivo no padrão ``prefixo - DD-MM-AAAA_DD-MM-AAAA.xlsx``: só ``ate``.
    Não volta mais de 31 dias. Nome antigo da pasta não conta como coberto.
    """
    ultimo = ultimo_dia_coberto(pasta, ate, prefixo)
    if ultimo is None:
        return [ate]
    inicio = ultimo + timedelta(days=1)
    piso = ate - timedelta(days=30)
    if inicio < piso:
        inicio = piso
    dias: list[date] = []
    cur = inicio
    while cur <= ate:
        dias.append(cur)
        cur += timedelta(days=1)
    return dias


def arquivos_do_dia(pasta: Path, dia: date, prefixo: str) -> list[Path]:
    """Arquivos nossos que cobrem esse dia. Outro nome fica na pasta."""
    do_dia: list[Path] = []
    for arq in _planilhas(pasta):
        periodo = _periodo_padrao(arq.name, prefixo)
        if periodo and periodo[0] <= dia <= periodo[1]:
            do_dia.append(arq)
    return do_dia


def sync_no_fim() -> bool:
    """True: copia agora e só espera o OneDrive no fim da execução."""
    flag = (os.getenv("SHAREPOINT_SYNC_NO_FIM", "true") or "true").lower()
    return flag in {"1", "true", "yes", "sim"}


def sync_habilitado() -> bool:
    flag = (os.getenv("SHAREPOINT_UPLOAD_ENABLED", "false") or "false").lower()
    if flag not in {"1", "true", "yes", "sim"}:
        return False
    modo = (os.getenv("SHAREPOINT_UPLOAD_MODE") or "sync").strip().lower()
    if modo not in {"sync", "local", "onedrive", "auto"}:
        return False
    if _onedrive_jt() is not None:
        return True
    pastas = pastas_sync_padrao()
    return any(str(p) not in {"", "."} for p in pastas.values())


def _arquivos_locais_dia(root: Path, pasta_local: str, prefixo: str, dia) -> list[Path]:
    """Arquivo único do dia, ou os dois quando passou de 800 mil linhas."""
    return finais_do_dia(root / pasta_local, prefixo, dia)


def dia_local_zerado(root: Path, pasta_local: str, prefixo: str, dia: date) -> bool:
    """O dia fechou vazio na pasta local. Esse arquivo não sobe."""
    locais = _arquivos_locais_dia(root, pasta_local, prefixo, dia)
    return bool(locais) and all(planilha_zerada(caminho) for caminho in locais)


def _shell_status_texto(path: Path) -> str:
    """Lê 'Status de disponibilidade' do Explorer (coluna real do OneDrive).

    A coluna genérica 'Status' (índice baixo) fica vazia nesta máquina.
    O estado da nuvem está em 'Status de disponibilidade' (índice 311).
    """
    if not path.exists():
        return "ausente"
    pasta = str(path.parent).replace("'", "''")
    nome = path.name.replace("'", "''")
    ps = f"""
$ErrorActionPreference = 'Stop'
# "Disponível" sai em CP850 e o Python lia como UTF-8: a leitura quebrava
# e o status voltava vazio, então a espera nunca terminava.
$OutputEncoding = [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$shell = New-Object -ComObject Shell.Application
$ns = $shell.NameSpace('{pasta}')
if (-not $ns) {{ Write-Output 'no_namespace'; exit 0 }}
$item = $ns.ParseName('{nome}')
if (-not $item) {{ Write-Output 'no_item'; exit 0 }}
$preferred = @('status de disponibilidade','availability status')
function Header([int]$i) {{
  return (($ns.GetDetailsOf($null, $i) | Out-String).Trim().ToLower())
}}
$idx = -1
$h311 = Header 311
if ($preferred -contains $h311) {{ $idx = 311 }}
if ($idx -lt 0) {{
  for ($i=0; $i -le 340; $i++) {{
    if ($preferred -contains (Header $i)) {{ $idx = $i; break }}
  }}
}}
if ($idx -lt 0) {{ Write-Output ''; exit 0 }}
$val = ($ns.GetDetailsOf($item, $idx) | Out-String).Trim()
Write-Output $val
"""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        return (r.stdout or "").strip().splitlines()[-1].strip() if r.stdout else ""
    except Exception:  # noqa: BLE001
        return "unknown"


def _attrs_hint(path: Path) -> str:
    """Heurística extra pelos atributos NTFS do OneDrive/CloudFiles."""
    try:
        import ctypes

        GetFileAttributesW = ctypes.windll.kernel32.GetFileAttributesW
        GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
        GetFileAttributesW.restype = ctypes.c_uint32
        attrs = GetFileAttributesW(str(path))
        if attrs == 0xFFFFFFFF:
            return "attr_error"
        # Cloud Files / OneDrive
        RECALL_ON_DATA_ACCESS = 0x00400000
        UNPINNED = 0x00100000
        PINNED = 0x00080000
        if attrs & RECALL_ON_DATA_ACCESS:
            return "cloud_placeholder"
        if attrs & UNPINNED:
            return "unpinned"
        if attrs & PINNED:
            return "pinned"
        return "local"
    except Exception:  # noqa: BLE001
        return "attr_na"


def classificar_sync(path: Path) -> tuple[str, str]:
    """Retorna (estado, detalhe): pending | synced | error | unknown."""
    if not path.exists():
        return "error", "arquivo sumiu da pasta sync"
    texto = _shell_status_texto(path)
    hint = _attrs_hint(path)
    detalhe = f"status='{texto or '-'}' attr={hint}"

    if not texto or texto in {"no_namespace", "no_item", "unknown", "-"}:
        return "pending", detalhe + " (status do OneDrive ainda vazio)"
    if _ERROR_RE.search(texto):
        return "error", detalhe
    if _OK_RE.search(texto):
        return "synced", detalhe
    if _PENDING_RE.search(texto):
        return "pending", detalhe
    return "pending", detalhe + " (status não reconhecido)"


def aguardar_sync_arquivos(
    caminhos: list[Path],
    *,
    log: LogFn,
    timeout_s: float | None = None,
    poll_s: float | None = None,
) -> dict[str, Any]:
    """Bloqueia até OneDrive sincronizar (ou timeout/erro)."""
    try:
        timeout_s = float(
            timeout_s
            if timeout_s is not None
            else (os.getenv("SHAREPOINT_SYNC_TIMEOUT_S") or "7200")
        )
    except ValueError:
        timeout_s = 7200.0
    try:
        poll_s = float(
            poll_s
            if poll_s is not None
            else (os.getenv("SHAREPOINT_SYNC_POLL_S") or "10")
        )
    except ValueError:
        poll_s = 10.0
    poll_s = max(3.0, poll_s)

    pendentes = [Path(p) for p in caminhos]
    if not pendentes:
        return {"ok": True, "synced": [], "pending": [], "errors": []}

    garantir_onedrive_aberto(log)

    log(
        "sync",
        "running",
        f"Aguardando OneDrive sincronizar {len(pendentes)} arquivo(s) "
        f"(timeout {timeout_s:.0f}s, poll {poll_s:.0f}s) — "
        "programa NÃO fecha até sincronizar",
    )

    t0 = time.time()
    synced: list[str] = []
    errors: list[dict[str, str]] = []
    # precisa N polls seguidos como synced para confirmar
    try:
        estabilizar = max(1, int(os.getenv("SHAREPOINT_SYNC_OK_STREAK") or "2"))
    except ValueError:
        estabilizar = 2
    streak: dict[str, int] = {str(p): 0 for p in pendentes}
    ultimo_log: dict[str, tuple[str, float]] = {}

    while pendentes:
        elapsed = time.time() - t0
        if elapsed > timeout_s:
            for p in pendentes:
                st, det = classificar_sync(p)
                errors.append(
                    {
                        "arquivo": p.name,
                        "erro": f"timeout_sync ({st}) {det}",
                    }
                )
                log(
                    "sync",
                    "error",
                    f"TIMEOUT sem sincronizar: {p.name} — {det}",
                )
            break

        ainda: list[Path] = []
        for p in pendentes:
            st, det = classificar_sync(p)
            key = str(p)
            if st == "synced":
                streak[key] = streak.get(key, 0) + 1
                if streak[key] >= estabilizar:
                    synced.append(str(p))
                    log("sync", "ok", f"SINCRONIZADO: {p.name} — {det}")
                    continue
                log(
                    "sync",
                    "running",
                    f"quase sync ({streak[key]}/{estabilizar}): {p.name} — {det}",
                )
                ainda.append(p)
            elif st == "error":
                errors.append({"arquivo": p.name, "erro": det})
                log("sync", "error", f"ERRO sync: {p.name} — {det}")
            else:
                streak[key] = 0
                # O log fica dentro do OneDrive e aberto. Regravar a cada
                # poll recoloca o arquivo na fila "em uso" e trava o resto.
                prev = ultimo_log.get(key)
                if prev is None or prev[0] != det or elapsed - prev[1] >= 60:
                    log(
                        "sync",
                        "running",
                        f"aguardando sync ({elapsed:.0f}s): {p.name} — {det}",
                    )
                    ultimo_log[key] = (det, elapsed)
                ainda.append(p)
        pendentes = ainda
        if pendentes:
            time.sleep(poll_s)

    ok = not errors and not pendentes
    log(
        "sync",
        "ok" if ok else "error",
        f"Sync final: {len(synced)} sincronizado(s), "
        f"{len(pendentes)} pendente(s), {len(errors)} erro(s)",
    )
    return {
        "ok": ok,
        "synced": synced,
        "pending": [str(p) for p in pendentes],
        "errors": errors,
        "elapsed_s": round(time.time() - t0, 1),
    }


def enviar_d1_sync(
    *,
    sharepoint_root: Path,
    agora: datetime | None = None,
    log: LogFn | None = None,
) -> dict[str, Any]:
    """Copia os dias que faltam na pasta (depois do último arquivo, até d-1)."""
    log = log or _noop
    agora = agora or datetime.now()
    dia = calcular_janela(agora=agora, meses=1).fim

    if not sync_habilitado():
        log(
            "upload",
            "ok",
            "Sync local desligado "
            "(SHAREPOINT_UPLOAD_ENABLED=false ou OneDrive J&T não encontrado)",
        )
        return {
            "habilitado": False,
            "modo": "sync",
            "dia": dia.isoformat(),
            "envios": [],
            "erros": [],
        }

    od = _onedrive_jt()
    log(
        "upload",
        "running",
        f"Modo sync OneDrive (d-1={dia.isoformat()}) root="
        f"{od if od else '(pastas .env)'}",
    )

    destinos = {d.chave: d for d in destinos_upload()}
    pastas = pastas_sync_padrao()
    for chave, pasta_dest in pastas.items():
        log("upload", "ok", f"{chave} | destino {pasta_dest}")
    envios: list[dict[str, Any]] = []
    erros: list[dict[str, Any]] = []
    para_esperar: list[Path] = []

    candidatos: set[date] = set()
    for chave, pasta_dest in pastas.items():
        dest = destinos.get(chave)
        if dest is None:
            continue
        candidatos.update(dias_para_atualizar(pasta_dest, dia, dest.prefixo_arquivo))
    bloqueados: dict[date, list[str]] = {}
    for dia_candidato in sorted(candidatos):
        problemas = problemas_taxa_dia(
            sharepoint_root.parent / "taxa_cumprimento_prazo",
            sharepoint_root / "taxa_cumprimento_prazo",
            dia_candidato,
        )
        if problemas:
            bloqueados[dia_candidato] = problemas
            log(
                "upload",
                "error",
                f"{dia_candidato.strftime('%d/%m')} não sobe: "
                + "; ".join(problemas)
                + ". Ticket, pacote e conclusão desse dia também ficam.",
            )

    dias_envio: list[str] = []
    for chave, pasta_dest in pastas.items():
        dest = destinos.get(chave)
        if dest is None:
            continue
        faltam = dias_para_atualizar(pasta_dest, dia, dest.prefixo_arquivo)
        ultimo = ultimo_dia_coberto(pasta_dest, dia, dest.prefixo_arquivo)
        if not faltam:
            presentes = []
            for dia_visto in dias_validacao(dia):
                nomes = [
                    arq.name
                    for arq in finais_do_dia(
                        pasta_dest, dest.prefixo_arquivo, dia_visto
                    )
                ]
                if nomes:
                    presentes.append(
                        f"{dia_visto.strftime('%d/%m')} {', '.join(nomes)}"
                    )
                elif dia_local_zerado(
                    sharepoint_root, dest.pasta_local, dest.prefixo_arquivo, dia_visto
                ):
                    presentes.append(f"{dia_visto.strftime('%d/%m')} zerado local")
                else:
                    presentes.append(f"{dia_visto.strftime('%d/%m')} ausente")
            log(
                "upload",
                "ok",
                f"{chave} | na pasta: " + "; ".join(presentes),
            )
            continue
        log(
            "upload",
            "running",
            f"{chave} | último na pasta "
            f"{ultimo.strftime('%d/%m') if ultimo else 'nenhum'}"
            f" → deposita {', '.join(d.strftime('%d/%m') for d in faltam)}",
        )
        for dia_envio in faltam:
            dias_envio.append(dia_envio.isoformat())
            if dia_envio in bloqueados:
                erros.append(
                    {
                        "chave": chave,
                        "dia": dia_envio.isoformat(),
                        "erro": "taxa_incompleta",
                    }
                )
                continue
            locais = _arquivos_locais_dia(
                sharepoint_root, dest.pasta_local, dest.prefixo_arquivo, dia_envio
            )
            if not locais:
                log(
                    "upload",
                    "running",
                    f"{chave} | {dia_envio.isoformat()} — arquivo local ausente",
                )
                erros.append(
                    {
                        "chave": chave,
                        "dia": dia_envio.isoformat(),
                        "erro": "arquivo_local_ausente",
                    }
                )
                continue
            if all(planilha_zerada(caminho) for caminho in locais):
                log(
                    "upload",
                    "ok",
                    f"{chave} | {dia_envio.strftime('%d/%m')} zerado na pasta local; não sobe",
                )
                continue

            nome_erro = locais[0].name
            ja_na_pasta = finais_do_dia(
                pasta_dest, dest.prefixo_arquivo, dia_envio
            )
            if ja_na_pasta and {p.name for p in ja_na_pasta} == {p.name for p in locais}:
                log(
                    "upload",
                    "ok",
                    f"{chave} | {dia_envio.strftime('%d/%m')} já está na pasta: "
                    + ", ".join(p.name for p in ja_na_pasta),
                )
                continue
            try:
                pasta_dest.mkdir(parents=True, exist_ok=True)
                do_dia = arquivos_do_dia(
                    pasta_dest, dia_envio, dest.prefixo_arquivo
                )
                recente = _mais_recente(do_dia)
                if recente is not None:
                    log(
                        "upload",
                        "ok",
                        f"{chave} | mais recente do dia {dia_envio.strftime('%d/%m')}: "
                        f"{recente.name}",
                    )
                bloqueado = False
                for antigo in do_dia:
                    try:
                        copia = _backup_producao_sharepoint(
                            antigo, pasta_dest, sharepoint_root
                        )
                    except OSError as exc:
                        bloqueado = True
                        log(
                            "upload",
                            "error",
                            f"{chave}: backup falhou, arquivo mantido na pasta "
                            f"({antigo.name}: {exc})",
                        )
                        erros.append(
                            {
                                "chave": chave,
                                "arquivo": antigo.name,
                                "erro": "backup_falhou",
                            }
                        )
                        continue
                    try:
                        antigo.unlink()
                    except OSError as exc:
                        bloqueado = True
                        log(
                            "upload",
                            "error",
                            f"{chave}: backup em {copia.name}, mas não saiu da pasta "
                            f"({antigo.name}: {exc})",
                        )
                        erros.append(
                            {
                                "chave": chave,
                                "arquivo": antigo.name,
                                "erro": "destino_em_uso",
                            }
                        )
                        continue
                    log(
                        "upload",
                        "ok",
                        f"{chave} | backup producao sharepoint: "
                        f"{antigo.name} → {copia}",
                    )
                if bloqueado:
                    continue
                nome_erro = locais[0].name
                for local in locais:
                    nome_erro = local.name
                    alvo = pasta_dest / local.name
                    shutil.copy2(local, alvo)
                    try:
                        os.utime(alvo, None)
                    except OSError:
                        pass
                    log("upload", "ok", f"copiado: {local.name} → {alvo}")
                    envios.append(
                        {
                            "chave": chave,
                            "arquivo": local.name,
                            "destino": str(alvo),
                            "size": local.stat().st_size,
                        }
                    )
                    para_esperar.append(alvo)
            except Exception as exc:  # noqa: BLE001
                log(
                    "upload",
                    "error",
                    f"{chave}: {type(exc).__name__}: {exc}",
                )
                erros.append(
                    {
                        "chave": chave,
                        "arquivo": nome_erro,
                        "erro": f"{type(exc).__name__}: {exc}",
                    }
                )

    # Antes de sincronizar, olha o que já está na pasta.
    # Arquivo que já está lá e o OneDrive já confirmou não entra na espera.
    log(
        "upload",
        "running",
        "Antes de sincronizar, confere o que já está nas pastas",
    )
    vistos = {p.resolve() for p in para_esperar}
    for chave, pasta_dest in pastas.items():
        dest = destinos.get(chave)
        if dest is None or not pasta_dest.is_dir():
            continue
        for dia_espera in dias_validacao(dia):
            if dia_local_zerado(
                sharepoint_root, dest.pasta_local, dest.prefixo_arquivo, dia_espera
            ) and not finais_do_dia(pasta_dest, dest.prefixo_arquivo, dia_espera):
                log(
                    "upload",
                    "ok",
                    f"{chave} | {dia_espera.strftime('%d/%m')} zerado na pasta local; não sobe",
                )
                continue
            arquivos = finais_do_dia(pasta_dest, dest.prefixo_arquivo, dia_espera)
            if not arquivos:
                log(
                    "upload",
                    "error",
                    f"{chave} | {dia_espera.strftime('%d/%m')} ainda não está na pasta",
                )
                continue
            for arq in arquivos:
                resolvido = arq.resolve()
                if resolvido in vistos:
                    continue
                estado, info = classificar_sync(arq)
                if estado == "synced":
                    log(
                        "upload",
                        "ok",
                        f"{chave} | {dia_espera.strftime('%d/%m')} já está lá — "
                        f"{arq.name} — {info}",
                    )
                    continue
                log(
                    "upload",
                    "running",
                    f"{chave} | {dia_espera.strftime('%d/%m')} está na pasta, "
                    f"ainda sem confirmação na nuvem — {arq.name} — {info}",
                )
                vistos.add(resolvido)
                para_esperar.append(arq)

    sync_result: dict[str, Any] = {
        "ok": True,
        "synced": [],
        "pending": [],
        "errors": [],
        "elapsed_s": 0,
    }
    if para_esperar and sync_no_fim():
        log(
            "sync",
            "running",
            f"{len(para_esperar)} arquivo(s) copiado(s). "
            "A espera do OneDrive fica para o fim, depois de todos os downloads.",
        )
        sync_result = {
            "ok": True,
            "synced": [],
            "pending": [str(p) for p in para_esperar],
            "errors": [],
            "elapsed_s": 0,
            "adiado": True,
        }
    elif para_esperar:
        sync_result = aguardar_sync_arquivos(para_esperar, log=log)
        if not sync_result.get("ok"):
            for e in sync_result.get("errors") or []:
                erros.append({"chave": "sync", **e})
            for p in sync_result.get("pending") or []:
                erros.append(
                    {
                        "chave": "sync",
                        "arquivo": Path(p).name,
                        "erro": "ainda_pendente_ao_encerrar_espera",
                    }
                )

    log(
        "upload",
        "ok" if not erros else "error",
        f"Sync até {dia.strftime('%d/%m')}: {len(envios)} copiado(s), "
        f"{len(sync_result.get('synced') or [])} sincronizado(s) na nuvem, "
        f"{len(erros)} erro(s)",
    )
    return {
        "habilitado": True,
        "modo": "sync",
        "dia": dia.isoformat(),
        "dias": dias_envio,
        "onedrive_root": str(od) if od else None,
        "envios": envios,
        "erros": erros,
        "sync": sync_result,
    }
