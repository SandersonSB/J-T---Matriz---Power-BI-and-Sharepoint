"""Upload d-1 → SharePoint Online.

Dois modos de autenticação (.env):

1) App Entra ID (Graph) — ideal 24h:
   SHAREPOINT_TENANT_ID + CLIENT_ID + CLIENT_SECRET

2) Usuário + senha + Client ID (app público no Entra):
   SHAREPOINT_USER + SHAREPOINT_PASSWORD + SHAREPOINT_CLIENT_ID
   (+ TENANT_ID ou domínio, ex. jtexpress.com.br)
   Microsoft desativou o login legado SAML só com user/senha.
   Pode falhar se a conta tiver MFA.
"""

from __future__ import annotations

import os
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Literal
from urllib.parse import quote

from src.reports.sla_clientes.armazenamento import calcular_janela
from src.reports.sla_clientes.sharepoint.consolidar import finais_do_dia
from src.reports.sla_clientes.sharepoint.destinos import (
    DRIVE_NAME_DEFAULT,
    SITE_HOST_DEFAULT,
    SITE_PATH_DEFAULT,
    DestinoSharepoint,
    destinos_upload,
)

LogFn = Callable[[str, str, str], None]
AuthMode = Literal["app", "user"]

_LIMITE_PUT_BYTES = 4 * 1024 * 1024
_CHUNK = 320 * 1024 * 10  # 3,2 MiB (Graph)


def _noop(step: str, status: str, message: str = "") -> None:
    print(f"[sharepoint] {step}={status} {message}".strip(), flush=True)


def _site_url() -> str:
    host = (os.getenv("SHAREPOINT_SITE_HOST") or SITE_HOST_DEFAULT).strip()
    site_path = (os.getenv("SHAREPOINT_SITE_PATH") or SITE_PATH_DEFAULT).strip()
    if not site_path.startswith("/"):
        site_path = "/" + site_path
    return f"https://{host}{site_path}"


def _drive_name() -> str:
    return (os.getenv("SHAREPOINT_DRIVE_NAME") or DRIVE_NAME_DEFAULT).strip()


def _server_relative_folder(pasta_remota: str) -> str:
    """Ex.: /sites/SLA/Documentos Compartilhados/Perdas"""
    site_path = (os.getenv("SHAREPOINT_SITE_PATH") or SITE_PATH_DEFAULT).strip()
    if not site_path.startswith("/"):
        site_path = "/" + site_path
    drive = _drive_name()
    pasta = pasta_remota.strip().strip("/")
    return f"{site_path}/{drive}/{pasta}"


def _modo_auth() -> AuthMode | None:
    flag = (os.getenv("SHAREPOINT_UPLOAD_ENABLED", "false") or "false").lower()
    if flag not in {"1", "true", "yes", "sim"}:
        return None
    if (
        (os.getenv("SHAREPOINT_TENANT_ID") or "").strip()
        and (os.getenv("SHAREPOINT_CLIENT_ID") or "").strip()
        and (os.getenv("SHAREPOINT_CLIENT_SECRET") or "").strip()
    ):
        return "app"
    # user/senha exige também CLIENT_ID (app público) — login legado foi aposentado
    if (
        (os.getenv("SHAREPOINT_USER") or "").strip()
        and (os.getenv("SHAREPOINT_PASSWORD") or "").strip()
        and (os.getenv("SHAREPOINT_CLIENT_ID") or "").strip()
    ):
        return "user"
    return None


def upload_habilitado() -> bool:
    return _modo_auth() is not None


# ---------------------------------------------------------------------------
# Modo APP (Microsoft Graph)
# ---------------------------------------------------------------------------


def _token_app() -> str:
    import msal

    tenant = (os.getenv("SHAREPOINT_TENANT_ID") or "").strip()
    client_id = (os.getenv("SHAREPOINT_CLIENT_ID") or "").strip()
    secret = (os.getenv("SHAREPOINT_CLIENT_SECRET") or "").strip()
    app = msal.ConfidentialClientApplication(
        client_id,
        authority=f"https://login.microsoftonline.com/{tenant}",
        client_credential=secret,
    )
    result = app.acquire_token_for_client(
        scopes=["https://graph.microsoft.com/.default"]
    )
    if "access_token" not in result:
        raise RuntimeError(
            "SharePoint auth (app) falhou: "
            f"{result.get('error')}: {result.get('error_description')}"
        )
    return str(result["access_token"])


