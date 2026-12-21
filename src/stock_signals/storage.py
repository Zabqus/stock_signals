"""Historia propozycji w SQLite (data/signals.db) – do późniejszej oceny, co działało."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from stock_signals.config import DATA_DIR
from stock_signals.scoring import Analysis

DB_PATH = DATA_DIR / "signals.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    bar_date TEXT NOT NULL,
    ticker TEXT NOT NULL,
    side TEXT NOT NULL,
    score REAL NOT NULL,
    close REAL, entry REAL, stop REAL, take_profit REAL,
    horizon_days INTEGER, qty INTEGER,
    reasons TEXT,
    UNIQUE (bar_date, ticker, side)
);
CREATE TABLE IF NOT EXISTS alerts_sent (
    key TEXT PRIMARY KEY,
    sent_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,            -- 'scan' albo 'insider'
    tag TEXT NOT NULL UNIQUE,        -- jedna wirtualna pozycja na sygnał
    ticker TEXT NOT NULL,
    side TEXT NOT NULL,
    score REAL,
    signal_date TEXT NOT NULL,       -- sesja, z której pochodzi sygnał
    signal_close REAL,
    stop_dist REAL NOT NULL,         -- odległość SL od wejścia (z ATR)
    tp_dist REAL,                    -- odległość TP od wejścia; NULL = bez TP
    exit_by TEXT NOT NULL,           -- ostatnia sesja pozycji (kalendarz NYSE)
    status TEXT NOT NULL DEFAULT 'pending',   -- pending → open → closed
    entry_date TEXT, entry_price REAL, stop REAL, take_profit REAL,
    exit_date TEXT, exit_price REAL, exit_reason TEXT,
    ret_pct REAL,                    -- wynik po kosztach, %
    spy_ret_pct REAL,                -- S&P 500 w tych samych dniach, %
    last_price REAL, last_date TEXT,
    reasons TEXT
);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    return con


def save(analyses: list[Analysis]) -> int:
    """Zapisuje tylko propozycje (LONG/SHORT). Ten sam ticker/dzień/strona – raz."""
    rows = [
        (datetime.now().isoformat(timespec="seconds"), a.date.strftime("%Y-%m-%d"), a.ticker, a.side,
         a.score, a.close, a.entry, a.stop, a.take_profit, a.horizon_days, a.qty,
         json.dumps({"bull": a.bull, "bear": a.bear}, ensure_ascii=False))
        for a in analyses if a.is_signal
    ]
    with connect() as con:
        cur = con.executemany(
            "INSERT OR IGNORE INTO proposals (created_at, bar_date, ticker, side, score, close, entry, stop,"
            " take_profit, horizon_days, qty, reasons) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        return cur.rowcount


def alert_key(a: Analysis) -> str:
    return a.tag or f"scan:{a.ticker}:{a.side}:{a.date:%Y-%m-%d}"


def only_new(analyses: list[Analysis]) -> list[Analysis]:
    """Propozycje, o których jeszcze nie było alertu (bez zapisywania)."""
    picks = [a for a in analyses if a.is_signal]
    if not picks:
        return []
    with connect() as con:
        seen = {r[0] for r in con.execute("SELECT key FROM alerts_sent")}
    return [a for a in picks if alert_key(a) not in seen]


def mark_sent(analyses: list[Analysis]) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as con:
        con.executemany("INSERT OR IGNORE INTO alerts_sent (key, sent_at) VALUES (?, ?)",
                        [(alert_key(a), now) for a in analyses])
