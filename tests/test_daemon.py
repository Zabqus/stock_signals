from datetime import datetime, time
from zoneinfo import ZoneInfo

import pandas as pd

from stock_signals import storage
from stock_signals.daemon import Job, due_slot
from stock_signals.scoring import Analysis

NY = ZoneInfo("America/New_York")


def job():
    return Job("scan", [time(8, 0), time(16, 45)], lambda cfg: None)


def test_due_after_slot_and_only_once():
    j = job()
    now = datetime(2026, 12, 17, 16, 50, tzinfo=NY)  # czwartek
    slot = due_slot(j, now)
    assert slot == datetime(2026, 12, 17, 16, 45, tzinfo=NY)
    j.last_slot = slot
    assert due_slot(j, now) is None


def test_not_due_before_first_slot_weekend_or_too_late():
    assert due_slot(job(), datetime(2026, 12, 17, 7, 59, tzinfo=NY)) is None
    assert due_slot(job(), datetime(2026, 12, 19, 16, 50, tzinfo=NY)) is None   # sobota
    assert due_slot(job(), datetime(2026, 12, 17, 19, 0, tzinfo=NY)) is None    # > 2 h po terminie


def test_alert_dedupe(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "t.db")
    a = Analysis("ABC", pd.Timestamp("2026-12-18"), close=10, score=3, side="LONG")
    b = Analysis("XYZ", pd.Timestamp("2026-12-18"), close=10, score=1, side="LONG", tag="insider:XYZ:2026-12-17")
    assert storage.only_new([a, b]) == [a, b]
    storage.mark_sent([a])
    assert storage.only_new([a, b]) == [b]
