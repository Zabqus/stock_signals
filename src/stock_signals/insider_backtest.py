"""Backtest sygnału insiderskiego (tzw. event study).

Dla każdego zdarzenia z `insider_events`:
  * wejście na otwarciu PIERWSZEJ sesji po dniu raportu (raporty często spływają po zamknięciu),
  * wyjście na zamknięciu po 5 / 20 / 60 sesjach, koszt = spread na wejściu i wyjściu,
  * porównanie z S&P 500 (SPY) w tych samych dniach,
  * kontrola: losowe wejścia w TYCH SAMYCH spółkach – odróżnia efekt insiderów od tego,
    że małe spółki po prostu inaczej się zachowują.

Uwaga: Yahoo nie ma notowań spółek wycofanych z giełdy, więc bankruci wypadają z próby.
To zawyża wyniki (survivorship bias) – raport podaje, ile zdarzeń odpadło z braku danych.
"""
from __future__ import annotations

import logging
import pickle

import numpy as np
import pandas as pd

from stock_signals.config import DATA_DIR

log = logging.getLogger(__name__)
BULK_CACHE = DATA_DIR / "cache" / "bulk_prices.pkl"
HORIZONS = (5, 20, 60)


def load_bulk_prices(tickers: list[str], start: str, chunk: int = 100) -> dict[str, pd.DataFrame]:
    """Notowania wielu spółek naraz (yf.download), z cache w jednym pliku."""
    import yfinance as yf

    cache: dict[str, pd.DataFrame] = {}
    if BULK_CACHE.exists():
        cache = pickle.loads(BULK_CACHE.read_bytes())
    missing = [t for t in tickers if t not in cache]
    for i in range(0, len(missing), chunk):
        part = missing[i:i + chunk]
        log.info("Pobieram notowania %d-%d z %d", i + 1, i + len(part), len(missing))
        raw = yf.download(part, start=start, auto_adjust=True, group_by="ticker", threads=True, progress=False)
        for t in part:
            try:
                df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
                df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
                df.index = pd.to_datetime(df.index).tz_localize(None)
            except (KeyError, TypeError):
                df = pd.DataFrame()
            cache[t] = df  # pusty DataFrame też zapisujemy, żeby nie pytać ponownie
    if missing:
        BULK_CACHE.parent.mkdir(parents=True, exist_ok=True)
        BULK_CACHE.write_bytes(pickle.dumps(cache))
    return {t: cache.get(t, pd.DataFrame()) for t in tickers}


def _trade_returns(px: pd.DataFrame, entry_idx: int, cost: float) -> dict[int, float]:
    out = {}
    entry = px["open"].iat[entry_idx]
    for h in HORIZONS:
        j = entry_idx + h - 1
        if j < len(px) and entry > 0:
            out[h] = px["close"].iat[j] / entry - 1 - cost
    return out


def run_event_study(events: pd.DataFrame, settings: dict, controls_per_event: int = 5,
                    seed: int = 42) -> pd.DataFrame:
    cfg = settings.get("insiders", {})
    min_dollar_vol = float(cfg.get("min_dollar_volume", 10_000_000))
    cost = 2 * float(settings.get("costs", {}).get("spread_bps", 5)) / 1e4
    start = (events["event_date"].min() - pd.Timedelta(days=60)).strftime("%Y-%m-%d")

    prices = load_bulk_prices(sorted(set(events["ticker"]) | {"SPY"}), start)
    spy = prices["SPY"]
    rng = np.random.default_rng(seed)
    rows = []

    for ev in events.itertuples(index=False):
        px = prices.get(ev.ticker)
        if px is None or px.empty:
            rows.append({"ticker": ev.ticker, "event_date": ev.event_date, "status": "brak notowań"})
            continue
        entry_idx = int(px.index.searchsorted(ev.event_date, side="right"))  # pierwsza sesja PO raporcie
        if entry_idx < 20 or entry_idx >= len(px):
            rows.append({"ticker": ev.ticker, "event_date": ev.event_date, "status": "brak notowań"})
            continue
        hist = px.iloc[entry_idx - 20:entry_idx]
        dollar_vol = float((hist["close"] * hist["volume"]).mean())
        if dollar_vol < min_dollar_vol:
            rows.append({"ticker": ev.ticker, "event_date": ev.event_date, "status": "mała płynność"})
            continue

        base = {"ticker": ev.ticker, "event_date": ev.event_date, "entry_date": px.index[entry_idx],
                "n_insiders": ev.n_insiders, "officer": ev.officer, "total_value": ev.total_value,
                "dollar_volume": dollar_vol, "status": "ok"}
        rets = _trade_returns(px, entry_idx, cost)
        spy_idx = int(spy.index.searchsorted(px.index[entry_idx]))
        spy_rets = _trade_returns(spy, spy_idx, 0.0) if spy_idx < len(spy) else {}
        row = {**base, "group": "insiderzy"}
        for h in HORIZONS:
            row[f"r{h}"] = rets.get(h)
            row[f"x{h}"] = rets[h] - spy_rets[h] if h in rets and h in spy_rets else None
        rows.append(row)

        # kontrola: losowe sesje w tej samej spółce (z pominięciem ±60 sesji od zdarzenia)
        candidates = np.setdiff1d(np.arange(20, len(px) - max(HORIZONS)),
                                  np.arange(entry_idx - 60, entry_idx + 60))
        for k in rng.choice(candidates, size=min(controls_per_event, len(candidates)), replace=False):
            rets_c = _trade_returns(px, int(k), cost)
            spy_k = int(spy.index.searchsorted(px.index[k]))
            spy_c = _trade_returns(spy, spy_k, 0.0) if spy_k < len(spy) else {}
            ctrl = {**base, "group": "losowe (te same spółki)", "entry_date": px.index[k]}
            for h in HORIZONS:
                ctrl[f"r{h}"] = rets_c.get(h)
                ctrl[f"x{h}"] = rets_c[h] - spy_c[h] if h in rets_c and h in spy_c else None
            rows.append(ctrl)
    return pd.DataFrame(rows)


def summarize_events(res: pd.DataFrame, split: str | None = None) -> pd.DataFrame:
    ok = res[res["status"] == "ok"].copy()
    if ok.empty:
        return pd.DataFrame()
    keys = ["group"]
    if split:
        cut = pd.Timestamp(split)
        ok["okres"] = np.where(pd.to_datetime(ok["entry_date"]) < cut, f"do {cut.date()}", f"od {cut.date()}")
        keys = ["okres", "group"]
    out = {}
    for name, g in ok.groupby(keys):
        stats = {"zdarzenia": len(g)}
        for h in HORIZONS:
            r, x = g[f"r{h}"].dropna() * 100, g[f"x{h}"].dropna() * 100
            stats[f"{h}d śr%"] = round(r.mean(), 2)
            stats[f"{h}d mediana%"] = round(r.median(), 2)
            stats[f"{h}d vs SPY%"] = round(x.mean(), 2)
            stats[f"{h}d trafność%"] = round(100 * (r > 0).mean(), 1)
        out[name] = stats
    return pd.DataFrame(out).T
