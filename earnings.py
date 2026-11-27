"""
Earnings calendar — next confirmed or estimated report date per symbol.

A row showing BUY two days before earnings deserves a chip saying so: the
signal is computed on price history that knows nothing about the event about
to reprice the stock.

Source is Yahoo via yfinance, free and keyless. One network call per symbol,
so results are cached on disk for a day — earnings dates move rarely, and a
day-old date is never wrong by more than a day.

Only equities and funds have earnings. Forex, crypto, futures, indices and
bonds are skipped without a network call.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime

import apppaths

CACHE_FILE = str(apppaths.data("earnings_cache.json"))
CACHE_MAX_AGE = 24 * 3600
NEAR_DAYS = 7          # inside this many days the chip turns loud

# Classes that can report earnings at all.
EARNINGS_CLASSES = {"stock", "fund"}

_lock = threading.Lock()
_mem: dict[str, dict] = {}
_loaded = False


def _load() -> None:
    global _loaded
    if _loaded:
        return
    try:
        with open(CACHE_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            _mem.update(data)
    except Exception:
        pass
    _loaded = True


def _save() -> None:
    try:
        tmp = CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_mem, fh)
        os.replace(tmp, CACHE_FILE)      # never truncate the real file in place
    except Exception:
        pass


def _fetch(symbol: str) -> dict:
    """Next earnings date at or after today, plus the most recent past one."""
    import pandas as pd
    import yfinance as yf

    nxt = prev = None
    try:
        df = yf.Ticker(symbol).get_earnings_dates(limit=16)
        if df is not None and len(df):
            today = pd.Timestamp.now().normalize()
            for ts in sorted(df.index):
                d = ts.tz_localize(None) if ts.tzinfo else ts
                iso = d.date().isoformat()
                if d.normalize() >= today:
                    if nxt is None:
                        nxt = iso
                else:
                    prev = iso
    except Exception:
        pass
    return {"next": nxt, "prev": prev, "at": time.time()}


def for_symbol(symbol: str, cls: str = "stock",
               allow_fetch: bool = True) -> dict | None:
    """
    Cached earnings info for one symbol, or None when it cannot have any.

    With allow_fetch False this only reads the cache, so page renders never
    block on a network call for a symbol nobody has looked up yet.
    """
    if cls not in EARNINGS_CLASSES:
        return None
    symbol = symbol.upper()
    with _lock:
        _load()
        hit = _mem.get(symbol)
        if hit and (time.time() - hit.get("at", 0)) < CACHE_MAX_AGE:
            return hit
        if not allow_fetch:
            return hit          # possibly stale, possibly None — never blocks

    info = _fetch(symbol)
    with _lock:
        _mem[symbol] = info
        _save()
    return info


def merged(symbol: str, cls: str = "stock",
           allow_fetch: bool = False) -> dict | None:
    """
    Nearest known report date from either feed.

    Measured on the tracked symbols, Yahoo and Finnhub do not compete — they
    cover different horizons and there was **no overlap at all**: Yahoo held
    25 dates beyond Finnhub's 15-day window, Finnhub held 2 that Yahoo did
    not. Using either alone loses real dates, so the badge takes the earliest
    date on offer and records which feed supplied it.
    """
    if cls not in EARNINGS_CLASSES:
        return None
    sym = symbol.upper()
    found: list[tuple[str, str]] = []

    try:
        import earnings_calendar                      # noqa: PLC0415
        hit = earnings_calendar.calendar(allow_fetch=allow_fetch).get(sym)
        if hit and hit.get("date"):
            found.append((hit["date"], "Finnhub"))
    except Exception:
        pass

    y = for_symbol(sym, cls, allow_fetch=allow_fetch)
    if y and y.get("next"):
        found.append((y["next"], "Yahoo"))

    if not found:
        return None
    found.sort()                                      # earliest first
    day, src = found[0]
    return {"next": day, "prev": (y or {}).get("prev"), "at": time.time(),
            "source": src, "sources": sorted({s for _, s in found})}


def days_until(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        return (date.fromisoformat(iso) - datetime.now().date()).days
    except Exception:
        return None


def badge(info: dict | None) -> dict | None:
    """
    Display form: {days, date, label, near}. None when there is nothing due.

    `near` marks a report inside NEAR_DAYS, which is where a fresh signal is
    most likely to be overtaken by the event.
    """
    if not info:
        return None
    d = days_until(info.get("next"))
    if d is None or d < 0:
        return None
    if d == 0:
        label = "Earnings today"
    elif d == 1:
        label = "Earnings tomorrow"
    else:
        label = f"Earnings in {d}d"
    return {"days": d, "date": info["next"], "label": label,
            "near": d <= NEAR_DAYS,
            "source": info.get("source", "Yahoo"),
            "sources": info.get("sources", ["Yahoo"])}


def warm(pairs: list[tuple[str, str]]) -> int:
    """
    Populate the cache for (symbol, class) pairs in the background.

    Returns the number fetched. Runs one symbol at a time on purpose: this is
    a courtesy prefetch, not a hot path, and hammering Yahoo in parallel for
    calendar data is a good way to get throttled on the bar feed that matters.
    """
    done = 0
    for sym, cls in pairs:
        if cls not in EARNINGS_CLASSES:
            continue
        with _lock:
            _load()
            hit = _mem.get(sym.upper())
            fresh = hit and (time.time() - hit.get("at", 0)) < CACHE_MAX_AGE
        if fresh:
            continue
        for_symbol(sym, cls)
        done += 1
    return done
