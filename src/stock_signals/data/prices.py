"""Notowania OHLCV z Yahoo Finance (darmowe, nieoficjalne) z prostym cache na dysku.

Żeby podmienić źródło (Polygon, Twelve Data, Alpaca…), wystarczy napisać funkcję
o tej samej sygnaturze co `get_prices`, zwracającą DataFrame z kolumnami
open, high, low, close, volume i indeksem dat.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import pandas as pd

from stock_signals.config import DATA_DIR

log = logging.getLogger(__name__)
CACHE_DIR = DATA_DIR / "cache"
COLUMNS = ["open", "high", "low", "close", "volume"]


def _cache_path(ticker: str, period: str, interval: str) -> Path:
    safe = ticker.replace("^", "_").replace("/", "_").replace("=", "_")
    return CACHE_DIR / f"{safe}_{period}_{interval}.csv"


def _download(ticker: str, period: str, interval: str) -> pd.DataFrame:
    import yfinance as yf

    df = yf.Ticker(ticker).history(period=period, interval=interval, auto_adjust=True)
    if df is None or df.empty:
        return pd.DataFrame(columns=COLUMNS)
    df = df.rename(columns=str.lower)[COLUMNS]
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df.index.name = "date"
    return df.dropna(subset=["close"])


def get_prices(ticker: str, period: str = "2y", interval: str = "1d",
               cache_hours: float = 12, use_cache: bool = True) -> pd.DataFrame:
    path = _cache_path(ticker, period, interval)
    if use_cache and path.exists() and (time.time() - path.stat().st_mtime) < cache_hours * 3600:
        return pd.read_csv(path, index_col="date", parse_dates=True)

    try:
        df = _download(ticker, period, interval)
    except Exception as exc:  # sieć, limit zapytań, zmiana API Yahoo
        log.warning("Nie udało się pobrać %s: %s", ticker, exc)
        if path.exists():
            return pd.read_csv(path, index_col="date", parse_dates=True)
        return pd.DataFrame(columns=COLUMNS)

    if not df.empty:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        df.to_csv(path)
    return df
