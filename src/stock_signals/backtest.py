"""Prosty backtest: jak sygnały cenowe sprawdzałyby się historycznie.

Zasady symulacji (celowo konserwatywne):
  * wejście na otwarciu sesji PO sygnale (nie da się kupić po cenie z sygnału),
  * SL i TP z ATR jak w bieżącym skanie; gdy w jednej sesji dotknięte oba – liczymy SL,
  * wyjście po upływie horyzontu na zamknięciu,
  * koszt: spread na wejściu i wyjściu, dla shortów dodatkowo swap CFD za każdą noc,
  * nie otwieramy nowej pozycji w tej samej spółce, dopóki poprzednia trwa.

Newsy i insiderzy nie wchodzą do backtestu (brak darmowej historii).
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from stock_signals.config import Config
from stock_signals.scanner import load_regime, prepare


@dataclass
class Trade:
    ticker: str
    side: str
    signal_date: pd.Timestamp
    entry_date: pd.Timestamp
    exit_date: pd.Timestamp
    entry: float
    exit: float
    exit_reason: str
    ret_pct: float


def simulate(ticker: str, df: pd.DataFrame, score: pd.Series, settings: dict, sides=("LONG", "SHORT")) -> list[Trade]:
    th, risk, costs = settings.get("thresholds", {}), settings.get("risk", {}), settings.get("costs", {})
    min_score = float(th.get("min_score", 2.5))
    stop_mult, rr = float(risk.get("atr_stop_mult", 2.0)), float(risk.get("reward_risk", 2.0))
    spread = float(costs.get("spread_bps", 5)) / 1e4
    fin = float(costs.get("short_financing_bps_per_day", 2)) / 1e4

    o, h, l, c, a = (df[k].to_numpy() for k in ("open", "high", "low", "close", "atr"))
    s = score.to_numpy()
    idx = df.index
    trades: list[Trade] = []
    busy_until = -1

    for i in range(1, len(df) - 1):
        if i <= busy_until or pd.isna(a[i]):
            continue
        if s[i] >= min_score and s[i - 1] < min_score and "LONG" in sides:
            side, d, horizon = "LONG", 1, int(risk.get("horizon_days_long", 10))
        elif s[i] <= -min_score and s[i - 1] > -min_score and "SHORT" in sides:
            side, d, horizon = "SHORT", -1, int(risk.get("horizon_days_short", 5))
        else:
            continue

        j0 = i + 1
        entry = o[j0]
        stop = entry - d * stop_mult * a[i]
        tp = entry + d * stop_mult * a[i] * rr
        exit_px, reason, j = None, "horyzont", j0
        for j in range(j0, min(j0 + horizon, len(df))):
            hit_stop = l[j] <= stop if d > 0 else h[j] >= stop
            hit_tp = h[j] >= tp if d > 0 else l[j] <= tp
            if hit_stop:
                exit_px, reason = stop, "SL"
                break
            if hit_tp:
                exit_px, reason = tp, "TP"
                break
        if exit_px is None:
            exit_px = c[j]

        gross = d * (exit_px - entry) / entry
        nights = (idx[j] - idx[j0]).days
        cost = 2 * spread + (fin * nights if d < 0 else 0)
        trades.append(Trade(ticker, side, idx[i], idx[j0], idx[j], float(entry), float(exit_px),
                            reason, round((gross - cost) * 100, 3)))
        busy_until = j
    return trades


def run_backtest(cfg: Config, tickers: list[str] | None = None, sides=("LONG", "SHORT")) -> pd.DataFrame:
    """Transakcje ze strategii ("sygnały") i z losowego wejścia ("losowe") jako punkt odniesienia.

    Losowe = wejście co drugą sesję w każdej spółce, z tym samym SL/TP, horyzontem i kosztami.
    Strategia ma sens tylko wtedy, gdy wyraźnie bije losowe wejście, i to w obu okresach.
    """
    period = cfg.get("data", "backtest_period", "5y")
    regime = load_regime(cfg, period)
    rows: list[dict] = []
    for t in tickers or cfg.tickers:
        p = prepare(cfg, t, regime, period)
        if p is None:
            continue
        rows += [{**vars(tr), "strategy": "sygnały"} for tr in simulate(t, p.df, p.score, cfg.settings, sides)]
        valid = p.df["atr"].notna()
        for side in sides:
            fake = pd.Series(0.0, index=p.df.index)
            fake.iloc[1::2] = 1.0 if side == "LONG" else -1.0
            random_settings = {**cfg.settings, "thresholds": {**cfg.settings.get("thresholds", {}), "min_score": 0.5}}
            rows += [{**vars(tr), "strategy": "losowe"}
                     for tr in simulate(t, p.df[valid], fake[valid], random_settings, (side,))]
    return pd.DataFrame(rows)


def summarize(trades: pd.DataFrame, split: str | None = None) -> pd.DataFrame:
    """Statystyki wg strategii i strony; z `split` (data) osobno przed i po tej dacie."""
    if trades.empty:
        return pd.DataFrame()
    trades = trades.copy()
    if "strategy" not in trades:
        trades["strategy"] = "sygnały"
    keys = ["strategy", "side"]
    if split:
        cut = pd.Timestamp(split)
        trades["okres"] = (pd.to_datetime(trades["signal_date"]) >= cut).map(
            {False: f"do {cut.date()}", True: f"od {cut.date()}"})
        keys = ["okres"] + keys

    def stats(g: pd.DataFrame) -> pd.Series:
        wins, losses = g.loc[g.ret_pct > 0, "ret_pct"], g.loc[g.ret_pct <= 0, "ret_pct"]
        return pd.Series({
            "transakcje": len(g),
            "trafność_%": round(100 * len(wins) / len(g), 1),
            "śr_wynik_%": round(g.ret_pct.mean(), 2),
            "suma_%": round(g.ret_pct.sum(), 1),
            "profit_factor": round(wins.sum() / -losses.sum(), 2) if losses.sum() < 0 else float("inf"),
            "najgorsza_%": round(g.ret_pct.min(), 2),
        })

    return trades.groupby(keys).apply(stats, include_groups=False)
