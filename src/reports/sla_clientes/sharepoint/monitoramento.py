"""SLA Clientes · SharePoint — consolida local + upload d-1.

Roda por último na Produção (sem browser):
  1) consolida em data/sla_clientes/Sharepoint SLA Clientes/<relatorio>/
  2) envia só d-1 para as pastas do site SLA (Graph API)
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

from src.reports.base import BaseReport
from src.reports.sla_clientes.armazenamento import calcular_janela
from src.reports.sla_clientes.sharepoint.colunas import (
    COLUNAS_CONCLUSAO_DESTINO,
    COLUNAS_PACOTE_DESTINO,
    COLUNAS_TAXA_DESTINO,
    COLUNAS_TICKETS_DESTINO,
    FILTROS_TAXA,
)
from src.reports.sla_clientes.sharepoint.consolidar import (
    examinar_colunas_jms,
    finais_do_dia,
    linhas_colunas_jms,
    nome_arquivo_dia,
    problemas_relatorio_dia,
    problemas_taxa_dia,
    resumo_colunas_jms,
    rodar_consolidacao,
)
from src.reports.sla_clientes.sharepoint.sync_local import (
    aliviar_power_bi_pro,
    arquivos_do_dia,
    classificar_sync,
    dia_local_zerado,
    dias_para_atualizar,
    dias_validacao,
    nomes_fora_do_padrao,
    pastas_sync_padrao,
    sync_no_fim,
    ultimo_dia_coberto,
)
from src.reports.sla_clientes.sharepoint.upload import enviar_d1


class SlaClientesSharepoint(BaseReport):
    TEMA = "SLA Clientes"
    SUBTEMA = "sharepoint_consolidacao"
    requires_login = False

    def __init__(self, name: str, data_dir: Path | str) -> None:
        super().__init__(name=name, data_dir=data_dir)
        self.sla_root = self.data_dir / "sla_clientes"
        self.output_dir = self.sla_root / "Sharepoint SLA Clientes"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._resultado: dict[str, Any] | None = None

    def _log(self, step: str, status: str, message: str = "") -> None:
        logger = getattr(self, "_run_logger", None) or getattr(self, "logger", None)
        if logger is not None:
            try:
                logger.log(report=self.name, step=step, status=status, message=message)
                return
            except Exception:  # noqa: BLE001
                pass
        print(f"[sharepoint] {step}={status} {message}".strip(), flush=True)

    def prepare(self) -> None:
        # Não exige login/Chrome — só arquivos locais (roda DEPOIS dos 3 meses)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._log(
            "prepare",
            "ok",
            f"STEP SharePoint — consolidar + upload d-1 → {self.output_dir}",
        )

    def download(self) -> dict[str, Any]:
        try:
            max_dias = int(os.getenv("SLA_SHAREPOINT_MAX_DIAS", "0") or "0")
        except ValueError:
            max_dias = 0
        agora = datetime.now()
        dias_alvo = None
        if max_dias == 1:
            ate = calcular_janela(agora=agora, meses=1).fim
            conjunto: set = set()
            for chave, pasta in pastas_sync_padrao().items():
                ultimo = ultimo_dia_coberto(pasta, ate, chave)
                falta = dias_para_atualizar(pasta, ate, chave)
                conjunto.update(falta)
                self._log(
                    "plano",
                    "ok",
                    f"{chave} | padrão até "
                    f"{ultimo.strftime('%d/%m') if ultimo else 'nenhum arquivo nosso'}"
                    f" → "
                    + (
                        ", ".join(d.strftime("%d/%m") for d in falta)
                        if falta
                        else "nada a depositar"
                    ),
                )
                fora = nomes_fora_do_padrao(pasta, chave)
                if fora:
                    amostra = ", ".join(fora[:6])
                    if len(fora) > 6:
                        amostra += f" e mais {len(fora) - 6}"
                    self._log(
                        "plano",
                        "ok",
                        f"{chave} | ignorados, fora do padrão "
                        f"{chave} - DD-MM-AAAA_DD-MM-AAAA.xlsx: {amostra}",
                    )
            dias_alvo = sorted(conjunto)
        self._log(
            "download",
            "running",
            "Consolidando → pacote | conclusao | taxa | Ticket_e_Ressarcimento"
            + (f" [DEV max_dias={max_dias}]" if max_dias > 1 else ""),
        )
        resultado = rodar_consolidacao(
            sla_root=self.sla_root,
            agora=agora,
            max_dias=0 if dias_alvo is not None else max_dias,
            dias_alvo=dias_alvo,
            log=self._log,
        )
        incompletos = (resultado.get("taxa_cumprimento_prazo") or {}).get(
            "incompletos"
        ) or []
        if incompletos:
            texto = "; ".join(
                f"{item.get('dia')} faltam {', '.join(item.get('filtros') or [])}"
                for item in incompletos
            )
            self._log(
                "upload",
                "error",
                "Não subo no SharePoint: a taxa não está completa ("
                + texto
                + "). Nenhum relatório desse dia sai daqui.",
            )
            raise RuntimeError(
                "SharePoint não recebe dia com a taxa incompleta: " + texto
            )
        self._log(
            "download",
            "ok",
            f"Local ok — pacote={resultado['pacote_problematico']} "
            f"conclusao={resultado['conclusao_sistema']} "
            f"taxa={resultado['taxa_cumprimento_prazo']} "
            f"tickets={resultado['Ticket_e_Ressarcimento']}",
        )

        # Upload só d-1 (automação 24h) — modo sync espera OneDrive terminar
        upload = enviar_d1(
            sharepoint_root=self.output_dir,
            agora=agora,
            log=self._log,
        )
        resultado = dict(resultado)
        resultado["upload"] = upload
        resultado["validacao"] = self._validar_fim(resultado, upload, agora)
        resultado["segunda_verificacao"] = self._segunda_verificacao(upload, agora)
        resultado["power_bi"] = self._aliviar_power_bi()
        exigir = (
            os.getenv("SHAREPOINT_SYNC_REQUIRE_OK", "true") or "true"
        ).lower() in {"1", "true", "yes", "sim"}
        segunda_falhou = any(
            not item.get("ok") for item in resultado["segunda_verificacao"]
        )
        if upload.get("habilitado") and upload.get("erros"):
            self._log(
                "upload",
                "error",
                f"Upload/sync com erro(s): {upload['erros']}",
            )
            if exigir:
                raise RuntimeError(
                    "SharePoint/OneDrive ainda não sincronizou todos os arquivos "
                    f"(erros={upload['erros']}). Programa não considera concluído."
                )
        if exigir and segunda_falhou:
            raise RuntimeError(
                "A segunda verificação não confirmou os 3 últimos dias "
                "na pasta. Programa não considera concluído."
            )
        if sync_no_fim():
            self._log(
                "sync",
                "running",
                "Arquivos já estão nas pastas. A confirmação da nuvem fica para o fim.",
            )
        self._resultado = resultado
        return resultado

    def _deposito(
        self,
        upload: dict[str, Any],
        chave: str,
        prefixo: str,
        dia: date,
        pasta_destino: Path,
    ) -> str:
        nome = nome_arquivo_dia(prefixo, dia)
        p1 = nome_arquivo_dia(prefixo, dia, parte=1)
        p2 = nome_arquivo_dia(prefixo, dia, parte=2)
        nomes = {nome, p1, p2}
        falhas = []
        for erro in upload.get("erros") or []:
            arquivo = str(erro.get("arquivo") or "")
            mesmo_dia = erro.get("dia") == dia.isoformat() or arquivo in nomes
            if erro.get("chave") == chave and mesmo_dia:
                falhas.append(str(erro.get("erro") or "erro"))
            elif erro.get("chave") == "sync" and arquivo in nomes:
                falhas.append(str(erro.get("erro") or "sync"))
        if falhas:
            return "não depositado (" + "; ".join(falhas) + ")"
        enviados = {
            item.get("arquivo")
            for item in upload.get("envios") or []
            if item.get("chave") == chave
        }
        if nome in enviados or (p1 in enviados and p2 in enviados):
            return "depositado"
        if pasta_destino.is_dir() and finais_do_dia(pasta_destino, prefixo, dia):
            return "já estava na pasta"
        if dia_local_zerado(self.output_dir, prefixo, prefixo, dia):
            return "zerado na pasta local; não sobe"
        return "não depositado"

    def _validar_fim(
        self,
        resultado: dict[str, Any],
        upload: dict[str, Any],
        agora: datetime,
    ) -> list[dict[str, Any]]:
        """Último bloco do log: um veredito por dia e por relatório.

        Confere os dias desta execução e também os 3 últimos dias até d-1,
        mesmo quando a pasta já tinha o arquivo mais recente.
        """
        ate = calcular_janela(agora=agora, meses=1).fim
        dias_execucao = [date.fromisoformat(d) for d in resultado.get("dias") or []]
        dias = sorted(set(dias_execucao) | set(dias_validacao(ate)))
        root = Path(resultado.get("root") or self.output_dir)
        atalhos = pastas_sync_padrao()
        linhas: list[dict[str, Any]] = []
        self._log("validacao", "running", "VALIDAÇÃO FINAL")
        texto_txt = [
            "Validação da atualização SharePoint",
            datetime.now().strftime("%d/%m/%Y %H:%M"),
            "Dias conferidos: "
            + ", ".join(dia.strftime("%d/%m/%Y") for dia in dias),
            "",
        ]

        for dia in dias:
            rotulo = dia.strftime("%d/%m")
            checagens: list[tuple[str, str, list[str]]] = []

            taxa = problemas_taxa_dia(
                self.sla_root / "taxa_cumprimento_prazo",
                root / "taxa_cumprimento_prazo",
                dia,
            )
            checagens.append(("taxa", "taxa_cumprimento_prazo", taxa))

            pacote_origem = (
                self.sla_root
                / "pacote_problematico"
                / "filtros"
                / "entrega_nivel_i"
                / f"entrega_nivel_i_{dia.isoformat()}.xlsx"
            )
            checagens.append(
                (
                    "pacote",
                    "pacote_problematico",
                    problemas_relatorio_dia(
                        pacote_origem,
                        root / "pacote_problematico",
                        "pacote_problematico",
                        dia,
                        aba="模板",
                        colunas=COLUNAS_PACOTE_DESTINO,
                    ),
                )
            )

            conc_origem = (
                self.sla_root
                / "conclusao_sistema"
                / "filtros"
                / "data_finalizacao"
                / f"data_finalizacao_{dia.isoformat()}.xlsx"
            )
            checagens.append(
                (
                    "conclusao",
                    "conclusao_sistema",
                    problemas_relatorio_dia(
                        conc_origem,
                        root / "conclusao_sistema",
                        "conclusao_sistema",
                        dia,
                        aba="Sheet1",
                        colunas=COLUNAS_CONCLUSAO_DESTINO,
                    ),
                )
            )

            ticket = (
                self.sla_root
                / "ticket_comum"
                / "filtros"
                / "digitacao"
                / f"digitacao_{dia.isoformat()}.xlsx"
            )
            ressarc = (
                self.sla_root
                / "ressarcimento_matriz"
                / "filtros"
                / "data_registro"
                / f"data_registro_{dia.isoformat()}.xlsx"
            )
            origem_ticket = ticket if ticket.exists() else ressarc
            checagens.append(
                (
                    "tickets",
                    "Ticket_e_Ressarcimento",
                    problemas_relatorio_dia(
                        origem_ticket,
                        root / "Ticket_e_Ressarcimento",
                        "Ticket_e_Ressarcimento",
                        dia,
                        aba="Export",
                        colunas=COLUNAS_TICKETS_DESTINO,
                    ),
                )
            )

            analises = {
                "taxa": examinar_colunas_jms(
                    [
                        (
                            fid,
                            self.sla_root
                            / "taxa_cumprimento_prazo"
                            / "filtros"
                            / fid
                            / f"{fid}_{dia.isoformat()}.xlsx",
                        )
                        for fid in FILTROS_TAXA
                    ],
                    COLUNAS_TAXA_DESTINO,
                ),
                "pacote": examinar_colunas_jms(
                    [("entrega_nivel_i", pacote_origem)],
                    COLUNAS_PACOTE_DESTINO,
                ),
                "conclusao": examinar_colunas_jms(
                    [("data_finalizacao", conc_origem)],
                    COLUNAS_CONCLUSAO_DESTINO,
                ),
                "tickets": examinar_colunas_jms(
                    [
                        ("ticket comum", ticket),
                        ("ressarcimento", ressarc),
                    ],
                    COLUNAS_TICKETS_DESTINO,
                    ignorar=["Relatório"],
                ),
            }
            texto_txt.append(f"DIA {rotulo}")
            for nome, chave, problemas in checagens:
                deposito = self._deposito(
                    upload, chave, chave, dia, atalhos.get(chave, Path())
                )
                ok = not problemas and deposito != "não depositado" and not deposito.startswith(
                    "não depositado"
                )
                detalhe = deposito if not problemas else "; ".join(problemas)
                if problemas and deposito.startswith("não depositado"):
                    detalhe = f"{detalhe}; {deposito}"
                aviso = resumo_colunas_jms(analises.get(nome) or [])
                status = "ok" if ok else "error"
                verbo = "êxito" if ok else "sem êxito"
                frase = f"{rotulo} {nome}: {verbo} — {detalhe}"
                if aviso:
                    frase = f"{frase}. {aviso}"
                self._log("validacao", status, frase)
                texto_txt.append(f"  {nome} — {verbo}")
                texto_txt.append(f"    {detalhe}")
                texto_txt.extend(linhas_colunas_jms(analises.get(nome) or []))
                texto_txt.append("")
                linhas.append(
                    {
                        "dia": dia.isoformat(),
                        "relatorio": nome,
                        "ok": ok,
                        "detalhe": frase,
                    }
                )

        ok_n = sum(1 for item in linhas if item["ok"])
        falha_n = len(linhas) - ok_n
        texto_txt.extend(
            [
                "RESUMO",
                f"  {ok_n} com êxito",
                f"  {falha_n} sem êxito",
            ]
        )
        caminho = self._gravar_validacao_txt(texto_txt)
        self._log(
            "validacao",
            "ok" if falha_n == 0 else "error",
            f"RESUMO: {ok_n} com êxito, {falha_n} sem êxito. TXT: {caminho}",
        )
        return linhas

    def _segunda_verificacao(
        self, upload: dict[str, Any], agora: datetime
    ) -> list[dict[str, Any]]:
        """Relê as pastas de destino depois da cópia.

        A validação anterior confia no nome do arquivo. Esta olha de novo
        o que está na pasta e se o OneDrive confirma o arquivo na nuvem.
        """
        ate = calcular_janela(agora=agora, meses=1).fim
        pastas = pastas_sync_padrao()
        envios = upload.get("envios") or []
        dias_base = dias_validacao(ate)
        self._log(
            "validacao",
            "running",
            "SEGUNDA VERIFICAÇÃO — relendo as pastas de destino",
        )
        texto = [
            "",
            "SEGUNDA VERIFICAÇÃO",
            datetime.now().strftime("%d/%m/%Y %H:%M"),
            "Dias que precisam estar na pasta: "
            + ", ".join(dia.strftime("%d/%m/%Y") for dia in dias_base),
            "Relê cada um desses dias na pasta e consulta o status do OneDrive.",
            "",
        ]
        linhas: list[dict[str, Any]] = []
        faltas = 0
        for chave, pasta in pastas.items():
            copiados = [
                str(item.get("arquivo") or "")
                for item in envios
                if item.get("chave") == chave and item.get("arquivo")
            ]
            dias = sorted(set(dias_base) | set(dias_para_atualizar(pasta, ate, chave)))
            if not pasta.is_dir():
                detalhe = f"pasta não encontrada: {pasta}"
                ok = False
                if copiados:
                    detalhe += " | copiado nesta execução: " + ", ".join(copiados)
                else:
                    detalhe += " | nada copiado nesta execução"
                faltas += 1
                frase = f"2ª {chave}: pendente — {detalhe}"
                self._log("validacao", "error", frase)
                texto.append(f"{chave} — pendente")
                texto.append(f"  pasta: {pasta}")
                texto.append(f"  {detalhe}")
                texto.append("")
                linhas.append(
                    {
                        "relatorio": chave,
                        "ok": False,
                        "detalhe": frase,
                        "copiados": copiados,
                    }
                )
                continue
            texto.append(f"{chave}")
            texto.append(f"  pasta: {pasta}")
            for dia in dias:
                ok, detalhe = self._conferir_dia_na_pasta(chave, pasta, dia)
                if copiados and dia == dias[-1]:
                    detalhe += " | copiado nesta execução: " + ", ".join(copiados)
                elif dia == dias[-1]:
                    detalhe += " | nada copiado nesta execução"
                if not ok:
                    faltas += 1
                status = "ok" if ok else "error"
                verbo = "confirmado" if ok else "pendente"
                frase = f"2ª {chave} {dia:%d/%m}: {verbo} — {detalhe}"
                self._log("validacao", status, frase)
                texto.append(f"  {dia:%d/%m} — {verbo}")
                texto.append(f"    {detalhe}")
                linhas.append(
                    {
                        "relatorio": chave,
                        "dia": dia.isoformat(),
                        "ok": ok,
                        "detalhe": frase,
                        "copiados": copiados,
                    }
                )
            texto.append("")

        texto.extend(
            [
                "RESUMO DA SEGUNDA VERIFICAÇÃO",
                f"  {len(linhas) - faltas} confirmado(s) na nuvem",
                f"  {faltas} pendente(s) ou faltando",
            ]
        )
        self._anexar_validacao_txt(texto)
        self._log(
            "validacao",
            "ok" if faltas == 0 else "error",
            f"2ª VERIFICAÇÃO: {len(linhas) - faltas} confirmado(s), {faltas} pendente(s).",
        )
        return linhas

    def _conferir_dia_na_pasta(
        self, chave: str, pasta: Path, dia: date
    ) -> tuple[bool, str]:
        """Um dia da pasta: arquivo completo e OneDrive confirmado na nuvem."""
        if dia_local_zerado(self.output_dir, chave, chave, dia):
            arquivos_zero = finais_do_dia(pasta, chave, dia)
            if not arquivos_zero:
                return (
                    True,
                    f"{dia:%d/%m} zerado na pasta local; não sobe para {pasta.name}",
                )
        arquivos = finais_do_dia(pasta, chave, dia)
        if not arquivos:
            soltos = arquivos_do_dia(pasta, dia, chave)
            if soltos:
                nomes = ", ".join(arq.name for arq in soltos)
                return False, f"{dia:%d/%m} incompleto na pasta — {nomes}"
            return False, f"nenhum arquivo cobre {dia:%d/%m} em {pasta.name}"
        partes: list[str] = []
        ok = True
        for arq in arquivos:
            estado, info = classificar_sync(arq)
            partes.append(f"{arq.name} — nuvem={estado} ({info})")
            if estado != "synced":
                ok = False
        detalhe = "; ".join(partes)
        if sync_no_fim():
            if ok:
                return True, "já está na pasta e na nuvem — " + detalhe
            return True, "já está na pasta; a nuvem fica para o fim — " + detalhe
        if ok:
            return True, "confirmado na pasta e na nuvem — " + detalhe
        return (
            False,
            "arquivo está na pasta, mas o OneDrive não confirmou na nuvem — " + detalhe,
        )

    def _aliviar_power_bi(self) -> dict[str, Any]:
        """Depois da validação: se as pastas passam do teto do Power BI Pro,
        manda a data mais antiga do Relatório SLA para o Backup.
        """
        info = aliviar_power_bi_pro(self._log)
        modelo = float(info.get("modelo_mb") or 0)
        limite = float(info.get("limite_mb") or 0)
        movidos = list(info.get("movidos") or [])
        linhas = [
            "",
            "POWER BI PRO",
            datetime.now().strftime("%d/%m/%Y %H:%M"),
            f"Limite do modelo: {limite:.0f} MB",
            f"Modelo estimado agora: {modelo:.0f} MB",
        ]
        if movidos:
            linhas.append("Enviado para Backup:")
            linhas.extend(f"  {nome}" for nome in movidos)
            if not info.get("dentro"):
                linhas.append(
                    "Ainda acima do limite. O dia mais novo do Relatório SLA ficou na pasta."
                )
        elif info.get("dentro"):
            linhas.append("Dentro do limite. Nada foi para o Backup.")
        else:
            linhas.append("Acima do limite. Nenhum arquivo do Relatório SLA foi movido.")
        self._anexar_validacao_txt(linhas)
        return info

    def _anexar_validacao_txt(self, linhas_txt: list[str]) -> None:
        bloco = "\n".join(linhas_txt).rstrip() + "\n"
        atual = self.output_dir / "validacao_atual.txt"
        if atual.exists():
            atual.write_text(atual.read_text(encoding="utf-8") + bloco, encoding="utf-8")
        else:
            atual.write_text(bloco, encoding="utf-8")
        logger = getattr(self, "_run_logger", None) or getattr(self, "logger", None)
        pasta_log = getattr(logger, "txt_path", None)
        if pasta_log is not None:
            try:
                destino = Path(pasta_log).with_name("validacao_atual.txt")
                if destino.exists():
                    destino.write_text(
                        destino.read_text(encoding="utf-8") + bloco, encoding="utf-8"
                    )
                else:
                    destino.write_text(bloco, encoding="utf-8")
            except OSError:
                pass

    def _gravar_validacao_txt(self, linhas_txt: list[str]) -> Path:
        texto = "\n".join(linhas_txt).rstrip() + "\n"
        atual = self.output_dir / "validacao_atual.txt"
        selo = datetime.now().strftime("%Y%m%d_%H%M%S")
        copia = self.output_dir / f"validacao_{selo}.txt"
        atual.write_text(texto, encoding="utf-8")
        copia.write_text(texto, encoding="utf-8")
        logger = getattr(self, "_run_logger", None) or getattr(self, "logger", None)
        pasta_log = getattr(logger, "txt_path", None)
        if pasta_log is not None:
            try:
                Path(pasta_log).with_name("validacao_atual.txt").write_text(
                    texto, encoding="utf-8"
                )
            except OSError:
                pass
        return atual

    def save(self, payload: Any) -> Path:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        alvo = self.output_dir / f"execucao_{ts}.json"
        alvo.write_text(
            json.dumps(payload if payload is not None else self._resultado, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        atual = self.output_dir / "execucao_atual.json"
        atual.write_text(alvo.read_text(encoding="utf-8"), encoding="utf-8")
        self._log("save", "ok", f"→ {alvo.name}")
        return alvo
