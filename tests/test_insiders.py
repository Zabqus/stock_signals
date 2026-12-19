import pandas as pd

from stock_signals.data.openinsider import _normalize, is_insider, is_officer
from stock_signals.insider_events import EventRules, build_events


def purchase(day, ticker, insider, title, value, price=20.0):
    return {"filing_date": pd.Timestamp(day), "trade_date": pd.Timestamp(day), "ticker": ticker,
            "company": f"{ticker} Inc", "insider": insider, "title": title, "price": price,
            "qty": value / price, "delta_own": 5.0, "value": value}


def test_titles():
    assert is_insider("Dir") and is_insider("CEO, 10%") and not is_insider("10%")
    assert is_officer("Pres, CEO") and is_officer("CFO") and not is_officer("Dir")


def test_cluster_buy_creates_one_event():
    p = pd.DataFrame([
        purchase("2024-03-01", "ABC", "Smith", "Dir", 300_000),
        purchase("2024-03-10", "ABC", "Jones", "Dir", 300_000),   # domyka warunek: 2 osoby, 600k
        purchase("2024-03-15", "ABC", "Brown", "Dir", 300_000),   # to samo skupisko – bez nowego zdarzenia
    ])
    ev = build_events(p, EventRules())
    assert len(ev) == 1
    assert ev.iloc[0]["event_date"] == pd.Timestamp("2024-03-10")
    assert ev.iloc[0]["n_insiders"] == 2


def test_single_director_or_fund_is_not_enough():
    p = pd.DataFrame([
        purchase("2024-03-01", "ABC", "Smith", "Dir", 2_000_000),
        purchase("2024-03-01", "XYZ", "Big Fund LP", "10%", 50_000_000),
    ])
    assert build_events(p, EventRules()).empty


def test_officer_alone_and_penny_filter():
    p = pd.DataFrame([
        purchase("2024-03-01", "ABC", "Smith", "CEO", 600_000),
        purchase("2024-03-01", "PNY", "Doe", "CEO", 600_000, price=1.5),
    ])
    ev = build_events(p, EventRules())
    assert ev["ticker"].tolist() == ["ABC"]


def test_normalize_openinsider_table():
    raw = pd.DataFrame({
        "X": ["M"], "Filing\xa0Date": ["2026-12-18 20:54:04"], "Trade\xa0Date": ["2026-12-16"],
        "Ticker": ["dal "], "Company\xa0Name": ["Delta"], "Insider\xa0Name": ["Someone"], "Title": ["CEO"],
        "Trade\xa0Type": ["P - Purchase"], "Price": ["$80.83"], "Qty": ["+3,815"], "Owned": ["69"],
        "ΔOwn": ["New"], "Value": ["+$308,416"], "1d": [None], "1w": [None], "1m": [None], "6m": [None],
    })
    df = _normalize(raw)
    assert df.iloc[0]["ticker"] == "DAL"
    assert df.iloc[0]["value"] == 308416 and df.iloc[0]["price"] == 80.83 and df.iloc[0]["delta_own"] == 1000
