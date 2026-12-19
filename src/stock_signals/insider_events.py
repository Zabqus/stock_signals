"""Zamiana pojedynczych zakupów insiderów w zdarzenia ("sygnał insiderski").

Zdarzenie powstaje, gdy w oknie `window_days` (wg daty raportu do SEC):
  * łączna wartość zakupów prawdziwych insiderów ≥ `min_value`, oraz
  * kupuje ≥ `min_insiders` różnych osób (tzw. cluster buy) ALBO kupuje CEO/CFO/prezes/przewodniczący.
Fundusze, które są wyłącznie 10% akcjonariuszem, pomijamy (to inwestorzy, nie insiderzy).

Data zdarzenia = data raportu, który domknął warunek – dopiero wtedy informacja jest publiczna.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from stock_signals.config import Config
from stock_signals.data.openinsider import get_purchases, is_insider, is_officer


@dataclass
class EventRules:
    window_days: int = 30
    min_value: float = 500_000
    min_insiders: int = 2
    officer_alone: bool = True
    min_price: float = 5.0

    @classmethod
    def from_settings(cls, settings: dict) -> "EventRules":
        cfg = settings.get("insiders", {})
        return cls(**{k: cfg[k] for k in cls.__dataclass_fields__ if k in cfg})


def build_events(purchases: pd.DataFrame, rules: EventRules | None = None) -> pd.DataFrame:
    rules = rules or EventRules()
    cols = ["event_date", "ticker", "company", "n_insiders", "total_value", "officer", "max_delta_own", "insiders"]
    if purchases.empty:
        return pd.DataFrame(columns=cols)
    df = purchases[purchases["title"].map(is_insider) & (purchases["price"] >= rules.min_price)].copy()
    df["officer"] = df["title"].map(is_officer)
    df = df.sort_values("filing_date")

    window = pd.Timedelta(days=rules.window_days)
    events = []
    for ticker, g in df.groupby("ticker", sort=False):
        last_event = None
        rows = g.to_dict("records")
        for i, row in enumerate(rows):
            now = row["filing_date"]
            if last_event is not None and now - last_event < window:
                continue  # to samo skupisko zakupów już dało zdarzenie
            recent = [r for r in rows[: i + 1] if now - r["filing_date"] <= window]
            people = {r["insider"] for r in recent}
            total = sum(r["value"] for r in recent)
            officer = any(r["officer"] for r in recent)
            if total >= rules.min_value and (len(people) >= rules.min_insiders or (officer and rules.officer_alone)):
                events.append({
                    "event_date": now.normalize(),
                    "ticker": ticker,
                    "company": row["company"],
                    "n_insiders": len(people),
                    "total_value": total,
                    "officer": officer,
                    "max_delta_own": max((r["delta_own"] for r in recent if pd.notna(r["delta_own"])), default=None),
                    "insiders": "; ".join(sorted({f'{r["insider"]} ({r["title"]})' for r in recent})),
                })
                last_event = now
    return pd.DataFrame(events, columns=cols).sort_values("event_date").reset_index(drop=True)


def recent_events(cfg: Config, days: int | None = None) -> pd.DataFrame:
    ins = cfg.settings.get("insiders", {})
    days = days or int(ins.get("lookback_days", 30))
    rules = EventRules.from_settings(cfg.settings)
    # zakupy z okna przed początkiem okresu też się liczą do „skupiska”
    purchases = get_purchases(date.today() - timedelta(days=days + rules.window_days),
                              cache_hours=cfg.get("data", "cache_hours", 12))
    events = build_events(purchases, rules)
    cutoff = pd.Timestamp(date.today() - timedelta(days=days))
    return events[events["event_date"] >= cutoff].reset_index(drop=True)
