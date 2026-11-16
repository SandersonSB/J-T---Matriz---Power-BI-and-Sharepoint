from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from src.core import Orquestrador, Producao
from src.core.keep_awake import manter_computador_ligado


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Automação JMS — produção e desenvolvimento de fluxos"
    )
    parser.add_argument(
        "--force",
        nargs="+",
        metavar="REPORT",
        help="DEV: força relatório(s), ignorando Producao/agenda",
    )
    parser.add_argument(
        "--list-due",
        action="store_true",
        help="Só lista os relatórios devidos agora, sem executar",
    )
    parser.add_argument(
        "--list-producao",
        action="store_true",
        help="Lista o que está liberado / em dev / off na classe Producao",
    )
    parser.add_argument(
        "--login",
        action="store_true",
        help="DEV: testa só o login (mesmo sem passar pela Producao)",
    )
    parser.add_argument(
        "--agenda",
        action="store_true",
        help="DEV: roda pela agenda (schedule.json), sem o gate Producao",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Força navegador visível",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Força navegador invisível",
    )
    parser.add_argument(
        "--chrome-real",
        action="store_true",
        help="Conecta no Chrome normal (abra antes com abrir_chrome_real.bat)",
    )
    parser.add_argument(
        "--keep-open",
        action="store_true",
        help="Não fecha/desconecta o Chrome ao terminar (útil em DEV)",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()

    orquestrador = Orquestrador(
        schedule_path=ROOT / "config" / "schedule.json",
        data_dir=ROOT / "data",
        logs_dir=ROOT / "logs",
        env_path=ROOT / ".env",
    )
    producao = Producao(orquestrador)

    headless = True if args.headless else (False if args.headed else None)
    chrome_real = True if args.chrome_real else None  # None = lê do .env

    if args.list_producao:
        producao.listar()
        return 0

    if args.list_due:
        due = orquestrador.get_due_reports()
        print(f"Relatórios devidos agora: {due or 'nenhum'}")
        return 0

    # Execuções longas: impede o Windows de suspender até terminar
    with manter_computador_ligado():
        if args.force:
            print(f"[DEV] Forçando relatório(s): {', '.join(args.force)}")
            results = orquestrador.run(
                force_reports=args.force,
                headless=headless,
                chrome_real=chrome_real,
                keep_open=args.keep_open,
            )
            print(f"Resultado final: {results or 'nenhum relatório executado'}")
            return (
                0
                if all(status == "ok" for status in results.values()) or not results
                else 1
            )

        if args.agenda:
            print("[DEV] Rodando pela agenda (sem gate Producao)")
            results = orquestrador.run(
                headless=headless,
                chrome_real=chrome_real,
                keep_open=args.keep_open,
            )
            print(f"Resultado final: {results or 'nenhum relatório executado'}")
            return (
                0
                if all(status == "ok" for status in results.values()) or not results
                else 1
            )

        if args.login:
            print("[DEV] Teste isolado de login")
            ok = orquestrador.testar_login(
                headless=False if headless is None else headless,
                chrome_real=chrome_real,
            )
            print("Login JMS: OK" if ok else "Login JMS: FALHOU")
            return 0 if ok else 1

        # Padrão: o que a Producao liberou (login + SLA)
        print("[Producao] Início — veja o log em logs/AAAA-MM-DD/run_*.txt")
        results = producao.executar(
            headless=headless,
            chrome_real=chrome_real,
            keep_open=args.keep_open,
        )
        print(f"[Producao] Resultado: {results or 'nenhum'}")
        if not results:
            return 0
        return 0 if all(status == "ok" for status in results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())

