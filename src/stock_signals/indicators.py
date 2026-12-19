"""Wskaźniki techniczne liczone w czystym pandas (bez dodatkowych bibliotek)."""
from __future__ import annotations

import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = gain / loss
    out = 100 - 100 / (1 + rs)
    return out.where(loss != 0, 100.0).where(gain.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return pd.DataFrame({"macd": line, "macd_signal": sig, "macd_hist": line - sig})


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def add_indicators(df: pd.DataFrame, cfg: dict | None = None) -> pd.DataFrame:
    """Zwraca kopię df z dopisanymi kolumnami wskaźników."""
    cfg = cfg or {}
    out = df.copy()
    c = out["close"]
    out["sma_fast"] = sma(c, cfg.get("sma_fast", 50))
    out["sma_slow"] = sma(c, cfg.get("sma_slow", 200))
    out["ema_short"] = ema(c, cfg.get("ema_short", 20))
    out["rsi"] = rsi(c, cfg.get("rsi_period", 14))
    out = out.join(macd(c))
    out["atr"] = atr(out, cfg.get("atr_period", 14))
    vol_n = cfg.get("volume_avg", 20)
    out["vol_avg"] = out["volume"].rolling(vol_n, min_periods=vol_n).mean().shift(1)
    out["vol_ratio"] = out["volume"] / out["vol_avg"]
    lb = cfg.get("breakout_lookback", 20)
    out["high_n"] = out["high"].rolling(lb, min_periods=lb).max().shift(1)  # szczyt poprzednich N sesji
    out["low_n"] = out["low"].rolling(lb, min_periods=lb).min().shift(1)
    return out
