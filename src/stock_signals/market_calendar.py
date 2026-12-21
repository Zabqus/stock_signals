"""Kalendarz sesji giełdy NYSE: dni robocze bez świąt giełdowych USA.

Służy do przeliczania horyzontu w sesjach na daty (np. „wyjście po 5 sesjach” → konkretny dzień).
Skrócone sesje (np. 24.12) liczą się jako zwykłe sesje.
"""
from __future__ import annotations

import pandas as pd
from pandas.tseries.holiday import (
    AbstractHolidayCalendar,
    GoodFriday,
    Holiday,
    USLaborDay,
    USMartinLutherKingJr,
    USMemorialDay,
    USPresidentsDay,
    USThanksgivingDay,
    nearest_workday,
    sunday_to_monday,
)
from pandas.tseries.offsets import CustomBusinessDay


class NYSEHolidayCalendar(AbstractHolidayCalendar):
    rules = [
        Holiday("Nowy Rok", month=1, day=1, observance=sunday_to_monday),
        USMartinLutherKingJr,
        USPresidentsDay,
        GoodFriday,
        USMemorialDay,
        Holiday("Juneteenth", month=6, day=19, start_date="2022-01-01", observance=nearest_workday),
        Holiday("Dzień Niepodległości", month=7, day=4, observance=nearest_workday),
        USLaborDay,
        USThanksgivingDay,
        Holiday("Boże Narodzenie", month=12, day=25, observance=nearest_workday),
    ]


SESSION = CustomBusinessDay(calendar=NYSEHolidayCalendar())


def add_sessions(day, n: int) -> pd.Timestamp:
    """Data `n` sesji po `day` (n=1 → następna sesja)."""
    return pd.Timestamp(day).normalize() + n * SESSION


def exit_date(signal_date, horizon_sessions: int) -> pd.Timestamp:
    """Wejście na pierwszej sesji po sygnale, wyjście na zamknięciu `horizon_sessions`-tej sesji pozycji."""
    return add_sessions(signal_date, horizon_sessions)
