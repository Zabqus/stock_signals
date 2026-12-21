"""Paper trading: wirtualne pozycje z propozycji i ich rozliczanie na prawdziwych notowaniach.

Każda propozycja (skan albo insiderzy) otwiera jedną pozycję i jest rozliczana według tych samych
zasad co backtest, żeby wyniki na żywo dało się z nim porównać:
  * wejście na otwarciu pierwszej sesji po sygnale (SL/TP przeliczone od faktycznej ceny wejścia),
  * SL/TP sprawdzane na świecach dziennych od dnia wejścia; oba w jednej sesji → liczymy SL,
  * wyjście na zamknięciu sesji `exit_by`, jeśli wcześniej nie zadziałał SL ani TP,
  * koszt: spread przy wejściu i wyjściu, dla shortów dodatkowo swap CFD za każdą noc.

Skaner nie otwiera nowej pozycji w spółce, w której ma już otwartą pozycję w tym samym kierunku
(sygnał często utrzymuje się kilka sesji z rzędu). Insiderzy: jedna pozycja na zdarzenie.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Callable

import pandas as pd

from stock_signals import storage
from stock_signals.config import Config
from stock_signals.market_calendar import exit_date
from stock_signals.scoring import LONG, Analysis

log = logging.getLogger(__name__)
PriceLoader = Callable[[str], pd.DataFrame]


def _tag(a: Analysis, source: str) -> str:
    if a.tag:
        return a.tag
    return f"{source}:{a.ticker}:{a.side}:{a.date:%Y-%m-%d}"


def open_trades(analyses: list[Analysis], source: str) -> int:
    """Rejestruje nowe wirtualne pozycje z propozycji. Zwraca liczbę dodanych."""
    picks = [a for a in analyses if a.is_signal and a.stop is not None and a.horizon_days]
    if not picks:
        return 0
    added = 0
    with storage.connect() as con:
        busy = {(t, s) for t, s in con.execute(
            "SELECT ticker, side FROM paper_trades WHERE source = ? AND status != 'closed'", (source,))}
        for a in picks:
            if source == "scan" and (a.ticker, a.side) in busy:
                continue
            ref = a.entry if a.entry is not None else a.close
            cur = con.execute(
                "INSERT OR IGNORE INTO paper_trades (created_at, source, tag, ticker, side, score, signal_date,"
                " signal_close, stop_dist, tp_dist, exit_by, reasons) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), source, _tag(a, source), a.ticker, a.side,
                 a.score, f"{a.date:%Y-%m-%d}", a.close, abs(ref - a.stop),
                 abs(a.take_profit - ref) if a.take_profit is not None else None,
                 f"{exit_date(a.date, a.horizon_days):%Y-%m-%d}",
                 json.dumps({"bull": a.bull, "bear": a.bear}, ensure_ascii=False)),
            )
            if cur.rowcount:
                added += 1
                busy.add((a.ticker, a.side))
    return added


def sync_scan_proposals() -> int:
    """Zamienia zapisane propozycje skanera (tabela proposals) w wirtualne pozycje.

    Działa też wstecz: propozycje zapisane przed włączeniem paper tradingu dostają pozycje
    przy pierwszym przebiegu. Ta sama zasada co w open_trades: bez nakładania się pozycji.
    """
    added = 0
    with storage.connect() as con:
        rows = con.execute(
            "SELECT bar_date, ticker, side, score, close, entry, stop, take_profit, horizon_days, reasons"
            " FROM proposals WHERE side IN ('LONG', 'SHORT') AND stop IS NOT NULL ORDER BY bar_date").fetchall()
        known = {r[0] for r in con.execute("SELECT tag FROM paper_trades WHERE source = 'scan'")}
        for bar_date, ticker, side, score, close, entry, stop, tp, horizon, reasons in rows:
            tag = f"scan:{ticker}:{side}:{bar_date}"
            if tag in known or not horizon:
                continue
            busy = con.execute(
                "SELECT 1 FROM paper_trades WHERE source = 'scan' AND ticker = ? AND side = ?"
                " AND (status != 'closed' OR exit_date >= ?) LIMIT 1", (ticker, side, bar_date)).fetchone()
            if busy:
                continue
            ref = entry if entry is not None else close
            con.execute(
                "INSERT OR IGNORE INTO paper_trades (created_at, source, tag, ticker, side, score, signal_date,"
                " signal_close, stop_dist, tp_dist, exit_by, reasons) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), "scan", tag, ticker, side, score, bar_date, close,
                 abs(ref - stop), abs(tp - ref) if tp is not None else None,
                 f"{exit_date(bar_date, horizon):%Y-%m-%d}", reasons))
            added += 1
    return added


def _ret(entry: float, exit_px: float, direction: int) -> float:
    return direction * (exit_px - entry) / entry


def settle(trade: dict, px: pd.DataFrame, spy: pd.DataFrame | None, costs: dict) -> dict:
    """Aktualizuje jedną pozycję na podstawie notowań. Zwraca słownik zmienionych pól."""
    if px is None or px.empty:
        return {}
    direction = 1 if trade["side"] == LONG else -1
    upd: dict = {}
    signal_day = pd.Timestamp(trade["signal_date"])
    exit_by = pd.Timestamp(trade["exit_by"])

    if trade["status"] == "pending":
        after = px[px.index > signal_day]
        if after.empty:
            return {}
        entry_day = after.index[0]
        entry = float(after["open"].iloc[0])
        trade = {**trade, "status": "open", "entry_date": f"{entry_day:%Y-%m-%d}", "entry_price": entry,
                 "stop": entry - direction * trade["stop_dist"],
                 "take_profit": (entry + direction * trade["tp_dist"]) if trade["tp_dist"] is not None else None}
        upd.update({k: trade[k] for k in ("status", "entry_date", "entry_price", "stop", "take_profit")})

    if trade["status"] != "open":
        return upd

    entry_day, entry = pd.Timestamp(trade["entry_date"]), float(trade["entry_price"])
    stop, tp = float(trade["stop"]), trade["take_profit"]
    window = px[(px.index >= entry_day) & (px.index <= exit_by)]
    if window.empty:
        return upd

    exit_px = reason = exit_day = None
    for day, bar in window.iterrows():
        hit_stop = bar["low"] <= stop if direction > 0 else bar["high"] >= stop
        hit_tp = tp is not None and (bar["high"] >= tp if direction > 0 else bar["low"] <= tp)
        if hit_stop:
            exit_px, reason, exit_day = stop, "SL", day
            break
        if hit_tp:
            exit_px, reason, exit_day = float(tp), "TP", day
            break
    last_day = window.index[-1]
    if exit_px is None and last_day >= exit_by:
        exit_px, reason, exit_day = float(window["close"].iloc[-1]), "czas", last_day

    upd.update({"last_price": float(window["close"].iloc[-1]), "last_date": f"{last_day:%Y-%m-%d}"})
    if exit_px is None:
        return upd

    spread = float(costs.get("spread_bps", 5)) / 1e4
    fin = float(costs.get("short_financing_bps_per_day", 2)) / 1e4
    nights = (exit_day - entry_day).days
    cost = 2 * spread + (fin * nights if direction < 0 else 0)
    upd.update({"status": "closed", "exit_date": f"{exit_day:%Y-%m-%d}", "exit_price": float(exit_px),
                "exit_reason": reason, "ret_pct": round((_ret(entry, exit_px, direction) - cost) * 100, 3)})
    if spy is not None and not spy.empty:
        s = spy[(spy.index >= entry_day) & (spy.index <= exit_day)]
        if not s.empty:
            upd["spy_ret_pct"] = round((s["close"].iloc[-1] / s["open"].iloc[0] - 1) * 100, 3)
    return upd


def completed_sessions(px: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Usuwa dzisiejszą świecę, jeśli sesja w Nowym Jorku jeszcze trwa (Yahoo podaje ją w trakcie dnia)."""
    from zoneinfo import ZoneInfo

    now = now or datetime.now(ZoneInfo("America/New_York"))
    if px is None or px.empty or (now.hour, now.minute) >= (16, 15):
        return px
    return px[px.index < pd.Timestamp(now.date())]


