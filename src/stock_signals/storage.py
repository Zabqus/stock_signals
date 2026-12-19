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
