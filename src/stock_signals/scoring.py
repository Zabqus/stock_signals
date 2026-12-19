"""Łączenie sygnałów w wynik i propozycję long/short z wejściem, SL, TP i wielkością pozycji."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandas as pd

LONG, SHORT, NEUTRAL = "LONG", "SHORT", "-"


def score_series(signals: pd.DataFrame, weights: dict) -> pd.Series:
    """Wynik dla każdej sesji: suma(waga * kierunek)."""
    total = pd.Series(0.0, index=signals.index)
    for col in signals.columns:
        total += signals[col].fillna(0) * float(weights.get(col, 0))
    return total


@dataclass
class Analysis:
    ticker: str
    date: pd.Timestamp
    close: float
    score: float
    side: str = NEUTRAL
    bull: list[str] = field(default_factory=list)
    bear: list[str] = field(default_factory=list)
    entry: float | None = None
    stop: float | None = None
    take_profit: float | None = None
    horizon_days: int | None = None
    qty: int | None = None
    risk_amount: float | None = None
    rsi: float | None = None
    vol_ratio: float | None = None
    atr: float | None = None
    news: list[str] = field(default_factory=list)

    @property
    def is_signal(self) -> bool:
        return self.side != NEUTRAL

    def summary(self) -> str:
        lines = [f"{self.side} {self.ticker}  wynik {self.score:+.1f}  (zamknięcie {self.close:.2f})"]
        if self.is_signal:
            lines.append(
                f"  wejście ~{self.entry:.2f} | SL {self.stop:.2f} | TP {self.take_profit:.2f} | "
                f"horyzont {self.horizon_days} sesji | ~{self.qty} szt. (ryzyko {self.risk_amount:.0f})"
            )
        for r in self.bull:
            lines.append(f"  + {r}")
        for r in self.bear:
            lines.append(f"  - {r}")
        return "\n".join(lines)


def decide(analysis: Analysis, settings: dict) -> Analysis:
    """Uzupełnia stronę transakcji i poziomy na podstawie wyniku i ATR."""
    th, risk = settings.get("thresholds", {}), settings.get("risk", {})
    min_score = float(th.get("min_score", 2.5))
    if analysis.score >= min_score:
        analysis.side = LONG
    elif analysis.score <= -min_score:
        analysis.side = SHORT
    else:
        analysis.side = NEUTRAL
        return analysis

    atr = analysis.atr or 0.0
    if not atr or math.isnan(atr):
        analysis.side = NEUTRAL
        return analysis

    direction = 1 if analysis.side == LONG else -1
    entry = analysis.close
    stop_dist = float(risk.get("atr_stop_mult", 2.0)) * atr
    analysis.entry = entry
    analysis.stop = entry - direction * stop_dist
    analysis.take_profit = entry + direction * stop_dist * float(risk.get("reward_risk", 2.0))
    analysis.horizon_days = int(risk.get("horizon_days_long" if direction > 0 else "horizon_days_short", 5))
    analysis.risk_amount = float(risk.get("account_size", 10000)) * float(risk.get("risk_per_trade_pct", 1.0)) / 100
    analysis.qty = int(analysis.risk_amount // stop_dist) if stop_dist > 0 else 0
    return analysis
