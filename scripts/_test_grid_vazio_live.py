"""Live: login JMS, Consultar dias até achar grade vazia (ou esgotar tentativas)."""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from src.auth.login_jms import LoginJms
from src.reports.sla_clientes.acoes import AcoesAgingDetalhes
from src.reports.sla_clientes.armazenamento import ArmazenamentoSla
from src.reports.sla_clientes.filtros import filtro_por_id


def main() -> int:
    # mercado_d2d costuma ter mais buracos; 1 filtro só
    filtro_id = os.getenv("SLA_TEST_FILTRO", "mercado_d2d")
    max_dias = int(os.getenv("SLA_TEST_MAX_DIAS", "12") or "12")
    filtro = filtro_por_id(filtro_id)

    login = LoginJms(chrome_real=True)
    driver = login.garantir_sessao()
    acoes = AcoesAgingDetalhes(
        driver,
        log=lambda step, status, msg: print(f"[{step}|{status}] {msg}", flush=True),
    )
    acoes.abrir_tela()
    acoes.ir_aba_detalhes()

    # d-1, d-2, ... para trás
    fim = date.today() - timedelta(days=1)
    dias = [fim - timedelta(days=i) for i in range(max_dias)]

    store = ArmazenamentoSla(ROOT / "data" / "sla_clientes" / "taxa_cumprimento_prazo")
    achou_vazio = False

    for i, dia in enumerate(dias):
        print(f"\n=== Teste {i+1}/{len(dias)} | {filtro.nome_log} | {dia.isoformat()} ===", flush=True)
        if i == 0:
            acoes.aplicar_filtro(filtro, dia)
        else:
            acoes.trocar_apenas_datas(dia)

        tem = acoes.consultar()
        grid = acoes._grid_tem_linhas()  # noqa: SLF001
        print(f"consultar()={tem}  _grid_tem_linhas()={grid}", flush=True)

        if not tem:
            achou_vazio = True
            destino = store.registrar_sem_dados(
                filtro.id, dia, motivo="teste_live_grid_vazia"
            )
            print(f"GRADE VAZIA OK — salvo {destino}", flush=True)
            print(f"existe={destino.exists()} size={destino.stat().st_size}", flush=True)
            presentes = store.dias_presentes(filtro.id)
            print(f"dia presente na pasta? {dia in presentes}", flush=True)
            break

        print("grade com dados — próximo dia…", flush=True)

    if not achou_vazio:
        print(
            f"\nNenhum dia vazio em {max_dias} tentativas no filtro {filtro_id}. "
            "Detecção com dados parece ok; não deu para exercitar o ramo vazio no site.",
            flush=True,
        )
        return 2

    print("\nLIVE_VAZIO_OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
