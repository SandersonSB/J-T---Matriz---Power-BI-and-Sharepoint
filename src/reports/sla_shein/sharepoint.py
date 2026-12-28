"""Copia para os atalhos só o dia que a pasta ainda não cobre.

O arquivo local passa na mesma validação do download antes da cópia.
A cópia só conta se o arquivo ficou na pasta. No fim grava o veredito,
relê a pasta e o OneDrive, e alivia o Power BI se o modelo passar do teto.
Não substitui arquivo que já está lá.
Dia zerado fica só na pasta local e não sobe.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from src.reports.base import BaseReport
from src.reports.sla_clientes.sharepoint.sync_local import (
    _bytes_descompactados,
    _mover_para_backup,
    aguardar_sync_arquivos,
    classificar_sync,
    sync_no_fim,
    data_mais_antiga_no_nome,
    limite_power_bi_pro,
    sync_habilitado,
)
from src.reports.sla_shein.comum import (
    copiar_para_atalho,
    faixa_ativa,
    modelo,
    salvar_execucao,
)
from src.reports.sla_shein.plano import (
    PREFIXO_ENTREGAS,
    PREFIXO_HANDOVER,
    PREFIXO_REMESSAS,
    arquivo_local,
    nomes_fora_do_padrao,
    pasta_backup_shein,
    nome_arquivo_atalho,
    nome_que_cobre,
    pastas_shein,
    periodo_do_nome,
)
from src.reports.sla_shein.entregas import bipagens_aguardando
from src.reports.sla_shein.transformar import (
    coluna_data_preenchida,
    dia_zerado,
    validar_dia,
    validar_layout,
)

# 14/12/2026: o Power BI recusou a Shein. As três pastas somavam 26927 MB
# descompactados e a conta do SLA Shopee (1038/44006) dizia 635 MB, então
# o alívio não movia nada. Essa proporção trata aquele volume como o teto.
_SHEIN_TETO_MODELO_MB = 1024
_SHEIN_TETO_DESCOMPACTADO_MB = 26927
_SHEIN_FOLGA_MB = 100


def estimar_modelo_shein_mb(descompactado_bytes: int) -> float:
    """MB do modelo Shein. Não usa a proporção do Relatório SLA."""
    descompactado_mb = descompactado_bytes / (1024 * 1024)
    return descompactado_mb * _SHEIN_TETO_MODELO_MB / _SHEIN_TETO_DESCOMPACTADO_MB


class SlaSheinSharepoint(BaseReport):
    requires_login = False

    def __init__(self, name: str, data_dir: Path | str) -> None:
        super().__init__(name=name, data_dir=data_dir)
        self.output_dir = self.data_dir / "sla_shein" / "sharepoint"
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _log(self, step: str, status: str, message: str = "") -> None:
        print(f"[shein_sharepoint] {step}={status} {message}".strip(), flush=True)
        logger = getattr(self, "_run_logger", None)
        if logger is not None:
            try:
                logger.log(report=self.name, step=step, status=status, message=message)
            except Exception:  # noqa: BLE001
                pass

    def prepare(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def download(self) -> dict[str, Any]:
        pastas = pastas_shein()
        inicio, fim = faixa_ativa()
        copiados: list[str] = []
        ausentes: list[dict[str, str]] = []
        recusados: list[dict[str, Any]] = []
        cobertos: list[dict[str, str]] = []
        vereditos: list[dict[str, Any]] = []
        fora: dict[str, list[str]] = {}
        adiados: set[tuple[str, str]] = set()
        self._log("plano", "ok", f"faixa {inicio:%d/%m} a {fim:%d/%m}")
        for prefixo in (PREFIXO_ENTREGAS, PREFIXO_REMESSAS, PREFIXO_HANDOVER):
            destino = pastas[prefixo]
            colunas, aba, coluna_data = modelo(prefixo)
            ignorados = nomes_fora_do_padrao(destino, prefixo)
            fora[prefixo] = ignorados
            if ignorados:
                amostra = ", ".join(ignorados[:6])
                if len(ignorados) > 6:
                    amostra += f" e mais {len(ignorados) - 6}"
                self._log(
                    "plano",
                    "ok",
                    f"{destino.name} | ignorados, fora do padrão Query: {amostra}",
                )
            dia = inicio
            while dia <= fim:
                nome_pronto = nome_que_cobre(destino, dia)
                if nome_pronto:
                    caminho = destino / nome_pronto
                    if caminho.is_file() and caminho.stat().st_size >= 1000:
                        # O arquivo já foi conferido no dia em que entrou.
                        # Abrir de novo o xlsx do atalho (OneDrive) relê dezenas
                        # de MB e segurou a fila por horas na madrugada de 07/12.
                        cobertos.append(
                            {
                                "prefixo": prefixo,
                                "dia": dia.isoformat(),
                                "arquivo": nome_pronto,
                            }
                        )
                        vereditos.append(
                            self._veredito(
                                prefixo,
                                dia,
                                True,
                                f"já estava na pasta — {nome_pronto}",
                            )
                        )
                        self._log(
                            "plano",
                            "ok",
                            f"{destino.name} {dia:%d/%m} já tem {nome_pronto} "
                            f"({caminho.stat().st_size} bytes); sem reler",
                        )
                        dia += timedelta(days=1)
                        continue
                        recusados.append(
                            {
                                "prefixo": prefixo,
                                "dia": dia.isoformat(),
                                "erros": erros_existente,
                            }
                        )
                        vereditos.append(
                            self._veredito(
                                prefixo,
                                dia,
                                False,
                                "já estava na pasta e a validação recusou: "
                                + " | ".join(erros_existente),
                            )
                        )
                        self._log("upload", "error", " | ".join(erros_existente))
                        dia += timedelta(days=1)
                        continue
                    self._log(
                        "plano",
                        "error",
                        f"{destino.name} {dia:%d/%m} o nome {nome_pronto} não é um arquivo válido",
                    )
                local = arquivo_local(self.data_dir, prefixo, dia)
                nome = nome_arquivo_atalho(prefixo, dia)
                if prefixo == PREFIXO_ENTREGAS and bipagens_aguardando(self.data_dir, dia):
                    adiados.add((prefixo, dia.isoformat()))
                    vereditos.append(
                        self._veredito(
                            prefixo,
                            dia,
                            True,
                            "aguardando as fatias das bipagens; o depósito entra quando o dia fechar",
                        )
                    )
                    self._log(
                        "upload",
                        "running",
                        f"{dia:%d/%m} bipagens ainda não fecharam; Gestão e Handover seguem",
                    )
                    dia += timedelta(days=1)
                    continue
                erros = validar_dia(local, dia, colunas, aba, coluna_data)
                if erros:
                    if not local.is_file():
                        ausentes.append(
                            {"prefixo": prefixo, "dia": dia.isoformat(), "nome": nome}
                        )
                    else:
                        recusados.append(
                            {
                                "prefixo": prefixo,
                                "dia": dia.isoformat(),
                                "erros": erros,
                            }
                        )
                    vereditos.append(
                        self._veredito(prefixo, dia, False, "não depositado — " + " | ".join(erros))
                    )
                    self._log("upload", "error", " | ".join(erros))
                    dia += timedelta(days=1)
                    continue
                if dia_zerado(local, aba):
                    # Grade vazia confirmada fica só na pasta local.
                    # Sem linha, o arquivo não entra no SharePoint.
                    vereditos.append(
                        self._veredito(
                            prefixo,
                            dia,
                            True,
                            f"zerado na pasta local — {local.name}; não sobe",
                        )
                    )
                    self._log(
                        "upload",
                        "ok",
                        f"{destino.name} {dia:%d/%m} zerado em {local.name}; não sobe",
                    )
                    dia += timedelta(days=1)
                    continue
                self._log(
                    "upload",
                    "running",
                    f"Copiando {nome} ({local.stat().st_size} bytes) para {destino.name}",
                )
                alvo = copiar_para_atalho(local, destino, nome)
                mesmo_tamanho = (
                    alvo.is_file() and alvo.stat().st_size == local.stat().st_size
                )
                conferencia = [] if mesmo_tamanho else [
                    f"{nome} não ficou em {destino.name} com o mesmo tamanho do arquivo local"
                ]
                if conferencia or not alvo.is_file():
                    falha = conferencia or [f"{nome} não ficou em {destino.name}"]
                    recusados.append(
                        {"prefixo": prefixo, "dia": dia.isoformat(), "erros": falha}
                    )
                    vereditos.append(
                        self._veredito(prefixo, dia, False, "não depositado — " + " | ".join(falha))
                    )
                    self._log("upload", "error", " | ".join(falha))
                    dia += timedelta(days=1)
                    continue
                copiados.append(str(alvo))
                nota = self._nota_data(local, aba, coluna_data)
                vereditos.append(
                    self._veredito(
                        prefixo,
                        dia,
                        True,
                        f"depositado — {alvo.name} ({alvo.stat().st_size} bytes){nota}",
                    )
                )
                self._log(
                    "upload",
                    "ok",
                    f"{alvo.name} conferido em {destino.name} ({alvo.stat().st_size} bytes)",
                )
                dia += timedelta(days=1)

        sync: dict[str, Any] = {"ok": True, "synced": [], "pending": [], "errors": []}
        if copiados and sync_habilitado() and sync_no_fim():
            self._log(
                "sync",
                "running",
                f"{len(copiados)} arquivo(s) copiado(s). "
                "A espera do OneDrive fica para o fim, depois de todos os downloads.",
            )
            sync = {
                "ok": True,
                "synced": [],
                "pending": list(copiados),
                "errors": [],
                "adiado": True,
            }
        elif copiados and sync_habilitado():
            sync = aguardar_sync_arquivos([Path(p) for p in copiados], log=self._log)
        elif copiados:
            self._log("sync", "running", "Sync local desligado — arquivo só copiado")

        segunda = self._segunda_verificacao(pastas, inicio, fim, adiados)
        power = self._aliviar_power_bi()
        self._gravar_validacao(vereditos, fora, segunda, power)
        resultado = {
            "copiados": copiados,
            "ausentes": ausentes,
            "cobertos": cobertos,
            "recusados": recusados,
            "vereditos": vereditos,
            "segunda_verificacao": segunda,
            "power_bi": power,
            "sync": {
                "ok": bool(sync.get("ok")),
                "synced": sync.get("synced") or [],
                "pending": [str(p) for p in (sync.get("pending") or [])],
                "errors": sync.get("errors") or [],
            },
            "resumo": {
                "copiados": len(copiados),
                "ausentes": len(ausentes),
                "cobertos": len(cobertos),
                "recusados": len(recusados),
                "sync_ok": bool(sync.get("ok")),
                "segunda_ok": all(item["ok"] for item in segunda),
            },
        }
        exigir_nuvem = (os.getenv("SHAREPOINT_SYNC_REQUIRE_OK", "true") or "true").lower() in {
            "1",
            "true",
            "yes",
            "sim",
        }
        pasta_falhou = not all(item["ok"] for item in segunda)
        nuvem_falhou = sync_habilitado() and exigir_nuvem and pasta_falhou
        if ausentes or recusados or not sync.get("ok") or nuvem_falhou:
            partes: list[str] = []
            if ausentes:
                partes.append(
                    "sem relatório para depositar: "
                    + ", ".join(f"{a['prefixo']} {a['dia']}" for a in ausentes)
                )
            if recusados:
                partes.append(
                    "validação recusou: "
                    + "; ".join(e for item in recusados for e in item["erros"])
                )
            if not sync.get("ok"):
                partes.append("a cópia não sincronizou no SharePoint")
            if nuvem_falhou:
                partes.append("a segunda verificação não confirmou o arquivo na nuvem")
            raise RuntimeError("Depósito não fechou. " + " | ".join(partes))
        return resultado

    @staticmethod
    def _veredito(prefixo: str, dia: Any, ok: bool, detalhe: str) -> dict[str, Any]:
        return {
            "prefixo": prefixo,
            "dia": dia.isoformat(),
            "ok": ok,
            "detalhe": detalhe,
        }

    @staticmethod
    def _conferir_existente(
        caminho: Path,
        dia: Any,
        colunas: tuple[str, ...],
        aba: str,
        coluna_data: str | None,
    ) -> list[str]:
        periodo = periodo_do_nome(caminho.name, dia.year)
        if periodo and periodo[0] != periodo[1]:
            return validar_layout(caminho, colunas, aba)
        return validar_dia(caminho, dia, colunas, aba, coluna_data)

    @staticmethod
    def _nota_data(caminho: Path, aba: str, coluna_data: str | None) -> str:
        if coluna_data != "Tempo de digitação" or not caminho.is_file():
            return ""
        if coluna_data_preenchida(caminho, aba, coluna_data):
            return ""
        return " Tempo de digitação ainda não veio no export."

    def _segunda_verificacao(
        self,
        pastas: dict[str, Path],
        inicio: Any,
        fim: Any,
        adiados: set[tuple[str, str]] | None = None,
    ) -> list[dict[str, Any]]:
        """Relê a pasta e, com o sync ligado, o status do OneDrive."""
        self._log("validacao", "running", "SEGUNDA VERIFICAÇÃO — relendo as pastas de destino")
        linhas: list[dict[str, Any]] = []
        sync = sync_habilitado()
        adiados = adiados or set()
        for prefixo, pasta in pastas.items():
            dia = inicio
            while dia <= fim:
                if (prefixo, dia.isoformat()) in adiados:
                    detalhe = "aguardando as fatias das bipagens; a nuvem desse dia fica para o fim"
                    self._log("validacao", "running", f"2ª {prefixo} {dia:%d/%m}: aguardando — {detalhe}")
                    linhas.append(
                        {
                            "prefixo": prefixo,
                            "dia": dia.isoformat(),
                            "ok": True,
                            "detalhe": detalhe,
                        }
                    )
                    dia += timedelta(days=1)
                    continue
                nome = nome_que_cobre(pasta, dia)
                caminho = pasta / nome if nome else None
                if caminho is None or not caminho.is_file():
                    local = arquivo_local(self.data_dir, prefixo, dia)
                    _colunas, aba, _coluna_data = modelo(prefixo)
                    if dia_zerado(local, aba):
                        detalhe = (
                            f"zerado na pasta local — {local.name}; "
                            f"não sobe para {pasta.name}"
                        )
                        ok = True
                    else:
                        detalhe = (
                            f"nenhum arquivo no padrão Query cobre {dia:%d/%m} em {pasta.name}"
                        )
                        ok = False
                elif not sync:
                    detalhe = f"arquivo está na pasta — {caminho.name}. Sync desligado"
                    ok = True
                else:
                    estado, info = classificar_sync(caminho)
                    detalhe = f"{caminho.name} — nuvem={estado} ({info})"
                    if sync_no_fim():
                        ok = True
                        if estado == "synced":
                            detalhe = "já está na pasta e na nuvem — " + detalhe
                        else:
                            detalhe = (
                                "já está na pasta; a nuvem fica para o fim — " + detalhe
                            )
                    else:
                        ok = estado == "synced"
                        if ok:
                            detalhe = "confirmado na pasta e na nuvem — " + detalhe
                        else:
                            detalhe = (
                                "arquivo está na pasta, mas o OneDrive não confirmou na nuvem — "
                                + detalhe
                            )
                verbo = "confirmado" if ok else "pendente"
                self._log("validacao", "ok" if ok else "error", f"2ª {prefixo} {dia:%d/%m}: {verbo} — {detalhe}")
                linhas.append(
                    {
                        "prefixo": prefixo,
                        "dia": dia.isoformat(),
                        "ok": ok,
                        "detalhe": detalhe,
                    }
                )
                dia += timedelta(days=1)
        faltas = sum(1 for item in linhas if not item["ok"])
        self._log(
            "validacao",
            "ok" if faltas == 0 else "error",
            f"2ª VERIFICAÇÃO: {len(linhas) - faltas} confirmado(s), {faltas} pendente(s).",
        )
        return linhas

    def _aliviar_power_bi(self) -> dict[str, Any]:
        """Depois do depósito, mede as três pastas e tira o dia mais antigo das três.

        A conta é a da recusa de 14/12, não a do Relatório SLA. Para 100 MB
        antes de 1024. Não tira dia da faixa que esta execução acabou de cobrir,
        senão o próximo depósito devolve o arquivo.
        """
        limite = limite_power_bi_pro()
        alvo = max(1.0, limite - _SHEIN_FOLGA_MB)
        inicio_faixa, _fim_faixa = faixa_ativa()
        backup = pasta_backup_shein()
        medidos: list[tuple[Path, int, Any]] = []
        por_pasta: dict[str, int] = {}
        descompactado = 0
        for prefixo, pasta in pastas_shein().items():
            self._log("validacao", "running", f"Power BI Pro: medindo {pasta.name}")
            soma = 0
            if pasta.is_dir():
                for arq in pasta.iterdir():
                    if not arq.is_file() or arq.name.startswith("~$") or arq.name.lower() == "desktop.ini":
                        continue
                    if arq.suffix.lower() not in {".xlsx", ".xls", ".csv"}:
                        continue
                    tamanho = _bytes_descompactados(arq)
                    soma += tamanho
                    medidos.append((arq, tamanho, data_mais_antiga_no_nome(arq.name)))
            por_pasta[prefixo] = soma
            descompactado += soma
        modelo = estimar_modelo_shein_mb(descompactado)
        self._log(
            "validacao",
            "running" if modelo > alvo else "ok",
            "Power BI Pro: "
            + ", ".join(f"{chave}={n / (1024 * 1024):.0f} MB" for chave, n in por_pasta.items())
            + f" — modelo estimado {modelo:.0f} MB, limite {limite:.0f} MB, paro em {alvo:.0f} MB",
        )
        movidos: list[str] = []

        def _resultado(*, dentro: bool) -> dict[str, Any]:
            return {
                "modelo_mb": modelo,
                "limite_mb": limite,
                "movidos": movidos,
                "dentro": dentro,
            }

        if modelo <= alvo:
            return _resultado(dentro=True)
        if not backup.is_dir():
            self._log(
                "validacao",
                "error",
                f"Power BI Pro: acima do limite e a pasta SLA Shein - Backup não existe: {backup}",
            )
            return _resultado(dentro=False)
        while modelo > alvo:
            candidatos = [
                (arq, dia)
                for arq, _n, dia in medidos
                if dia is not None and dia < inicio_faixa
            ]
            if not candidatos:
                self._log(
                    "validacao",
                    "error",
                    f"Power BI Pro: modelo estimado ainda {modelo:.0f} MB. "
                    f"Os dias de {inicio_faixa:%d/%m} em diante ficam, porque são a faixa do depósito.",
                )
                break
            antiga = min(dia for _arq, dia in candidatos)
            grupo = [arq for arq, dia in candidatos if dia == antiga]
            for arq in grupo:
                tamanho = next(n for caminho, n, _dia in medidos if caminho == arq)
                try:
                    destino = _mover_para_backup(arq, backup)
                except OSError as exc:
                    self._log("validacao", "error", f"Power BI Pro: não moveu {arq.name} ({exc})")
                    return _resultado(dentro=False)
                descompactado -= tamanho
                modelo = estimar_modelo_shein_mb(descompactado)
                medidos = [item for item in medidos if item[0] != arq]
                movidos.append(arq.name)
                self._log("validacao", "ok", f"Power BI Pro: {arq.name} → SLA Shein - Backup")
            self._log(
                "validacao",
                "ok" if modelo <= alvo else "running",
                f"Power BI Pro: depois da mudança, modelo estimado {modelo:.0f} MB",
            )
        return _resultado(dentro=modelo <= limite)

    def _gravar_validacao(
        self,
        vereditos: list[dict[str, Any]],
        fora: dict[str, list[str]],
        segunda: list[dict[str, Any]],
        power: dict[str, Any],
    ) -> Path:
        linhas = [
            "Validação da atualização SharePoint SHEIN",
            datetime.now().strftime("%d/%m/%Y %H:%M"),
            "",
        ]
        for item in vereditos:
            verbo = "êxito" if item["ok"] else "sem êxito"
            linhas.append(f"{item['dia'][8:10]}/{item['dia'][5:7]} {item['prefixo']} — {verbo}")
            linhas.append(f"  {item['detalhe']}")
            ignorados = fora.get(item["prefixo"]) or []
            if ignorados:
                linhas.append("  ignorados, fora do padrão Query: " + ", ".join(ignorados[:6]))
            linhas.append("")
            self._log(
                "validacao",
                "ok" if item["ok"] else "error",
                f"{item['dia'][8:10]}/{item['dia'][5:7]} {item['prefixo']}: {verbo} — {item['detalhe']}",
            )
        ok_n = sum(1 for item in vereditos if item["ok"])
        falha_n = len(vereditos) - ok_n
        linhas.extend(["RESUMO", f"  {ok_n} com êxito", f"  {falha_n} sem êxito", ""])
        self._log(
            "validacao",
            "ok" if falha_n == 0 else "error",
            f"RESUMO: {ok_n} com êxito, {falha_n} sem êxito.",
        )
        linhas.extend(["SEGUNDA VERIFICAÇÃO", datetime.now().strftime("%d/%m/%Y %H:%M"), ""])
        for item in segunda:
            verbo = "confirmado" if item["ok"] else "pendente"
            linhas.append(f"{item['prefixo']} {item['dia'][8:10]}/{item['dia'][5:7]} — {verbo}")
            linhas.append(f"  {item['detalhe']}")
            linhas.append("")
        faltas = sum(1 for item in segunda if not item["ok"])
        linhas.extend(
            [
                "RESUMO DA SEGUNDA VERIFICAÇÃO",
                f"  {len(segunda) - faltas} confirmado(s) na pasta",
                f"  {faltas} pendente(s) ou faltando",
                "",
                "POWER BI PRO",
                f"Limite do modelo: {float(power.get('limite_mb') or 0):.0f} MB",
                f"Modelo estimado das pastas SHEIN: {float(power.get('modelo_mb') or 0):.0f} MB",
            ]
        )
        movidos = list(power.get("movidos") or [])
        if movidos:
            linhas.append("Enviado para SLA Shein - Backup:")
            linhas.extend(f"  {nome}" for nome in movidos)
        elif power.get("dentro"):
            linhas.append("Dentro do limite. Nada foi para o SLA Shein - Backup.")
        else:
            linhas.append("Acima do limite. O dia mais novo ficou na pasta.")
        texto = "\n".join(linhas).rstrip() + "\n"
        atual = self.output_dir / "validacao_atual.txt"
        selo = datetime.now().strftime("%Y%m%d_%H%M%S")
        atual.write_text(texto, encoding="utf-8")
        (self.output_dir / f"validacao_{selo}.txt").write_text(texto, encoding="utf-8")
        logger = getattr(self, "_run_logger", None)
        pasta_log = getattr(logger, "txt_path", None)
        if pasta_log is not None:
            try:
                Path(pasta_log).with_name("validacao_atual.txt").write_text(texto, encoding="utf-8")
            except OSError:
                pass
        self._log("validacao", "ok", f"TXT: {atual}")
        return atual

    def save(self, payload: Any) -> Path:
        alvo = salvar_execucao(self.output_dir, payload)
        resumo = (payload or {}).get("resumo") or {}
        self._log(
            "save",
            "ok",
            f"copiados={resumo.get('copiados')} ausentes={resumo.get('ausentes')} "
            f"cobertos={resumo.get('cobertos')}",
        )
        return alvo
