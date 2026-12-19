"""Skan listy spółek: dane → wskaźniki → sygnały → wynik → propozycja."""
from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd

from stock_signals.config import Config
from stock_signals.data.news import get_news, news_sentiment
from stock_signals.data.prices import get_prices
from stock_signals.indicators import add_indicators
from stock_signals.insider_events import recent_events
from stock_signals.market import describe_regime, regime_series
from stock_signals.scoring import Analysis, decide, score_series
from stock_signals.signals import RULES, compute_signals, describe

log = logging.getLogger(__name__)


@dataclass
class Prepared:
    """Dane jednej spółki po obróbce: wskaźniki, sygnały i wynik dla każdej sesji."""
    ticker: str
    df: pd.DataFrame
    signals: pd.DataFrame
    score: pd.Series


def load_prices(cfg: Config, ticker: str, period: str | None = None) -> pd.DataFrame:
    d = cfg.settings.get("data", {})
    return get_prices(ticker, period or d.get("period", "2y"), d.get("interval", "1d"), d.get("cache_hours", 12))


def load_regime(cfg: Config, period: str | None = None) -> pd.Series:
    bench = load_prices(cfg, cfg.benchmark, period)
    vix = load_prices(cfg, cfg.volatility_index, period) if cfg.volatility_index else None
    return regime_series(bench, vix, cfg.settings.get("thresholds", {}),
                         cfg.get("indicators", "sma_slow", 200))


def prepare(cfg: Config, ticker: str, regime: pd.Series | None, period: str | None = None) -> Prepared | None:
    raw = load_prices(cfg, ticker, period)
    if raw.empty or len(raw) < 60:
        log.warning("%s: za mało danych (%d sesji)", ticker, len(raw))
        return None
    df = add_indicators(raw, cfg.settings.get("indicators", {}))
    sig = compute_signals(df, cfg.settings.get("thresholds", {}))
    if regime is not None and not regime.empty:
        sig["market_regime"] = regime.reindex(df.index).ffill().fillna(0).astype(int)
    score = score_series(sig, cfg.settings.get("weights", {}))
    return Prepared(ticker, df, sig, score)


def _add_events(cfg: Config, a: Analysis, weights: dict, insider_events: pd.DataFrame | None = None) -> None:
    ev = cfg.settings.get("events", {})
    news = get_news(a.ticker, ev.get("news_lookback_days", 3), cfg.env.get("FINNHUB_API_KEY", ""))
    a.news = [n.title for n in news[:5]]
    sent = news_sentiment(news)
    scored = sum(n.sentiment != 0 for n in news)
    if abs(sent) >= 0.2 and scored >= ev.get("news_min_scored", 3) and weights.get("news_sentiment"):
        a.score += weights["news_sentiment"] * (1 if sent > 0 else -1)
        (a.bull if sent > 0 else a.bear).append(
            f"Wydźwięk newsów {sent:+.2f} ({scored} z {len(news)} nagłówków z wydźwiękiem)")

    # Zdarzenie insiderskie (OpenInsider): cluster buy albo zakup CEO/CFO – jedyny sygnał,
    # który w backteście bił losowe wejście (patrz insider_backtest).
    if insider_events is not None and weights.get("insider_buying"):
        mine = insider_events[insider_events["ticker"] == a.ticker]
        if not mine.empty:
            ev = mine.iloc[-1]
            who = "CEO/CFO/prezes" if ev["officer"] else f"{ev['n_insiders']} insiderów"
            a.score += weights["insider_buying"]
            a.bull.append(f"Insiderzy kupili za ${ev['total_value']:,.0f} ({who}, raport {ev['event_date'].date()})")


def analyze(cfg: Config, ticker: str, regime: pd.Series | None, with_events: bool = True,
            insider_events: pd.DataFrame | None = None) -> tuple[Analysis, Prepared] | None:
    p = prepare(cfg, ticker, regime)
    if p is None:
        return None
    row, sig_row = p.df.iloc[-1], p.signals.iloc[-1]
    a = Analysis(
        ticker=ticker, date=p.df.index[-1], close=float(row["close"]), score=float(p.score.iloc[-1]),
        rsi=float(row["rsi"]), vol_ratio=float(row["vol_ratio"]), atr=float(row["atr"]),
    )
    for rule in RULES:
        d = int(sig_row[rule.name])
        if d:
            (a.bull if d > 0 else a.bear).append(describe(rule, d, row))
    if "market_regime" in sig_row and int(sig_row["market_regime"]):
        d = int(sig_row["market_regime"])
        (a.bull if d > 0 else a.bear).append(describe_regime(d))

    weights = cfg.settings.get("weights", {})
    if with_events and cfg.settings.get("events", {}).get("enabled", True):
        _add_events(cfg, a, weights, insider_events)
    return decide(a, cfg.settings), p


def scan(cfg: Config, tickers: list[str] | None = None, with_events: bool = True) -> list[Analysis]:
    regime = load_regime(cfg)
    insider_events = None
    if with_events and cfg.settings.get("events", {}).get("enabled", True):
        try:
            insider_events = recent_events(cfg)
        except Exception as exc:
            log.warning("Insiderzy (OpenInsider) niedostępni: %s", exc)
    results: list[Analysis] = []
    for t in tickers or cfg.tickers:
        out = analyze(cfg, t, regime, with_events, insider_events)
        if out:
            results.append(out[0])
    return sorted(results, key=lambda a: abs(a.score), reverse=True)
