import numpy as np
import pandas as pd

from stock_signals.backtest import simulate
from stock_signals.indicators import add_indicators, rsi
from stock_signals.scoring import LONG, NEUTRAL, SHORT, Analysis, decide, score_series
from stock_signals.signals import compute_signals

SETTINGS = {
    "thresholds": {"min_score": 2.0},
    "risk": {"account_size": 10000, "risk_per_trade_pct": 1.0, "atr_stop_mult": 2.0, "reward_risk": 2.0,
             "horizon_days_long": 10, "horizon_days_short": 5},
    "costs": {"spread_bps": 0, "short_financing_bps_per_day": 0},
}


def make_df(closes) -> pd.DataFrame:
    c = pd.Series(closes, dtype=float, index=pd.bdate_range("2024-01-01", periods=len(closes)))
    return pd.DataFrame({"open": c.shift(1).fillna(c), "high": c * 1.01, "low": c * 0.99, "close": c,
                         "volume": 1_000_000.0})


def test_rsi_extremes():
    assert rsi(pd.Series(np.arange(1, 60, dtype=float))).iloc[-1] == 100
    assert rsi(pd.Series(np.arange(60, 1, -1, dtype=float))).iloc[-1] < 1


def test_uptrend_gives_bullish_trend_signal():
    df = add_indicators(make_df(np.linspace(100, 200, 260)))
    sig = compute_signals(df, {})
    assert sig["trend"].iloc[-1] == 1


def test_downtrend_gives_bearish_trend_signal():
    df = add_indicators(make_df(np.linspace(200, 100, 260)))
    assert compute_signals(df, {})["trend"].iloc[-1] == -1


def test_score_series_weights():
    sig = pd.DataFrame({"a": [1, -1, 0], "b": [1, 1, -1]})
    assert score_series(sig, {"a": 2, "b": 0.5}).tolist() == [2.5, -1.5, -0.5]


def test_decide_long_levels():
    a = decide(Analysis("X", pd.Timestamp("2024-01-01"), close=100, score=3, atr=2), SETTINGS)
    assert a.side == LONG
    assert a.stop == 96 and a.take_profit == 108
    assert a.qty == 25  # 100 ryzyka / 4 na akcję


def test_decide_short_and_neutral():
    a = decide(Analysis("X", pd.Timestamp("2024-01-01"), close=100, score=-3, atr=2), SETTINGS)
    assert a.side == SHORT and a.stop == 104 and a.take_profit == 92
    assert decide(Analysis("X", pd.Timestamp("2024-01-01"), close=100, score=1, atr=2), SETTINGS).side == NEUTRAL


def test_simulate_long_hits_take_profit():
    df = add_indicators(make_df(np.linspace(100, 160, 80)))
    score = pd.Series(0.0, index=df.index)
    score.iloc[40] = 3  # jeden sygnał
    trades = simulate("X", df, score, SETTINGS)
    assert len(trades) == 1
    assert trades[0].side == "LONG" and trades[0].ret_pct > 0


def test_nyse_sessions_skip_christmas_and_weekend():
    from stock_signals.market_calendar import add_sessions, exit_date
    assert add_sessions("2026-12-18", 1) == pd.Timestamp("2026-12-21")   # piątek → poniedziałek
    assert exit_date("2026-12-18", 5) == pd.Timestamp("2026-12-28")      # 21, 22, 23, 24, (25 święto), 28
    assert add_sessions("2027-03-25", 1) == pd.Timestamp("2027-03-29")   # Wielki Piątek 26.03.2027
