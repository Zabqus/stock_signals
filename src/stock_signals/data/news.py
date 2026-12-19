"""Newsy dla spółki + prosty wydźwięk (sentyment) na podstawie słownika.

Źródła:
  * Yahoo Finance (domyślnie, bez klucza),
  * Finnhub (jeśli w .env jest FINNHUB_API_KEY).

Sentyment słownikowy to celowo prosta wersja startowa. Lepszy wariant:
FinBERT (np. skill alphaear-sentiment) albo model LLM – podmień `score_headline`.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests

log = logging.getLogger(__name__)

POSITIVE = {
    "beat", "beats", "surge", "surges", "soar", "soars", "jump", "jumps", "rally", "record",
    "upgrade", "upgraded", "outperform", "raise", "raises", "raised", "strong", "growth",
    "buyback", "approval", "approved", "partnership", "wins", "bullish", "profit", "gain", "gains",
}
NEGATIVE = {
    "miss", "misses", "plunge", "plunges", "drop", "drops", "fall", "falls", "slump", "downgrade",
    "downgraded", "underperform", "cut", "cuts", "weak", "lawsuit", "probe", "investigation",
    "recall", "layoffs", "bearish", "loss", "losses", "warning", "warns", "fraud", "delay", "halt",
}
_WORD = re.compile(r"[a-z']+")


@dataclass
class NewsItem:
    title: str
    published: datetime
    source: str
    url: str
    sentiment: float  # -1..1


def score_headline(text: str) -> float:
    words = _WORD.findall(text.lower())
    pos = sum(w in POSITIVE for w in words)
    neg = sum(w in NEGATIVE for w in words)
    return 0.0 if pos == neg else (pos - neg) / (pos + neg)


def _from_yahoo(ticker: str) -> list[NewsItem]:
    import yfinance as yf

    items: list[NewsItem] = []
    for raw in yf.Ticker(ticker).news or []:
        c = raw.get("content", raw)  # nowszy i starszy format odpowiedzi
        title = c.get("title") or ""
        if not title:
            continue
        if c.get("pubDate"):
            published = datetime.fromisoformat(c["pubDate"].replace("Z", "+00:00"))
        elif c.get("providerPublishTime"):
            published = datetime.fromtimestamp(c["providerPublishTime"], tz=timezone.utc)
        else:
            continue
        provider = c.get("provider", {})
        source = provider.get("displayName", "") if isinstance(provider, dict) else str(c.get("publisher", ""))
        url = (c.get("canonicalUrl") or {}).get("url", "") if isinstance(c.get("canonicalUrl"), dict) else c.get("link", "")
        items.append(NewsItem(title, published, source, url, score_headline(title)))
    return items


def _from_finnhub(ticker: str, api_key: str, days: int) -> list[NewsItem]:
    today = datetime.now(timezone.utc).date()
    resp = requests.get(
        "https://finnhub.io/api/v1/company-news",
        params={"symbol": ticker, "from": str(today - timedelta(days=days)), "to": str(today), "token": api_key},
        timeout=15,
    )
    resp.raise_for_status()
    return [
        NewsItem(
            n.get("headline", ""),
            datetime.fromtimestamp(n.get("datetime", 0), tz=timezone.utc),
            n.get("source", ""),
            n.get("url", ""),
            score_headline(n.get("headline", "") + " " + n.get("summary", "")),
        )
        for n in resp.json()
        if n.get("headline")
    ]


def get_news(ticker: str, days: int = 3, finnhub_key: str = "") -> list[NewsItem]:
    try:
        items = _from_finnhub(ticker, finnhub_key, days) if finnhub_key else _from_yahoo(ticker)
    except Exception as exc:
        log.warning("Newsy dla %s niedostępne: %s", ticker, exc)
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    return sorted((n for n in items if n.published >= cutoff), key=lambda n: n.published, reverse=True)


def news_sentiment(items: list[NewsItem]) -> float:
    """Średni wydźwięk newsów z niezerowym sentymentem (-1..1)."""
    scored = [n.sentiment for n in items if n.sentiment != 0]
    return sum(scored) / len(scored) if scored else 0.0