def _graph(
    method: str,
    url: str,
    *,
    token: str,
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    json_body: dict | None = None,
    timeout: int = 300,
) -> Any:
    import requests

    hdrs = {"Authorization": f"Bearer {token}"}
    if headers:
        hdrs.update(headers)
    resp = requests.request(
        method,
        url,
        headers=hdrs,
        data=data,
        json=json_body,
        timeout=timeout,
    )
    if resp.status_code >= 400:
        raise RuntimeError(
            f"Graph {method} {url} → {resp.status_code}: {resp.text[:800]}"
        )
    if resp.status_code == 204 or not resp.content:
        return None
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "application/json" in ctype:
        return resp.json()
    return resp.content


def _resolver_drive(token: str) -> tuple[str, str]:
    host = (os.getenv("SHAREPOINT_SITE_HOST") or SITE_HOST_DEFAULT).strip()
    site_path = (os.getenv("SHAREPOINT_SITE_PATH") or SITE_PATH_DEFAULT).strip()
    if not site_path.startswith("/"):
        site_path = "/" + site_path
    drive_name = _drive_name()

    site = _graph(
        "GET",
        f"https://graph.microsoft.com/v1.0/sites/{host}:{site_path}",
        token=token,
    )
    site_id = site["id"]
    drives = _graph(
        "GET",
        f"https://graph.microsoft.com/v1.0/sites/{site_id}/drives",
        token=token,
    )
    items = drives.get("value") or []
    drive_id = None
    for d in items:
        if (d.get("name") or "").strip().casefold() == drive_name.casefold():
            drive_id = d["id"]
            break
    if drive_id is None and items:
        drive_id = items[0]["id"]
    if not drive_id:
        raise RuntimeError(
            f"SharePoint: drive '{drive_name}' não encontrado em {host}{site_path}"
        )
    return site_id, drive_id


def _path_encoded(pasta_remota: str, nome_arquivo: str) -> str:
    partes = [p for p in pasta_remota.replace("\\", "/").split("/") if p]
    partes.append(nome_arquivo)
    return "/".join(quote(p, safe="") for p in partes)


def _upload_pequeno_graph(
    *, token: str, drive_id: str, pasta_remota: str, local: Path
) -> dict:
    enc = _path_encoded(pasta_remota, local.name)
    url = (
        f"https://graph.microsoft.com/v1.0/drives/{drive_id}/root:"
        f"/{enc}:/content"
    )
    return _graph(
        "PUT",
        url,
        token=token,
        headers={"Content-Type": "application/octet-stream"},
        data=local.read_bytes(),
        timeout=600,
    )


def _upload_grande_graph(
    *,
    token: str,
    drive_id: str,
    pasta_remota: str,
    local: Path,
    log: LogFn,
) -> dict:
    import requests

    enc = _path_encoded(pasta_remota, local.name)
    meta = _graph(
        "POST",
        f"https://graph.microsoft.com/v1.0/drives/{drive_id}/root:"
        f"/{enc}:/createUploadSession",
        token=token,
        json_body={
            "item": {
                "@microsoft.graph.conflictBehavior": "replace",
                "name": local.name,
            }
        },
    )
    upload_url = meta["uploadUrl"]
    size = local.stat().st_size
    enviados = 0
    resp = None
    with local.open("rb") as fh:
        while enviados < size:
            chunk = fh.read(_CHUNK)
            if not chunk:
                break
            start = enviados
            end = enviados + len(chunk) - 1
            headers = {
                "Content-Length": str(len(chunk)),
                "Content-Range": f"bytes {start}-{end}/{size}",
            }
            for tentativa in range(1, 6):
                resp = requests.put(
                    upload_url, headers=headers, data=chunk, timeout=600
                )
                if resp.status_code in (200, 201, 202):
                    break
                if resp.status_code in (429, 500, 502, 503, 504):
                    time.sleep(min(2**tentativa, 30))
                    continue
                raise RuntimeError(
                    f"Upload chunk {start}-{end}: "
                    f"{resp.status_code} {resp.text[:500]}"
                )
            else:
                raise RuntimeError(f"Upload chunk {start}-{end}: sem sucesso")
            enviados = end + 1
            if size > 20 * 1024 * 1024 and enviados % (20 * 1024 * 1024) < _CHUNK:
                pct = 100.0 * enviados / size
                log(
                    "upload",
                    "running",
                    f"{local.name} — {pct:.0f}% ({enviados // (1024 * 1024)} MB)",
                )
            if resp is not None and resp.status_code in (200, 201):
                return resp.json()
    if resp is not None and resp.status_code in (200, 201):
        return resp.json()
    raise RuntimeError(f"Upload incompleto de {local.name}")


