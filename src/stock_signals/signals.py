"""Reguły sygnałów cenowych.

Każda reguła działa na całej historii naraz i zwraca serię z wartościami:
  +1 = sygnał byczy, -1 = niedźwiedzi, 0 = brak.
Dzięki temu ta sama logika służy do bieżącego skanu (ostatni wiersz)
i do backtestu (cała historia).

Nową regułę dodajesz tak: funkcja (df, thresholds) -> Series, wpis w RULES
i waga w config/settings.yaml (sekcja weights).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import pandas as pd


def _dir(bull: pd.Series, bear: pd.Series) -> pd.Series:
    return bull.fillna(False).astype(int) - bear.fillna(False).astype(int)


def trend(df: pd.DataFrame, th: dict) -> pd.Series:
    bull = (df["close"] > df["sma_fast"]) & (df["sma_fast"] > df["sma_slow"])
    bear = (df["close"] < df["sma_fast"]) & (df["sma_fast"] < df["sma_slow"])
    return _dir(bull, bear)


def macd_cross(df: pd.DataFrame, th: dict) -> pd.Series:
    n = th.get("macd_cross_lookback", 3)
    h = df["macd_hist"]
    up = ((h > 0) & (h.shift(1) <= 0)).astype(int).rolling(n, min_periods=1).max().astype(bool)
    down = ((h < 0) & (h.shift(1) >= 0)).astype(int).rolling(n, min_periods=1).max().astype(bool)
    return _dir(up & (h > 0), down & (h < 0))


def rsi_reversal(df: pd.DataFrame, th: dict) -> pd.Series:
    r = df["rsi"]
    rising, falling = r > r.shift(1), r < r.shift(1)
    bull = (r.rolling(3).min() < th.get("rsi_oversold", 30)) & rising
    bear = (r.rolling(3).max() > th.get("rsi_overbought", 70)) & falling
    return _dir(bull, bear)


def breakout(df: pd.DataFrame, th: dict) -> pd.Series:
    vol_ok = df["vol_ratio"] >= th.get("breakout_volume_ratio", 1.5)
    return _dir((df["close"] > df["high_n"]) & vol_ok, (df["close"] < df["low_n"]) & vol_ok)


def volume_spike(df: pd.DataFrame, th: dict) -> pd.Series:
    spike = df["vol_ratio"] >= th.get("volume_spike_ratio", 2.5)
    return _dir(spike & (df["close"] > df["open"]), spike & (df["close"] < df["open"]))


@dataclass(frozen=True)
class Rule:
    name: str
    func: Callable[[pd.DataFrame, dict], pd.Series]
    bull: str   # uzasadnienie dla +1 (może używać pól wiersza, np. {rsi:.0f})
    bear: str   # uzasadnienie dla -1


RULES: list[Rule] = [
    Rule("trend", trend,
         "Trend wzrostowy: cena > SMA50 > SMA200",
         "Trend spadkowy: cena < SMA50 < SMA200"),
    Rule("macd_cross", macd_cross,
         "MACD przeciął linię sygnału w górę",
         "MACD przeciął linię sygnału w dół"),
    Rule("rsi_reversal", rsi_reversal,
         "RSI odbija z wyprzedania (RSI {rsi:.0f})",
         "RSI zawraca z wykupienia (RSI {rsi:.0f})"),
    Rule("breakout", breakout,
         "Wybicie ponad szczyt 20 sesji przy wolumenie {vol_ratio:.1f}x",
         "Wybicie poniżej dołka 20 sesji przy wolumenie {vol_ratio:.1f}x"),
    Rule("volume_spike", volume_spike,
         "Nietypowy wolumen {vol_ratio:.1f}x średniej na wzrostowej świecy",
         "Nietypowy wolumen {vol_ratio:.1f}x średniej na spadkowej świecy"),
]


def compute_signals(df: pd.DataFrame, thresholds: dict) -> pd.DataFrame:
    """DataFrame: kolumna na regułę, wartości -1/0/+1."""
    return pd.DataFrame({r.name: r.func(df, thresholds) for r in RULES}, index=df.index)


def describe(rule: Rule, direction: int, row: pd.Series) -> str:
    template = rule.bull if direction > 0 else rule.bear
    try:
        return template.format(**row.to_dict())
    except (KeyError, ValueError):
        return template
