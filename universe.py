"""
Screener universes.

The screener can run over one of two symbol sets:

  core   — the 60-name mega-cap list in asset_classes.SCREENER_STOCKS
  sp500  — the S&P 500 constituents

Both are always unioned with whatever the user tracks, so a held or watched
symbol is never invisible to a screen.

The constituent list is fetched from a free source and cached to disk. It
changes a handful of times a year, so a week-old copy is fine and the app
never blocks on the network at import time.
"""
from __future__ import annotations

import io
import json
import os
import time

import apppaths

CACHE_FILE = str(apppaths.data("sp500_cache.json"))
CACHE_MAX_AGE = 7 * 24 * 3600

# Plain CSV first — no HTML parsing, no lxml dependency. Wikipedia is the
# fallback and needs a browser User-Agent or it answers 403.
SOURCES = [
    ("github",
     "https://raw.githubusercontent.com/datasets/s-and-p-500-companies"
     "/main/data/constituents.csv"),
    ("wikipedia",
     "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"),
]
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

UNIVERSES = [
    {"key": "core", "label": "Core 60",
     "blurb": "60 large-cap US names plus everything you track. "
              "Screens refresh in a few seconds."},
    {"key": "sp500", "label": "S&P 500",
     "blurb": "S&P 500 constituents plus everything you track. Far more "
              "matches and real breadth. The first build takes about "
              "90 seconds; every screen after that is instant."},
]
UNIVERSE_KEYS = [u["key"] for u in UNIVERSES]
DEFAULT_UNIVERSE = "core"


def _fetch() -> list[str]:
    """S&P 500 tickers in Yahoo's dotted-to-dashed form (BRK.B -> BRK-B)."""
    import pandas as pd
    import requests

    last = None
    for name, url in SOURCES:
        try:
            r = requests.get(url, headers=_UA, timeout=30)
            r.raise_for_status()
            if url.endswith(".csv"):
                col = pd.read_csv(io.StringIO(r.text))["Symbol"]
            else:
                col = pd.read_html(io.StringIO(r.text))[0]["Symbol"]
            syms = [str(s).strip().upper().replace(".", "-")
                    for s in col.tolist()]
            syms = [s for s in syms if s and s != "NAN"]
            if len(syms) > 400:          # sanity: a real constituent list
                return sorted(set(syms))
            last = f"{name} returned only {len(syms)} symbols"
        except Exception as exc:
            last = f"{name}: {type(exc).__name__}: {exc}"
    raise RuntimeError(f"no S&P 500 source available ({last})")


def sp500(force: bool = False) -> list[str]:
    """Cached constituent list. Falls back to a stale cache if the fetch fails."""
    cached = None
    try:
        with open(CACHE_FILE, encoding="utf-8") as fh:
            cached = json.load(fh)
        fresh = (time.time() - cached.get("at", 0)) < CACHE_MAX_AGE
        if cached.get("symbols") and fresh and not force:
            return cached["symbols"]
    except Exception:
        pass

    try:
        syms = _fetch()
    except Exception:
        # A stale list beats no list — constituents barely move week to week.
        if cached and cached.get("symbols"):
            return cached["symbols"]
        raise

    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as fh:
            json.dump({"at": time.time(), "symbols": syms}, fh)
    except Exception:
        pass
    return syms


def base_symbols(key: str, core: list[str]) -> list[str]:
    """The fixed part of a universe, before tracked symbols are unioned in."""
    if key == "sp500":
        try:
            return sp500()
        except Exception:
            return list(core)       # degrade to core rather than fail the page
    return list(core)