def _upload_arquivo_graph(
    *,
    token: str,
    drive_id: str,
    pasta_remota: str,
    local: Path,
    log: LogFn,
) -> dict:
    size = local.stat().st_size
    log(
        "upload",
        "running",
        f"{local.name} → {pasta_remota}/ ({size / (1024 * 1024):.1f} MB) [Graph]",
    )
    if size <= _LIMITE_PUT_BYTES:
        info = _upload_pequeno_graph(
            token=token,
            drive_id=drive_id,
            pasta_remota=pasta_remota,
            local=local,
        )
    else:
        info = _upload_grande_graph(
            token=token,
            drive_id=drive_id,
            pasta_remota=pasta_remota,
            local=local,
            log=log,
        )
    web = (info or {}).get("webUrl") or ""
    log("upload", "ok", f"{local.name} enviado" + (f" | {web}" if web else ""))
    return info or {}


# ---------------------------------------------------------------------------
# Modo USER (Office365 REST + usuário/senha)
# ---------------------------------------------------------------------------


def _ctx_usuario():
    from office365.sharepoint.client_context import ClientContext

    user = (os.getenv("SHAREPOINT_USER") or "").strip()
    password = (os.getenv("SHAREPOINT_PASSWORD") or "").strip()
    client_id = (os.getenv("SHAREPOINT_CLIENT_ID") or "").strip()
    tenant = (
        (os.getenv("SHAREPOINT_TENANT_ID") or "").strip()
        or (os.getenv("SHAREPOINT_TENANT") or "").strip()
        or "jtexpress.com.br"
    )
    if not user or not password:
        raise RuntimeError("SHAREPOINT_USER / SHAREPOINT_PASSWORD ausentes")
    if not client_id:
        raise RuntimeError(
            "Microsoft desativou login legado só com usuário/senha no SharePoint Online. "
            "Crie um App Registration (tipo público) no Entra ID, copie o Application (client) ID "
            "para SHAREPOINT_CLIENT_ID, habilite 'Allow public client flows' e "
            "(se possível) permita ROPC. Ou use TENANT+CLIENT+SECRET (app confidencial)."
        )
    # API nova da lib: tenant + client_id + user + password
    return ClientContext(_site_url()).with_username_and_password(
        tenant, client_id, user, password
    )


def _upload_arquivo_user(
    *,
    pasta_remota: str,
    local: Path,
    log: LogFn,
) -> dict:
    size = local.stat().st_size
    folder_url = _server_relative_folder(pasta_remota)
    log(
        "upload",
        "running",
        f"{local.name} → {pasta_remota}/ ({size / (1024 * 1024):.1f} MB) [user]",
    )
    ctx = _ctx_usuario()
    folder = ctx.web.get_folder_by_server_relative_url(folder_url)

    # garante que a pasta existe (falha clara se o caminho estiver errado)
    ctx.load(folder)
    ctx.execute_query()

    chunk = 1024 * 1024 * 3  # 3 MB

    def _progress(offset: int) -> None:
        if size > 20 * 1024 * 1024 and offset % (20 * 1024 * 1024) < chunk:
            pct = 100.0 * offset / max(size, 1)
            log(
                "upload",
                "running",
                f"{local.name} — {pct:.0f}% ({offset // (1024 * 1024)} MB)",
            )

    if size <= 3 * 1024 * 1024:
        with local.open("rb") as fh:
            uploaded = folder.upload_file(local.name, fh.read()).execute_query()
    else:
        uploaded = folder.files.create_upload_session(
            str(local), chunk, _progress
        ).execute_query()

    web = getattr(uploaded, "serverRelativeUrl", None) or folder_url
    log("upload", "ok", f"{local.name} enviado | {web}")
    return {"serverRelativeUrl": web, "name": local.name, "size": size}


# ---------------------------------------------------------------------------
# Orquestração
# ---------------------------------------------------------------------------


