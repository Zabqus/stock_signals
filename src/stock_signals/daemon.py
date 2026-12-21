"""Tryb ciągły (np. kontener 24/7): skan i insiderzy o ustalonych godzinach + alerty o NOWYCH sygnałach.

Godziny w config/settings.yaml (sekcja daemon) są w strefie giełdy (America/New_York),
więc zmiana czasu letniego w USA i w Polsce nie przesuwa harmonogramu względem sesji.

Każde zadanie loguje na stdout (docker logs). Co pętlę zapisuje data/heartbeat –
healthcheck kontenera sprawdza, czy plik jest świeży.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from datetime import time as dtime
from typing import Callable
from zoneinfo import ZoneInfo

from stock_signals.config import DATA_DIR, Config, load_config

log = logging.getLogger("stock_signals.daemon")
HEARTBEAT = DATA_DIR / "heartbeat"
GRACE = timedelta(hours=2)  # zaległe zadanie (np. po restarcie) nadrabiamy, jeśli minęło < 2 h


@dataclass
class Job:
    name: str
    times: list[dtime]
    run: Callable[[Config], None]
    last_slot: datetime | None = field(default=None)


def parse_times(values: list[str]) -> list[dtime]:
    return sorted(dtime.fromisoformat(v) for v in values)


def due_slot(job: Job, now: datetime, weekdays_only: bool = True) -> datetime | None:
    """Ostatni termin zadania, który już minął (≤ GRACE temu) i jeszcze nie był wykonany."""
    if weekdays_only and now.weekday() >= 5:
        return None
    for t in reversed(job.times):
        slot = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        if slot <= now:
            if now - slot > GRACE or (job.last_slot is not None and job.last_slot >= slot):
                return None
            return slot
    return None


def _fresh_config(cfg: Config) -> Config:
    """Kopia konfiguracji z krótkim cache, żeby skan brał świeże dane."""
    fresh = load_config()
    fresh.settings.setdefault("data", {})["cache_hours"] = cfg.get("daemon", "fresh_cache_hours", 0.25)
    return fresh


def _alert(cfg: Config, picks: list, title: str) -> None:
    from stock_signals import storage
    from stock_signals.alerts import telegram
    from stock_signals.data.polymarket import fed_outlook

    new = storage.only_new(picks)
    log.info("%s: %d propozycji, nowych: %d", title, sum(a.is_signal for a in picks), len(new))
    for a in new:
        log.info("NOWE %s", a.summary().replace("\n", " | "))
    if not new:
        return
    token, chat = cfg.env.get("TELEGRAM_BOT_TOKEN"), cfg.env.get("TELEGRAM_CHAT_ID")
    if cfg.get("daemon", "alerts", True) and token and chat:
        if not telegram.send(telegram.format_message(new, title, fed_outlook()), token, chat):
            return  # nie oznaczamy jako wysłane – spróbujemy przy następnym terminie
    elif cfg.get("daemon", "alerts", True):
        log.warning("Brak TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID – propozycje tylko w logach.")
    storage.mark_sent(new)  # bez Telegrama też: po jego dodaniu nie zaleje Cię stara lista


def _paper(cfg: Config) -> None:
    """Rozlicza wirtualne pozycje i wysyła podsumowanie zamkniętych."""
    from stock_signals import paper
    from stock_signals.alerts import telegram

    closed = paper.update_trades(_fresh_config(cfg))
    for t in closed:
        log.info("Paper: zamknięto %s %s %+.2f%% (%s)", t["side"], t["ticker"], t["ret_pct"], t["exit_reason"])
    token, chat = cfg.env.get("TELEGRAM_BOT_TOKEN"), cfg.env.get("TELEGRAM_CHAT_ID")
    if closed and cfg.get("daemon", "paper_alerts", True) and token and chat:
        telegram.send(paper.format_closed(closed), token, chat)


def job_scan(cfg: Config) -> None:
    from stock_signals import storage
    from stock_signals.scanner import scan

    results = scan(_fresh_config(cfg))
    storage.save(results)          # propozycje → paper trading (paper.sync_scan_proposals)
    _alert(cfg, results, "Skan listy obserwowanych")
    _paper(cfg)


def job_insiders(cfg: Config) -> None:
    from stock_signals import paper
    from stock_signals.insider_scan import insider_ideas

    ideas = insider_ideas(_fresh_config(cfg))
    paper.open_trades(ideas, "insider")
    _alert(cfg, ideas, "Zakupy insiderów")
    _paper(cfg)


def build_jobs(cfg: Config) -> list[Job]:
    d = cfg.settings.get("daemon", {})
    return [
        Job("scan", parse_times(d.get("scan_times", ["16:45"])), job_scan),
        Job("insiders", parse_times(d.get("insider_times", ["08:00", "12:00", "16:45", "20:00"])), job_insiders),
    ]


def run_job(job: Job, cfg: Config) -> None:
    started = time.monotonic()
    log.info("Start: %s", job.name)
    try:
        job.run(cfg)
        log.info("Koniec: %s (%.0f s)", job.name, time.monotonic() - started)
    except Exception:
        log.exception("Zadanie %s nie powiodło się – spróbuję w kolejnym terminie", job.name)


def run_forever(run_now: bool = False) -> None:
    cfg = load_config()
    tz = ZoneInfo(cfg.get("daemon", "timezone", "America/New_York"))
    weekdays_only = bool(cfg.get("daemon", "weekdays_only", True))
    jobs = build_jobs(cfg)
    for j in jobs:
        log.info("Harmonogram %s: %s (%s%s)", j.name, ", ".join(t.strftime("%H:%M") for t in j.times),
                 tz.key, ", pon–pt" if weekdays_only else "")

    if cfg.get("daemon", "startup_message", True) and cfg.env.get("TELEGRAM_BOT_TOKEN"):
        from stock_signals.alerts import telegram
        telegram.send("stock_signals uruchomiony ✅", cfg.env["TELEGRAM_BOT_TOKEN"], cfg.env["TELEGRAM_CHAT_ID"])

    if run_now:
        for j in jobs:
            run_job(j, cfg)

    while True:
        now = datetime.now(tz)
        for j in jobs:
            slot = due_slot(j, now, weekdays_only)
            if slot is not None:
                j.last_slot = slot
                run_job(j, cfg)
        HEARTBEAT.parent.mkdir(parents=True, exist_ok=True)
        HEARTBEAT.write_text(datetime.now(tz).isoformat(timespec="seconds"))
        time.sleep(30)
