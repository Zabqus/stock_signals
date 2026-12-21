import pandas as pd
import pytest

from stock_signals import paper, storage
from stock_signals.config import Config
from stock_signals.scoring import Analysis

COSTS = {"spread_bps": 0, "short_financing_bps_per_day": 0}


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "t.db")


def bars(day0, rows):
    """rows: lista (open, high, low, close) dla kolejnych sesji od day0."""
    idx = pd.bdate_range(day0, periods=len(rows))
    return pd.DataFrame(rows, index=idx, columns=["open", "high", "low", "close"]).assign(volume=1e6)


def trade(**kw):
    base = {"side": "LONG", "status": "pending", "signal_date": "2026-12-01", "exit_by": "2026-12-08",
            "stop_dist": 5.0, "tp_dist": 10.0, "entry_date": None, "entry_price": None, "stop": None,
            "take_profit": None}
    return {**base, **kw}


def test_long_enters_next_open_and_hits_tp():
    px = bars("2026-12-01", [(100, 101, 99, 100), (102, 104, 101, 103), (103, 113, 102, 112)])
    upd = paper.settle(trade(), px, None, COSTS)
    assert upd["entry_date"] == "2026-12-02" and upd["entry_price"] == 102
    assert upd["stop"] == 97 and upd["take_profit"] == 112
    assert upd["status"] == "closed" and upd["exit_reason"] == "TP" and upd["ret_pct"] == pytest.approx(9.804, 1e-3)


def test_short_stop_wins_when_both_hit_same_day():
    px = bars("2026-12-01", [(100, 101, 99, 100), (100, 106, 89, 95)])
    upd = paper.settle(trade(side="SHORT"), px, None, COSTS)
    assert upd["exit_reason"] == "SL" and upd["exit_price"] == 105 and upd["ret_pct"] < 0


def test_time_exit_and_still_open():
    rows = [(100, 101, 99, 100)] + [(100, 101, 99, 100.5)] * 7
    px = bars("2026-12-01", rows)
    still = paper.settle(trade(), px.iloc[:4], None, COSTS)          # przed exit_by
    assert still["status"] == "open" and "exit_reason" not in still
    done = paper.settle(trade(), px, None, COSTS)                     # exit_by = 08.12
    assert done["exit_reason"] == "czas" and done["exit_date"] == "2026-12-08"


def test_no_tp_for_insider_trade():
    px = bars("2026-12-01", [(100, 101, 99, 100), (100, 150, 99, 140)])
    upd = paper.settle(trade(tp_dist=None), px, None, COSTS)
    assert upd["take_profit"] is None and upd["status"] == "open"


def test_scan_does_not_stack_positions_and_insiders_dedupe_by_event():
    def a(day, tag=""):
        return Analysis("ABC", pd.Timestamp(day), close=100, score=3, side="LONG", entry=100, stop=95,
                        take_profit=110, horizon_days=5, tag=tag)
    assert paper.open_trades([a("2026-12-01")], "scan") == 1
    assert paper.open_trades([a("2026-12-02")], "scan") == 0         # pozycja ABC LONG już otwarta
    ev = "insider:ABC:2026-11-30"
    assert paper.open_trades([a("2026-12-01", ev)], "insider") == 1
    assert paper.open_trades([a("2026-12-02", ev)], "insider") == 0  # to samo zdarzenie


def test_update_and_summary_end_to_end():
    px = bars("2026-12-01", [(100, 101, 99, 100), (100, 111, 99, 110)])
    paper.open_trades([Analysis("ABC", pd.Timestamp("2026-12-01"), close=100, score=3, side="LONG", entry=100,
                                stop=95, take_profit=110, horizon_days=5)], "scan")
    cfg = Config(settings={"costs": COSTS}, tickers=["ABC"])
    closed = paper.update_trades(cfg, load=lambda t: px)
    assert len(closed) == 1 and closed[0]["exit_reason"] == "TP"
    s = paper.summary(paper.load_trades())
    assert s.loc[("scan", "LONG"), "zamknięte"] == 1 and s.loc[("scan", "LONG"), "trafność %"] == 100


def test_unfinished_session_is_ignored():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    px = bars("2026-12-17", [(1, 1, 1, 1)] * 3)                         # 17, 18, 21.12
    ny = ZoneInfo("America/New_York")
    assert paper.completed_sessions(px, datetime(2026, 12, 21, 11, 0, tzinfo=ny)).index[-1] == pd.Timestamp("2026-12-18")
    assert paper.completed_sessions(px, datetime(2026, 12, 21, 16, 30, tzinfo=ny)).index[-1] == pd.Timestamp("2026-12-21")
