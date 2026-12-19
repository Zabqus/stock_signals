"""Kondycja całego rynku (S&P 500 + VIX) jako dodatkowy sygnał.

+1: benchmark nad SMA200 i spokojny VIX  → sprzyja longom
-1: benchmark pod SMA200 albo VIX w strefie strachu → sprzyja shortom
 0: pomiędzy
"""
from __future__ import annotations

import pandas as pd

from stock_signals.indicators import sma


def regime_series(bench: pd.DataFrame, vix: pd.DataFrame | None, th: dict, sma_slow: int = 200) -> pd.Series:
    if bench is None or bench.empty:
        return pd.Series(dtype=int)
    above = bench["close"] > sma(bench["close"], sma_slow)
    below = bench["close"] < sma(bench["close"], sma_slow)

    if vix is not None and not vix.empty:
        v = vix["close"].reindex(bench.index).ffill()
        calm = v < th.get("vix_calm", 20)
        fear = v > th.get("vix_fear", 30)
    else:
        calm = pd.Series(True, index=bench.index)
        fear = pd.Series(False, index=bench.index)

    bull = above & calm & ~fear
    bear = below | fear
    return bull.astype(int) - bear.astype(int)


def describe_regime(value: int) -> str:
    return {
        1: "Rynek byczy: S&P 500 nad SMA200, VIX spokojny",
        -1: "Rynek słaby: S&P 500 pod SMA200 lub VIX wysoki",
    }.get(int(value), "Rynek neutralny")