def update_trades(cfg: Config, load: PriceLoader | None = None) -> list[dict]:
    """Rozlicza otwarte i oczekujące pozycje. Zwraca pozycje zamknięte w tym przebiegu."""
    if load is None:
        from stock_signals.scanner import load_prices
        load = lambda t: completed_sessions(load_prices(cfg, t))  # noqa: E731

    new = sync_scan_proposals()
    if new:
        log.info("Paper trading: %d nowych pozycji ze skanera", new)
    with storage.connect() as con:
        con.row_factory = lambda c, r: {d[0]: v for d, v in zip(c.description, r)}
        trades = con.execute("SELECT * FROM paper_trades WHERE status != 'closed'").fetchall()
    if not trades:
        return []

    spy = load(cfg.benchmark)
    costs = cfg.settings.get("costs", {})
    closed = []
    with storage.connect() as con:
        for t in trades:
            try:
                upd = settle(t, load(t["ticker"]), spy, costs)
            except Exception as exc:
                log.warning("Paper trade %s %s: %s", t["ticker"], t["tag"], exc)
                continue
            if not upd:
                continue
            sets = ", ".join(f"{k} = ?" for k in upd)
            con.execute(f"UPDATE paper_trades SET {sets} WHERE id = ?", (*upd.values(), t["id"]))
            if upd.get("status") == "closed":
                closed.append({**t, **upd})
    return closed


