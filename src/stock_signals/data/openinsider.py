"""Zakupy insiderów z OpenInsider (dane z formularzy Form 4 w SEC), cały rynek USA.

W odróżnieniu od yfinance daje pełną historię (od 2003 r.), więc nadaje się do backtestu
i do wyszukiwania okazji poza listą obserwowanych spółek.

Pobieramy tylko zakupy na otwartym rynku (typ "P - Purchase"), miesiąc po miesiącu,
z cache na dysku: zamknięte miesiące pobiera się raz, bieżący odświeża po `cache_hours`.
"""
from __future__ import annotations

import io
import logging
import re
import time
from datetime import date

import pandas as pd
import requests

from stock_signals.config import DATA_DIR

log = logging.getLogger(__name__)
URL = "http://openinsider.com/screener"
CACHE_DIR = DATA_DIR / "cache" / "openinsider"
PAGE_LIMIT = 1000  # tyle wierszy zwraca jedna strona wyników
HEADERS = {"User-Agent": "Mozilla/5.0 (stock_signals research)"}

COLUMNS = ["filing_date", "trade_date", "ticker", "company", "insider", "title",
           "price", "qty", "delta_own", "value"]
OFFICER_RE = re.compile(r"\b(CEO|CFO|COO|Pres|President|COB|Chairman|CB)\b", re.I)


def _money(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(r"[^0-9.\-]", "", regex=True), errors="coerce")


def _normalize(raw: pd.DataFrame) -> pd.DataFrame:
    raw = raw.copy()
    raw.columns = [str(c).replace("\xa0", " ").strip() for c in raw.columns]
    df = pd.DataFrame({
        "filing_date": pd.to_datetime(raw["Filing Date"], errors="coerce"),
        "trade_date": pd.to_datetime(raw["Trade Date"], errors="coerce"),
        "ticker": raw["Ticker"].astype(str).str.strip().str.upper(),
        "company": raw["Company Name"].astype(str),
        "insider": raw["Insider Name"].astype(str),
        "title": raw["Title"].fillna("").astype(str),
        "price": _money(raw["Price"]),
        "qty": _money(raw["Qty"]),
        # "New" = wcześniej nie miał akcji; ">999%" = ogromny przyrost
        "delta_own": _money(raw["ΔOwn"].astype(str).replace({"New": "1000"})),
        "value": _money(raw["Value"]),
    })
    type_col = raw["Trade Type"].astype(str)
    return df[type_col.str.startswith("P")].dropna(subset=["filing_date", "ticker", "value"])


def _fetch_range(start: date, end: date, min_value_k: int) -> pd.DataFrame:
    params = {"s": "", "xp": 1, "vl": min_value_k, "fd": -1, "cnt": PAGE_LIMIT, "page": 1,
              "fdr": f"{start:%m/%d/%Y} - {end:%m/%d/%Y}"}
    frames = []
    while True:
        resp = requests.get(URL, params=params, headers=HEADERS, timeout=40)
        resp.raise_for_status()
        if "Ticker" not in resp.text:
            break
        tables = [t for t in pd.read_html(io.StringIO(resp.text)) if "Ticker" in t.columns]
        if not tables or tables[0].empty:
            break
        frames.append(tables[0])
        if len(tables[0]) < PAGE_LIMIT:
            break
        params["page"] += 1
        time.sleep(1)
    if not frames:
        return pd.DataFrame(columns=COLUMNS)
    return _normalize(pd.concat(frames, ignore_index=True))


def get_purchases(start: date | str, end: date | str | None = None, min_value_k: int = 100,
                  cache_hours: float = 12) -> pd.DataFrame:
    """Zakupy insiderów (wg daty złożenia raportu) w podanym okresie, wartość ≥ min_value_k tys. USD."""
    start = pd.Timestamp(start).date()
    end = pd.Timestamp(end or date.today()).date()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    frames = []
    for month in pd.period_range(start, end, freq="M"):
        m_start, m_end = month.start_time.date(), month.end_time.date()
        path = CACHE_DIR / f"{month}_{min_value_k}k.csv"
        # miesiąc jest kompletny w cache tylko, jeśli plik zapisano po jego końcu
        written = date.fromtimestamp(path.stat().st_mtime) if path.exists() else None
        complete = written is not None and written > m_end
        fresh = path.exists() and (complete or time.time() - path.stat().st_mtime < cache_hours * 3600)
        if fresh:
            df = pd.read_csv(path, parse_dates=["filing_date", "trade_date"])
        else:
            try:
                df = _fetch_range(m_start, min(m_end, date.today()), min_value_k)
            except Exception as exc:
                log.warning("OpenInsider %s niedostępny: %s", month, exc)
                df = pd.read_csv(path, parse_dates=["filing_date", "trade_date"]) if path.exists() \
                    else pd.DataFrame(columns=COLUMNS)
            else:
                df.to_csv(path, index=False)
                time.sleep(1)  # grzecznie wobec serwisu
        frames.append(df)
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS)
    out["filing_date"] = pd.to_datetime(out["filing_date"])
    mask = (out["filing_date"].dt.date >= start) & (out["filing_date"].dt.date <= end)
    return out[mask].sort_values("filing_date").reset_index(drop=True)


def is_insider(title: str) -> bool:
    """Prawdziwy insider (członek zarządu/rady), a nie wyłącznie fundusz z pakietem ≥10%."""
    roles = [r.strip() for r in str(title).split(",") if r.strip()]
    return any(r != "10%" for r in roles)


def is_officer(title: str) -> bool:
    return bool(OFFICER_RE.search(str(title)))
