"""Oczekiwania rynku co do decyzji Fed z rynków predykcyjnych Polymarket.

Ceny zakładów to prawdopodobieństwa przypisywane przez graczy (np. 0.82 = 82%).
To kontekst makro (stopy procentowe mocno ruszają indeksami), a nie sygnał do punktowania:
nie ma darmowej historii, żeby to rzetelnie przetestować.

Pomysł zaczerpnięty ze skilla alphaear-news (PolymarketTools), ale filtrowany
do zakładów o Fed, bo domyślna lista „najpopularniejszych” to głównie polityka.
"""
from __future__ import annotations

import json
import logging

import requests

log = logging.getLogger(__name__)
URL = "https://gamma-api.polymarket.com/events"
OUTCOME_PL = {
    "No change": "bez zmian",
    "25 bps decrease": "obniżka 25 pb",
    "50+ bps decrease": "obniżka 50+ pb",
    "25 bps increase": "podwyżka 25 pb",
    "50+ bps increase": "podwyżka 50+ pb",
}


def fed_outlook(meetings: int = 2, min_prob: float = 0.05) -> list[str]:
    """Np. ['Fed – styczeń (2027-01-28): podwyżka 25 pb 82%, bez zmian 16%', ...]."""
    try:
        resp = requests.get(URL, params={"tag_slug": "fed-rates", "active": "true", "closed": "false",
                                         "limit": 100}, timeout=20)
        resp.raise_for_status()
        events = resp.json()
    except Exception as exc:
        log.warning("Polymarket niedostępny: %s", exc)
        return []

    decisions = sorted((e for e in events if str(e.get("title", "")).lower().startswith("fed decision in")),
                       key=lambda e: e.get("endDate", ""))
    lines = []
    for ev in decisions[:meetings]:
        outcomes = []
        for m in ev.get("markets", []):
            if m.get("closed"):
                continue
            try:
                prob = float(json.loads(m.get("outcomePrices") or "[]")[0])
            except (ValueError, IndexError, TypeError):
                continue
            if prob >= min_prob:
                name = m.get("groupItemTitle", "")
                outcomes.append((prob, OUTCOME_PL.get(name, name)))
        if outcomes:
            text = ", ".join(f"{name} {prob:.0%}" for prob, name in sorted(outcomes, reverse=True))
            lines.append(f"{ev['title']} ({str(ev.get('endDate', ''))[:10]}): {text}")
    return [f"Polymarket – {line}" for line in lines]