def load_trades() -> pd.DataFrame:
    with storage.connect() as con:
        return pd.read_sql_query("SELECT * FROM paper_trades ORDER BY signal_date DESC, id DESC", con)


def summary(trades: pd.DataFrame) -> pd.DataFrame:
    """Statystyki zamkniętych pozycji wg źródła i strony."""
    done = trades[trades["status"] == "closed"].copy()
    if done.empty:
        return pd.DataFrame()
    # nadwyżka nad rynkiem: long = wynik − S&P 500, short = wynik + S&P 500 (zarabia, gdy spółka słabsza od rynku)
    done["excess"] = done["ret_pct"] - done["spy_ret_pct"] * done["side"].map({LONG: 1}).fillna(-1)

    def stats(g: pd.DataFrame) -> pd.Series:
        r = g["ret_pct"]
        wins, losses = r[r > 0].sum(), -r[r <= 0].sum()
        excess = g["excess"].dropna()
        return pd.Series({
            "zamknięte": len(g),
            "trafność %": round(100 * (r > 0).mean(), 1),
            "śr. wynik %": round(r.mean(), 2),
            "mediana %": round(r.median(), 2),
            "suma %": round(r.sum(), 1),
            "profit factor": round(wins / losses, 2) if losses > 0 else float("inf"),
            "vs S&P 500 %": round(excess.mean(), 2) if len(excess) else None,
            "SL / TP / czas": f"{(g.exit_reason == 'SL').sum()} / {(g.exit_reason == 'TP').sum()} / "
                              f"{(g.exit_reason == 'czas').sum()}",
        })

    out = done.groupby(["source", "side"]).apply(stats, include_groups=False)
    out.loc[("razem", ""), :] = stats(done)
    return out


def format_closed(closed: list[dict]) -> str:
    lines = [f"<b>Zamknięte pozycje paper trading ({len(closed)})</b>"]
    for t in closed:
        icon = "✅" if t["ret_pct"] > 0 else "❌"
        lines.append(f"{icon} {t['side']} {t['ticker']} ({t['source']}): {t['ret_pct']:+.2f}% "
                     f"– {t['exit_reason']}, {t['entry_date']} → {t['exit_date']}")
    return "\n".join(lines)
