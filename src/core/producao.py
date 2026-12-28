from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from src.core.orquestrador import Orquestrador

StatusModulo = Literal["producao", "dev", "off"]


class Producao:
    """Gate do que está liberado para rodar de verdade.

    O main.py, sem flags de desenvolvimento, passa por aqui.
    Só executa módulos com status ``producao``.

    Liberado:
      - login_jms
      - SLA SHEIN (bipagens, gestão, handover, coleta final e depósito)
      - sla_clientes_ticket_comum
      - sla_clientes_ressarcimento_matriz
      - sla_clientes_pacote_problematico
      - sla_clientes_conclusao_sistema
      - sla_clientes_taxa_cumprimento_prazo
      - sla_clientes_sharepoint  (1 mês → pasta Sharepoint SLA Clientes)

    Ordem dos relatórios (curto → longo → sharepoint):
      1) ticket_comum
      2) ressarcimento_matriz
      3) pacote_problematico
      4) conclusao_sistema
      5) taxa_cumprimento_prazo
      6) sharepoint (consolida 1 mês; sem browser)

    Produção: SLA_MAX_DIAS_POR_FILTRO=0 → janela ~3 meses (d-1).
    Smoke: =1 → só o dia d-1.
    SharePoint: SLA_SHAREPOINT_MAX_DIAS=0 → mês inteiro; =1 → só d-1 (teste).
    """

    NOME = "Producao"

    # SLA SHEIN primeiro (1 dia: SHEIN_MAX_DIAS=1). Depois o SLA Clientes inteiro.
    ORDEM_RELATORIOS: tuple[str, ...] = (
        "sla_shein_entregas",
        "sla_shein_gestao_remessas",
        "sla_shein_handover",
        "sla_clientes_ticket_comum",
        "sla_clientes_ressarcimento_matriz",
        "sla_clientes_pacote_problematico",
        "sla_clientes_conclusao_sistema",
        "sla_clientes_taxa_cumprimento_prazo",
        "sla_shein_entregas_colher",
        "sla_shein_sharepoint",
        "sla_clientes_sharepoint",
        "sla_sharepoint_sync_fim",
        "sla_clientes_csv",
    )

    # Catálogo: o que existe no projeto e em que estágio está
    MODULOS: dict[str, dict[str, Any]] = {
        "login_jms": {
            "status": "producao",
            "descricao": "Login JMS + idioma PT + validações de sessão",
        },
        "sla_shein_entregas": {
            "status": "producao",
            "descricao": (
                "Consulta das bipagens (tempo real) — assinatura, origem SHEIN, "
                "estação inferior; fraciona por horário; pede a primeira fatia e "
                "sai. Não volta na Central enquanto o resto roda. SHEIN_MAX_DIAS=1 olha só ontem"
            ),
        },
        "sla_shein_gestao_remessas": {
            "status": "producao",
            "descricao": (
                "Gestão de pedido JMS de remessa — tira o HQ, 5 clientes numa "
                "consulta; SHEIN_MAX_DIAS=1 olha só ontem"
            ),
        },
        "sla_shein_handover": {
            "status": "producao",
            "descricao": (
                "Taxa de coleta no prazo — aba Detalhes, origem Shein; "
                "SHEIN_MAX_DIAS=1 olha só ontem"
            ),
        },
        "sla_shein_sharepoint": {
            "status": "producao",
            "descricao": (
                "Depósito SHEIN — copia para os atalhos só o dia que a pasta "
                "ainda não cobre; valida layout/data antes; não substitui "
                "arquivo existente; alivia Power BI Pro se passar do teto"
            ),
        },
        "sla_clientes_ticket_comum": {
            "status": "producao",
            "descricao": (
                "SLA Clientes · Gerenciamento de ticket comum — "
                "aba Gestão de digitação; data de registro + Remessa; "
                "limpa Estação de registro (HQ|888888); datetime 00:00/23:59; "
                "janela 3 meses (d-1); antes do pacote/taxa"
            ),
        },
        "sla_clientes_ressarcimento_matriz": {
            "status": "producao",
            "descricao": (
                "SLA Clientes · Gestão de ressarcimento da matriz — "
                "Hora da consulta=data de registro; datas LocalDateTime; "
                "janela 3 meses (d-1); antes do pacote/taxa"
            ),
        },
        # Antes da taxa (rápido)
        "sla_clientes_pacote_problematico": {
            "status": "producao",
            "descricao": (
                "SLA Clientes · Monitoramento de pacote problemático — "
                "nível I entrega; janela 3 meses (d-1); roda ANTES da taxa"
            ),
        },
        "sla_clientes_conclusao_sistema": {
            "status": "producao",
            "descricao": (
                "SLA Clientes · Consulta sobre a conclusão do sistema — "
                "Tipo de horário=Data de finalização + remessa marcada; "
                "janela 3 meses (d-1); mesmo esquema do pacote"
            ),
        },
        "sla_clientes_taxa_cumprimento_prazo": {
            "status": "producao",
            "descricao": (
                "SLA Clientes · Taxa de cumprimento de prazo — "
                "1 filtro por vez × janela 3 meses (d-1); backup eterno"
            ),
        },
        "sla_clientes_sharepoint": {
            "status": "producao",
            "descricao": (
                "SLA Clientes · SharePoint — consolida local + upload d-1 "
                "(tickets→Tickets; taxa→Relatório SLA; pacote→Insucesso; "
                "conclusao→Perdas) via Microsoft Graph"
            ),
        },
        "sla_shein_entregas_colher": {
            "status": "producao",
            "descricao": (
                "Consulta das bipagens — só depois de Gestão, Handover e SLA Clientes. "
                "Abre a Central uma vez, clica em Consultar e espera ali até o dia "
                "fechar no disco. Não deposita no SharePoint."
            ),
        },
        "sla_clientes_parquet": {
            "status": "off",
            "descricao": "Desligado. A base do SLA Clientes é o CSV diário em Cx_Data_Hub.",
        },
        "sla_sharepoint_sync_fim": {
            "status": "producao",
            "descricao": (
                "Espera o OneDrive só no fim, depois de todos os downloads "
                "e de todas as cópias para Shortcuts"
            ),
        },
        "sla_clientes_csv": {
            "status": "producao",
            "descricao": (
                "SLA Clientes · um CSV por dia no layout do data.xlsx (15 colunas). "
                "Grava só o dia que falta e tira o que saiu da janela. "
                "Pasta: data/sla_clientes/Cx_Data_Hub"
            ),
        },
        "example_report": {
            "status": "off",
            "descricao": "Relatório placeholder (não usar)",
        },
    }

    def __init__(self, orquestrador: Orquestrador) -> None:
        self.orquestrador = orquestrador

    @classmethod
    def liberados(cls) -> list[str]:
        return [
            mid
            for mid, meta in cls.MODULOS.items()
            if meta.get("status") == "producao"
        ]

    @classmethod
    def em_dev(cls) -> list[str]:
        return [
            mid for mid, meta in cls.MODULOS.items() if meta.get("status") == "dev"
        ]

    @classmethod
    def fluxos_relatorio_liberados(cls) -> list[str]:
        """Relatórios em produção, na ordem ORDEM_RELATORIOS (pacote → taxa)."""
        liberados = {mid for mid in cls.liberados() if mid != "login_jms"}
        ordenados = [mid for mid in cls.ORDEM_RELATORIOS if mid in liberados]
        # qualquer relatório liberado que ainda não esteja na lista explícita
        extras = [mid for mid in liberados if mid not in ordenados]
        return ordenados + extras

    @classmethod
    def esta_liberado(cls, modulo_id: str) -> bool:
        meta = cls.MODULOS.get(modulo_id) or {}
        return meta.get("status") == "producao"

    @classmethod
    def promover(cls, modulo_id: str) -> None:
        """Marca um módulo como produção (quando o fluxo estiver pronto)."""
        if modulo_id not in cls.MODULOS:
            raise KeyError(f"Módulo desconhecido: {modulo_id}")
        cls.MODULOS[modulo_id]["status"] = "producao"

    def listar(self) -> None:
        print(f"\n=== {self.NOME} — módulos ===")
        for mid, meta in self.MODULOS.items():
            st = str(meta.get("status", "?")).upper()
            print(f"  [{st:9}] {mid} — {meta.get('descricao', '')}")
        print(f"Liberados agora: {self.liberados() or 'nenhum'}\n")

    def executar(
        self,
        *,
        headless: bool | None = None,
        chrome_real: bool | None = None,
        keep_open: bool = False,
    ) -> dict[str, str]:
        """Roda só o que está em produção (login + relatórios na mesma sessão)."""
        resultados: dict[str, str] = {}
        liberados = self.liberados()
        reports = self.fluxos_relatorio_liberados()

        print(f"[{self.NOME}] Executando módulos liberados: {liberados or 'nenhum'}")
        if self.em_dev():
            print(
                f"[{self.NOME}] Em desenvolvimento (não rodam aqui): {self.em_dev()}"
            )

        if not liberados:
            print(f"[{self.NOME}] Nada liberado em produção.")
            return resultados

        # Com relatório liberado: um único run (login + idioma + fluxo)
        if reports:
            print(f"[{self.NOME}] → login + relatórios: {reports}")
            extra = self.orquestrador.run(
                force_reports=reports,
                headless=False if headless is None else headless,
                chrome_real=chrome_real,
                keep_open=keep_open,
            )
            if "login_jms" in liberados:
                # login foi pré-requisito do run; marca ok se algum relatório rodou
                resultados["login_jms"] = (
                    "ok"
                    if any(v == "ok" for v in extra.values())
                    or not extra
                    else extra.get(reports[0], "error")
                )
            resultados.update(extra)
            log_txt = getattr(self.orquestrador, "ultimo_log_txt", None)
            if log_txt:
                print(f"[{self.NOME}] Log legível: {log_txt}")
            return resultados

        # Só login (sem relatório liberado)
        if "login_jms" in liberados:
            print(
                f"[{self.NOME}] → login_jms "
                "(login + Português-BR + URL sucesso + aguardar fluxo)"
            )
            sessao = self.orquestrador.preparar_sessao_producao(
                headless=False if headless is None else headless,
                chrome_real=chrome_real,
                manter_aberto=keep_open or True,
                aguardar_fluxo=True,
                fluxos_pendentes=self.em_dev(),
            )
            ok = bool(sessao.get("ok"))
            resultados["login_jms"] = "ok" if ok else "error"
            print(f"[{self.NOME}] login_jms: {'OK' if ok else 'FALHOU'}")
            if not ok:
                print(
                    "Se apareceu captcha, resolva na janela do Chrome e rode de novo."
                )
            log_txt = getattr(self.orquestrador, "ultimo_log_txt", None)
            if log_txt:
                print(f"[{self.NOME}] Log legível: {log_txt}")

        return resultados

