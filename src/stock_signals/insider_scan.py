"""Skaner zakupów insiderów na całym rynku USA (nie tylko lista obserwowanych).

Pokazuje świeże zdarzenia insiderskie (patrz insider_events) w spółkach na tyle płynnych,
żeby dało się nimi handlować, z kontekstem cenowym i poziomami ryzyka.

Wyniki historyczne (insider_backtest, 2022–2026): wejście dzień po raporcie i trzymanie
20 sesji dawało ok. 5 pp wyższą trafność i wyższą medianę zwrotu niż losowe wejście
w te same spółki. Średni zwrot nie był istotnie wyższy – to przewaga skromna.
Dlatego poziomy: SL z ATR (do wielkości pozycji), bez TP, wyjście po `horizon_days`.
"""
from __future__ import annotations

import logging
import pandas as pd

from stock_signals.config import Config
from stock_signals.insider_events import recent_events
from stock_signals.scanner import load_regime, prepare
from stock_signals.scoring import LONG, NEUTRAL, Analysis, set_levels
from stock_signals.signals import RULES, describe

log = logging.getLogger(__name__)


def insider_ideas(cfg: Config, days: int | None = None) -> list[Analysis]:
    ins = cfg.settings.get("insiders", {})
    min_dollar_vol = float(ins.get("min_dollar_volume", 10_000_000))
    horizon = int(ins.get("horizon_days", 20))
    weight = float(cfg.settings.get("weights", {}).get("insider_buying", 1.0))
    regime = load_regime(cfg)

    ideas = []
    for ev in recent_events(cfg, days).itertuples(index=False):
        p = prepare(cfg, ev.ticker, regime)
        if p is None:
            continue
        row = p.df.iloc[-1]
        dollar_vol = float((p.df["close"] * p.df["volume"]).tail(20).mean())
        if dollar_vol < min_dollar_vol:
            log.debug("%s: za mała płynność (%.1f mln USD/dzień)", ev.ticker, dollar_vol / 1e6)
            continue

        entry_px = p.df.loc[p.df.index > ev.event_date, "open"]
        since = (row["close"] / entry_px.iloc[0] - 1) if len(entry_px) else 0.0
        sessions_since = len(entry_px)
        who = "CEO/CFO/prezes" if ev.officer else f"{ev.n_insiders} insiderów"
        a = Analysis(
            ticker=ev.ticker, date=p.df.index[-1], close=float(row["close"]), score=weight,
            side=LONG, rsi=float(row["rsi"]), vol_ratio=float(row["vol_ratio"]), atr=float(row["atr"]),
            bull=[f"Insiderzy kupili za ${ev.total_value:,.0f} ({who}, raport {ev.event_date.date()})",
                  f"Od raportu: {sessions_since} sesji, kurs {since:+.1%}"],
            news=[ev.company, ev.insiders],
            tag=f"insider:{ev.ticker}:{ev.event_date.date()}",
            extra={"company": ev.company, "insiders": ev.insiders, "value": float(ev.total_value),
                   "who": who, "report_date": ev.event_date, "since_pct": float(since) * 100,
                   "sessions_since": sessions_since, "horizon": horizon},
        )
        expired = sessions_since >= horizon
        if expired:  # pokazujemy, ale to już nie jest propozycja
            a.side = NEUTRAL
            a.bear.append(f"Minęło już {sessions_since} sesji – okno {horizon} sesji z backtestu się skończyło")
        for rule in RULES:  # kontekst techniczny (bez wpływu na wynik – nie dawał przewagi)
            d = int(p.signals.iloc[-1][rule.name])
            if d:
                (a.bull if d > 0 else a.bear).append("[tech] " + describe(rule, d, row))
        if not expired:
            set_levels(a, cfg.settings, horizon - sessions_since, use_take_profit=False)
        ideas.append((sessions_since, -ev.total_value, a))
    # najświeższe, a przy równej świeżości największe zakupy na górze
    return [a for *_, a in sorted(ideas, key=lambda t: t[:2])]