def _arquivos_locais_d1(
    root: Path, destino: DestinoSharepoint, dia: date
) -> list[Path]:
    return finais_do_dia(root / destino.pasta_local, destino.prefixo_arquivo, dia)


def enviar_d1(
    *,
    sharepoint_root: Path,
    agora: datetime | None = None,
    log: LogFn | None = None,
) -> dict[str, Any]:
    """Envia só o arquivo de d-1 para o SharePoint.

    Ordem:
      1) modo sync/auto → copia para pasta OneDrive sincronizada (sem API)
      2) senão → API Graph (app) ou user+client_id
    """
    log = log or _noop
    agora = agora or datetime.now()
    dia = calcular_janela(agora=agora, meses=1).fim  # d-1

    upload_mode = (os.getenv("SHAREPOINT_UPLOAD_MODE") or "sync").strip().lower()
    if upload_mode in {"sync", "local", "onedrive", "auto"}:
        from src.reports.sla_clientes.sharepoint.sync_local import (
            enviar_d1_sync,
            sync_habilitado,
        )

        if sync_habilitado():
            return enviar_d1_sync(
                sharepoint_root=sharepoint_root, agora=agora, log=log
            )
        if upload_mode != "auto":
            log(
                "upload",
                "ok",
                "Sync pedido mas OneDrive J&T / pastas não encontrados",
            )
            return {
                "habilitado": False,
                "modo": "sync",
                "dia": dia.isoformat(),
                "envios": [],
                "erros": [{"erro": "onedrive_nao_encontrado"}],
            }

    modo = _modo_auth()

    if modo is None:
        log(
            "upload",
            "ok",
            "Upload desligado (SHAREPOINT_UPLOAD_ENABLED=false "
            "ou credenciais/pastas sync ausentes)",
        )
        return {
            "habilitado": False,
            "modo": None,
            "dia": dia.isoformat(),
            "envios": [],
            "erros": [],
        }

    log(
        "upload",
        "running",
        f"Auth modo={modo} (d-1={dia.isoformat()}) → {_site_url()}",
    )

    token = None
    drive_id = None
    if modo == "app":
        token = _token_app()
        _site_id, drive_id = _resolver_drive(token)
        log("upload", "ok", f"Drive Graph ok (id=…{drive_id[-8:]})")
    else:
        # valida login cedo
        ctx = _ctx_usuario()
        web = ctx.web
        ctx.load(web, ["Title", "ServerRelativeUrl"])
        ctx.execute_query()
        log(
            "upload",
            "ok",
            f"Login user ok — site '{web.properties.get('Title')}'",
        )

    envios: list[dict[str, Any]] = []
    erros: list[dict[str, Any]] = []

    for dest in destinos_upload():
        locais = _arquivos_locais_d1(sharepoint_root, dest, dia)
        if not locais:
            msg = (
                f"{dest.chave} | {dia.isoformat()} — arquivo local ausente "
                f"em {dest.pasta_local}/"
            )
            log("upload", "running", msg)
            erros.append({"chave": dest.chave, "erro": "arquivo_local_ausente"})
            continue
        for local in locais:
            try:
                if modo == "app":
                    assert token and drive_id
                    info = _upload_arquivo_graph(
                        token=token,
                        drive_id=drive_id,
                        pasta_remota=dest.pasta_remota,
                        local=local,
                        log=log,
                    )
                    web = (info or {}).get("webUrl")
                else:
                    info = _upload_arquivo_user(
                        pasta_remota=dest.pasta_remota,
                        local=local,
                        log=log,
                    )
                    web = (info or {}).get("serverRelativeUrl")
                envios.append(
                    {
                        "chave": dest.chave,
                        "arquivo": local.name,
                        "pasta_remota": dest.pasta_remota,
                        "webUrl": web,
                        "size": local.stat().st_size,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                log(
                    "upload",
                    "error",
                    f"{dest.chave}: {type(exc).__name__}: {exc}",
                )
                erros.append(
                    {
                        "chave": dest.chave,
                        "arquivo": local.name,
                        "erro": f"{type(exc).__name__}: {exc}",
                    }
                )

    log(
        "upload",
        "ok" if not erros else "error",
        f"Upload d-1: {len(envios)} ok, {len(erros)} erro(s)",
    )
    return {
        "habilitado": True,
        "modo": modo,
        "dia": dia.isoformat(),
        "envios": envios,
        "erros": erros,
    }
