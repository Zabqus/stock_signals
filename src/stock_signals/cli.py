"""Wiersz poleceń.

  python -m stock_signals scan              # skan całej listy
  python -m stock_signals scan --alert      # + wyślij propozycje na Telegram
  python -m stock_signals scan -t NVDA AMD  # wybrane tickery
  python -m stock_signals backtest          # historyczna skuteczność sygnałów
  python -m stock_signals dashboard         # dashboard w przeglądarce (streamlit)
"""
from __future__ import annotations

import argparse
import logging
import subprocess
import sys
from pathlib import Path

import pandas as pd

from stock_signals.config import load_config

DISCLAIMER = "Narzędzie analityczne, nie porada inwestycyjna. Decyzja i ryzyko po Twojej stronie."


def cmd_scan(args: argparse.Namespace) -> None:
    from stock_signals import storage
    from stock_signals.alerts import telegram
    from stock_signals.scanner import scan

    cfg = load_config()
    results = scan(cfg, args.tickers, with_events=not args.no_events)
    picks = [a for a in results if a.is_signal]

    table = pd.DataFrame([
        {"ticker": a.ticker, "strona": a.side, "wynik": round(a.score, 2), "zamkn.": round(a.close, 2),
         "RSI": round(a.rsi or 0, 0), "wol.x": round(a.vol_ratio or 0, 1),
         "byczych": len(a.bull), "niedźw.": len(a.bear)}
        for a in results
    ])
    if not table.empty:
        print(table.to_string(index=False))
    print(f"\n=== Propozycje: {len(picks)} ===\n")
    for a in picks:
        print(a.summary(), "\n")
    print(DISCLAIMER)

    saved = storage.save(results)
    if saved:
        print(f"(zapisano {saved} nowych propozycji w data/signals.db)")
    if args.alert and picks:
        sent = telegram.send(telegram.format_message(results), cfg.env["TELEGRAM_BOT_TOKEN"], cfg.env["TELEGRAM_CHAT_ID"])
        print("Alert wysłany na Telegram." if sent else "Alertu nie wysłano (sprawdź .env).")


def cmd_backtest(args: argparse.Namespace) -> None:
    from stock_signals.backtest import run_backtest, summarize

    cfg = load_config()
    sides = (args.side,) if args.side else ("LONG", "SHORT")
    trades = run_backtest(cfg, args.tickers, sides)
    if trades.empty:
        print("Brak transakcji w historii – obniż min_score albo dodaj tickery.")
        return
    print(summarize(trades, args.split).to_string())
    print("\n'losowe' = wejście co drugą sesję, ten sam SL/TP i koszty. Sygnały mają sens tylko,"
          " jeśli wyraźnie je biją (w obu okresach przy --split).")
    if args.out:
        trades[trades.strategy == "sygnały"].drop(columns="strategy").to_csv(args.out, index=False)
        print(f"\nTransakcje zapisane do {args.out}")
    print("\nWyniki historyczne nie gwarantują przyszłych. Koszty są przybliżone.")


def cmd_dashboard(_: argparse.Namespace) -> None:
    app = Path(__file__).resolve().parents[2] / "dashboard" / "app.py"
    sys.exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(app)]))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="stock_signals", description="Skaner sygnałów long/short")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scan", help="przeskanuj listę spółek")
    p.add_argument("-t", "--tickers", nargs="+", type=str.upper)
    p.add_argument("--no-events", action="store_true", help="bez newsów i insiderów (szybciej)")
    p.add_argument("--alert", action="store_true", help="wyślij propozycje na Telegram")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("backtest", help="sprawdź sygnały na historii")
    p.add_argument("-t", "--tickers", nargs="+", type=str.upper)
    p.add_argument("--side", choices=["LONG", "SHORT"], type=str.upper)
    p.add_argument("--split", metavar="RRRR-MM-DD", help="osobne wyniki przed i po tej dacie (trening/test)")
    p.add_argument("--out", help="zapisz listę transakcji do CSV")
    p.set_defaults(func=cmd_backtest)

    p = sub.add_parser("dashboard", help="uruchom dashboard (streamlit)")
    p.set_defaults(func=cmd_dashboard)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")
    if not args.verbose:
        # yfinance loguje jako ERROR np. brak danych insiderów dla ETF-ów (404) – to normalne.
        # Własne ostrzeżenia (np. brak notowań) i tak wypisujemy z naszych modułów.
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # polskie znaki w konsoli Windows
    args.func(args)


if __name__ == "__main__":
    main()
