"""
Bulk earnings calendar for the Screeners tab.

`earnings.py` answers "when does THIS symbol report?" one symbol at a time,
from Yahoo, cached per symbol for a day. That is right for the ER badge, which
only ever asks about symbols you track. It is useless for a screener: the S&P
500 universe would mean 500 network calls.

So this module asks the opposite question — "everything reporting in the next
N trading days" — which Finnhub answers in a single request, about 360 symbols
for a 15-day window. One call, cached for six hours.

The alert script (earnings_watchlist_alerts.py) uses the same Finnhub feed, so
the screener and the alerts agree on dates. The ER badge still comes from
Yahoo; the two sources occasionally disagree by a day on unconfirmed dates,
which is worth knowing but not worth 500 requests to avoid.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import date, datetime, timedelta

import requests

import apppaths

FINNHUB_BASE_URL = "https://finnhub.io/api/v1"
FINNHUB_FALLBACK_KEY = "d4fp1f1r01qgiiemlhk0d4fp1f1r01qgiiemlhkg"

WINDOW_TRADING_DAYS = 15
CACHE_SECONDS = 6 * 3600

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": {}, "window_end": None}


# ---------------------------------------------------------------- calendar
def _easter(year: int) -> date:
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    if n > 0:
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    d = date(year, month, 28)
    while (d + timedelta(days=1)).month == month:
        d += timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def market_holidays(year: int) -> set[date]:
    """NYSE full-day closures, computed so it keeps working next year."""
    return {
        _observed(date(year, 1, 1)),
        _nth_weekday(year, 1, 0, 3),                 # MLK
        _nth_weekday(year, 2, 0, 3),                 # Washington
        _easter(year) - timedelta(days=2),           # Good Friday
        _nth_weekday(year, 5, 0, -1),                # Memorial
        _observed(date(year, 6, 19)),                # Juneteenth
        _observed(date(year, 7, 4)),                 # Independence
        _nth_weekday(year, 9, 0, 1),                 # Labor
        _nth_weekday(year, 11, 3, 4),                # Thanksgiving
        _observed(date(year, 12, 25)),               # Christmas
    }


_HOLIDAYS: dict[int, set[date]] = {}


def is_trading_day(d: date) -> bool:
    if d.weekday() >= 5:
        return False
    if d.year not in _HOLIDAYS:
        _HOLIDAYS[d.year] = market_holidays(d.year)
    return d not in _HOLIDAYS[d.year]


def trading_days_between(start: date, end: date) -> int:
    """Trading days from start to end. Negative when end is in the past."""
    if end == start:
        return 0
    step = 1 if end > start else -1
    n, cur = 0, start
    while cur != end:
        cur += timedelta(days=step)
        if is_trading_day(cur):
            n += 1
    return n * step


def add_trading_days(d: date, n: int) -> date:
    step = 1 if n >= 0 else -1
    left, cur = abs(n), d
    while left:
        cur += timedelta(days=step)
        if is_trading_day(cur):
            left -= 1
    return cur


# ---------------------------------------------------------------- fetch
WHEN_LABEL = {"bmo": "BMO", "amc": "AMC", "": "—"}
# Spelled out for the screener column, matching the alert email wording.
WHEN_TEXT = {"bmo": "Before open", "amc": "After close", "": "—"}


def _fetch(today: date) -> tuple[dict, date]:
    key = os.getenv("FINNHUB_API_KEY", "").strip() or FINNHUB_FALLBACK_KEY
    end = add_trading_days(today, WINDOW_TRADING_DAYS)
    resp = requests.get(f"{FINNHUB_BASE_URL}/calendar/earnings",
                        params={"token": key, "from": today.isoformat(),
                                "to": end.isoformat()},
                        timeout=20)
    resp.raise_for_status()
    out = {}
    for r in resp.json().get("earningsCalendar", []) or []:
        sym = (r.get("symbol") or "").upper().strip()
        day = (r.get("date") or "").strip()
        if not sym or not day or sym in out:
            continue
        out[sym] = {"date": day, "when": (r.get("hour") or "").lower().strip()}
    return out, end


def calendar(force: bool = False, allow_fetch: bool = True) -> dict:
    """
    {symbol: {date, when, tminus}} for the rolling window.

    Never raises: a failed fetch returns the last good copy, or an empty dict.
    A screener that shows nothing is better than a screener that 500s.
    """
    today = date.today()
    with _lock:
        fresh = (time.time() - _cache["at"]) < CACHE_SECONDS
        if fresh and not force and _cache["data"]:
            return _cache["data"]
        if not allow_fetch:
            # Page renders take whatever is cached rather than waiting on a
            # network call, exactly as the per-symbol path does.
            return _cache["data"]
    try:
        raw, end = _fetch(today)
    except Exception as exc:
        print(f"[earnings_calendar] fetch failed: {type(exc).__name__}: {exc}")
        return _cache["data"]

    data = {}
    for sym, info in raw.items():
        try:
            ed = date.fromisoformat(info["date"])
        except ValueError:
            continue
        data[sym] = {**info, "tminus": trading_days_between(today, ed)}

    with _lock:
        _cache.update(at=time.time(), data=data, window_end=end)
    return data


def window_label() -> str:
    return f"next {WINDOW_TRADING_DAYS} trading days"
