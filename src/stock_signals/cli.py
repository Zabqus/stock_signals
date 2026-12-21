"""Wiersz poleceń.

  python -m stock_signals scan              # skan całej listy
  python -m stock_signals scan --alert      # + wyślij propozycje na Telegram
  python -m stock_signals scan -t NVDA AMD  # wybrane tickery
  python -m stock_signals backtest          # historyczna skuteczność sygnałów
  python -m stock_signals insiders          # świeże zakupy insiderów na całym rynku USA
  python -m stock_signals insider-backtest  # historyczna skuteczność sygnału insiderów
  python -m stock_signals dashboard         # dashboard w przeglądarce (streamlit)
  python -m stock_signals paper             # wyniki paper trading (wirtualne pozycje)
  python -m stock_signals daemon            # tryb ciągły 24/7 (harmonogram + alerty)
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

    cfg = _fresh(load_config(), args)
    macro = _print_macro(not args.no_events)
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
        sent = telegram.send(telegram.format_message(results, macro=macro),
                             cfg.env["TELEGRAM_BOT_TOKEN"], cfg.env["TELEGRAM_CHAT_ID"])
        print("Alert wysłany na Telegram." if sent else "Alertu nie wysłano (sprawdź .env).")


def _print_macro(enabled: bool = True) -> list[str]:
    if not enabled:
        return []
    from stock_signals.data.polymarket import fed_outlook

    macro = fed_outlook()
    for line in macro:
        print(line)
    if macro:
        print()
    return macro


def cmd_insiders(args: argparse.Namespace) -> None:
    from stock_signals.alerts import telegram
    from stock_signals.insider_scan import insider_ideas

    cfg = _fresh(load_config(), args)
    macro = _print_macro()
    ideas = insider_ideas(cfg, args.days)
    active = [a for a in ideas if a.is_signal]
    from stock_signals import paper
    paper.open_trades(ideas, "insider")
    print(f"=== Zakupy insiderów (ostatnie {args.days or cfg.get('insiders', 'lookback_days', 30)} dni,"
          f" płynne spółki): {len(ideas)}, w oknie trzymania: {len(active)} ===\n")
    for a in ideas:
        print(a.summary())
        if args.details and a.news:
            print(f"  {a.news[0]}: {a.news[1]}")
        print()
    print("Backtest 2022–2026: ok. +5 pp trafności i wyższa mediana niż losowe wejście w te same spółki;\n"
          "średni zwrot nie był istotnie wyższy. Traktuj to jako przewagę skromną.")
    print(DISCLAIMER)
    if args.alert and active:
        sent = telegram.send(telegram.format_message(active, "Zakupy insiderów", macro),
                             cfg.env["TELEGRAM_BOT_TOKEN"], cfg.env["TELEGRAM_CHAT_ID"])
        print("Alert wysłany na Telegram." if sent else "Alertu nie wysłano (sprawdź .env).")


def cmd_insider_backtest(args: argparse.Namespace) -> None:
    from stock_signals.data.openinsider import get_purchases
    from stock_signals.insider_backtest import run_event_study, summarize_events
    from stock_signals.insider_events import EventRules, build_events

    cfg = load_config()
    print("Pobieram zakupy insiderów (pierwszy raz kilka minut, potem z cache)…")
    events = build_events(get_purchases(args.start), EventRules.from_settings(cfg.settings))
    # zdarzenia z ostatnich ~3 miesięcy nie mają jeszcze pełnych 60 sesji
    events = events[events["event_date"] < pd.Timestamp.today() - pd.Timedelta(days=95)]
    print(f"Zdarzeń: {len(events)}. Pobieram notowania…")
    res = run_event_study(events, cfg.settings)
    status = res.drop_duplicates(["ticker", "event_date"])["status"].value_counts()
    print("Status zdarzeń:", ", ".join(f"{k}: {v}" for k, v in status.items()))
    pd.set_option("display.width", 250)
    print(summarize_events(res, args.split).to_string())
    print("\n'vs SPY' = zwrot ponad S&P 500 w tych samych dniach. 'losowe' = wejścia w innych dniach w tych"
          " samych spółkach.\nBrak notowań = spółki wycofane z giełdy (m.in. bankruci) – to zawyża wyniki.")
    if args.out:
        res.to_csv(args.out, index=False)
        print(f"Wyniki zapisane do {args.out}")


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


def cmd_paper(args: argparse.Namespace) -> None:
    from stock_signals import paper

    cfg = _fresh(load_config(), args)
    closed = paper.update_trades(cfg)
    trades = paper.load_trades()
    pd.set_option("display.width", 250)
    if trades.empty:
        print("Brak pozycji paper trading. Powstają z propozycji komend scan i insiders (albo z trybu daemon).")
        return
    if closed:
        print(f"Zamknięte w tym przebiegu: {len(closed)}")
    stats = paper.summary(trades)
    print("=== Wyniki zamkniętych pozycji ===")
    print(stats.to_string() if not stats.empty else "Jeszcze żadna pozycja się nie zamknęła.")
    live = trades[trades.status != "closed"].copy()
    if not live.empty:
        direction = live["side"].map({"LONG": 1}).fillna(-1)
        live["wynik_teraz_%"] = (direction * (live["last_price"] / live["entry_price"] - 1) * 100).round(2)
        print(f"\n=== Otwarte / oczekujące ({len(live)}) ===")
        print(live[["source", "ticker", "side", "status", "entry_date", "entry_price", "stop", "take_profit",
                    "exit_by", "last_price", "wynik_teraz_%"]].to_string(index=False))
    print("\nPaper trading: wirtualne pozycje, rozliczane jak w backteście (świece dzienne, koszty przybliżone).")


def cmd_daemon(args: argparse.Namespace) -> None:
    from stock_signals.daemon import run_forever

    logging.getLogger().setLevel(logging.INFO)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    run_forever(run_now=args.now)


def _fresh(cfg, args: argparse.Namespace):
    if getattr(args, "fresh", False):
        cfg.settings.setdefault("data", {})["cache_hours"] = 0
    return cfg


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
    p.add_argument("--fresh", action="store_true", help="pobierz dane na nowo, z pominięciem cache")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("backtest", help="sprawdź sygnały na historii")
    p.add_argument("-t", "--tickers", nargs="+", type=str.upper)
    p.add_argument("--side", choices=["LONG", "SHORT"], type=str.upper)
    p.add_argument("--split", metavar="RRRR-MM-DD", help="osobne wyniki przed i po tej dacie (trening/test)")
    p.add_argument("--out", help="zapisz listę transakcji do CSV")
    p.set_defaults(func=cmd_backtest)

    p = sub.add_parser("insiders", help="świeże zakupy insiderów na całym rynku USA")
    p.add_argument("--days", type=int, help="ile dni wstecz (domyślnie insiders.lookback_days)")
    p.add_argument("--details", action="store_true", help="pokaż spółkę i nazwiska insiderów")
    p.add_argument("--alert", action="store_true", help="wyślij na Telegram")
    p.add_argument("--fresh", action="store_true", help="pobierz dane na nowo, z pominięciem cache")
    p.set_defaults(func=cmd_insiders)

    p = sub.add_parser("paper", help="wyniki paper trading: rozlicz i pokaż wirtualne pozycje")
    p.add_argument("--fresh", action="store_true", help="pobierz notowania na nowo, z pominięciem cache")
    p.set_defaults(func=cmd_paper)

    p = sub.add_parser("daemon", help="tryb ciągły: harmonogram skanów + alerty (np. w kontenerze)")
    p.add_argument("--now", action="store_true", help="od razu wykonaj wszystkie zadania raz")
    p.set_defaults(func=cmd_daemon)

    p = sub.add_parser("insider-backtest", help="sprawdź sygnał insiderów na historii")
    p.add_argument("--start", default="2021-12-01", help="od kiedy (RRRR-MM-DD)")
    p.add_argument("--split", metavar="RRRR-MM-DD", help="osobne wyniki przed i po tej dacie")
    p.add_argument("--out", help="zapisz wyniki do CSV")
    p.set_defaults(func=cmd_insider_backtest)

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
