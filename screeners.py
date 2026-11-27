"""
Fixed screeners for the Premium Market Dashboard — the six MTS-style
watchlist filters, driven by the WTA signal plus locally computed indicators.

    Power Stocks      base + WTA Strong Uptrend (Strong Buys only)
    New Buys          base + WTA Buy signal (Strong Uptrend or Uptrend)
    Williams %R Buys  base + WTA Strong Uptrend (Strong Buys only)
    Buys              base + WTA Buy signal or Uptrend
    Holds             base + WTA Neutral only
    Sells             base + WTA Sell signal (Downtrend or Strong Downtrend)

The WTA trend and signal map 1:1 (Strong Up Trend → Strong Buy, … , Strong
Down Trend → Strong Sell), so every WTA condition collapses to a set of
signal families.

Base-filter thresholds live in CONFIG and were transcribed from the user's
TradingView watchlist filters (MuscleStocks / NewBuys / Williams %R Buys /
Buy / Hold / Sell). Where a screenshot value was ambiguous the interpretation
is noted inline — tweak CONFIG, not the criteria code.

Two modes. **WTA** applies the signal condition listed above on top of the
base filters. **Classic** runs the identical base filters with the signal
condition removed entirely — the same screen, judged on price, volume and
momentum alone. Every row still reports its signal, but in Classic mode it is
information rather than a filter.

Matching is STRICT: a row passes only when every criterion is verified true.
A criterion that cannot be evaluated for an instrument (no exchange volume,
close-only pricing, no meaningful $ floor) shows as "–" and disqualifies the
row — an unverifiable filter is not a passed filter. Instruments without
volume therefore never match the volume screens; the near-misses table shows
exactly which check stopped each candidate.
"""

from __future__ import annotations

import threading
import time
import traceback

import asset_classes
import earnings_calendar
import market_data
import universe as universe_mod
from indicators import cci, snapshot, williams_r
from signal_engine import analyze_symbol

CACHE_SECONDS = market_data.CACHE_SECONDS

# Thresholds, as read off the TradingView filter chips.
CONFIG = {
    "price_min": 3.0,          # Price > 3 USD          (stocks & funds only)
    "avg_vol_min": 100_000,    # Avg vol, 30D > 100K
    "perf_3m_min": 25.0,       # Perf, 3M > 25%         (Power Stocks)
    "perf_3m_newbuys": 15.0,   # Perf, 3M > 15%         (New Buys)
    "cci_hot": 45.0,           # CCI, 20 > 45
    "cci_band": 45.0,          # Holds: -45 <= CCI <= 45
    "rel_vol_newbuys": 1.2,    # Rel vol > 1.2          (New Buys)
    "rel_vol_williams": 5.0,   # Rel vol > 5            (Williams — as shown)
    "chg_williams": 10.0,      # Chg > 10%              (Williams — as shown)
    "wr_level": -80.0,         # Williams %R crossing up through -80
}

# Comparison operators, transcribed chip by chip from the TradingView filters:
# price, performance, CCI and the SMA cross are inclusive (⩾ / ⩽); average
# volume and relative volume are strict (>). The distinction is preserved
# rather than normalised, so a value sitting exactly on a threshold behaves
# the same here as it does there.

BUY_FAMILY = {"BUY", "STRONG BUY"}
SELL_FAMILY = {"SELL", "STRONG SELL"}

# Classes where a USD price floor means something.
PRICE_FLOOR_CLASSES = {"stock", "fund"}

# Classes with no share or contract volume to speak of. FX has no consolidated
# tape, and an index or a yield is a computed level, not something that trades.
NO_VOLUME_CLASSES = {"forex", "index", "bond", "economy"}

# A criterion has three honest outcomes, not two:
#
#   True   verified pass
#   False  verified fail
#   None   SHOULD apply here but could not be evaluated — treated as a fail,
#          because an unverifiable filter is not a passed filter
#   NA     does not apply to this instrument class at all
#
# Conflating the last two is what emptied every non-equity screen: a $3 penny
# stock floor is meaningless for EURUSD at 1.16 or for the S&P index level, so
# returning "unverifiable" for those made every forex, futures, index, bond and
# crypto row fail before any real filter ran. NA passes; None still fails.
NA = "na"

# Some columns exist to show you something, not to judge it — an earnings date
# is not a test a row can pass or fail. INFO renders the value with no tick,
# cross or marker at all. NA still shows "n/a", because there the point IS
# that a real filter did not apply to this asset class.
INFO = "info"


# ---------------------------------------------------------------- criteria
def _has_volume(ind: dict) -> bool:
    return bool(ind.get("volume_avg30"))


def _has_range(df) -> bool:
    """Close-only series (mutual funds) have High == Low on nearly every bar."""
    tail = df.tail(30)
    return bool((tail["High"] > tail["Low"]).sum() > 15)


def _same_side(raw, shown, edge) -> bool:
    return (raw > edge) == (shown > edge) and (raw < edge) == (shown < edge)


def _num(v, d=1, edges=()):
    """
    Format a number for the criterion table.

    `edges` are the thresholds this value is tested against. Rounding a value
    that sits just inside a threshold can print it *as* the threshold: CVX at
    CCI 44.9530 rendered as "45" beside a "≤ 45 and ≥ -45" header, which reads
    like a boundary case when it is not one. Precision is raised until the
    printed number lands on the same side of every edge as the raw value, so a
    ✓ or ✗ is never contradicted by the figure next to it.
    """
    if v is None:
        return "—"
    for dec in range(d, 5):
        shown = f"{v:,.{dec}f}"
        if all(_same_side(v, float(shown.replace(",", "")), e) for e in edges):
            return shown
    return f"{v:,.4f}"


# Each criterion returns (ok, display_value); ok is None when not applicable.
def _c_price(ind, df, cls):
    p = ind.get("close")
    if cls not in PRICE_FLOOR_CLASSES:
        # The floor is a penny-stock liquidity proxy for equities and funds.
        # It says nothing about an FX pair, a futures contract or an index.
        return NA, _num(p, 2)
    if p is None:
        return None, "—"
    return p >= CONFIG["price_min"], _num(p, 2, (CONFIG["price_min"],))


def _c_avg_vol(ind, df, cls):
    """Average daily volume over 30 sessions — the window every screen uses."""
    if cls in NO_VOLUME_CLASSES:
        return NA, "n/a"
    v = ind.get("volume_avg30")
    if not v:
        return None, "—"
    return (v > CONFIG["avg_vol_min"],
            _num(v / 1000, 0, (CONFIG["avg_vol_min"] / 1000,)) + "K")


def _c_perf(field, threshold_key):
    """Trailing return over `field` measured against a CONFIG threshold."""
    def check(ind, df, cls):
        v = ind.get(field)
        if v is None:
            return None, "—"
        edge = CONFIG[threshold_key]
        return v >= edge, ("+" if v >= 0 else "") + _num(v, 1, (edge,)) + "%"
    return check


def _c_cci_hot(ind, df, cls):
    v = ind.get("cci")
    if v is None or not _has_range(df):
        return None, "—"
    return v >= CONFIG["cci_hot"], _num(v, 0, (CONFIG["cci_hot"],))


def _c_cci_gt(ind, df, cls):
    """Strict form — Power Stocks and New Buys read "> 45", not "⩾ 45"."""
    v = ind.get("cci")
    if v is None or not _has_range(df):
        return None, "—"
    return v > CONFIG["cci_hot"], _num(v, 0, (CONFIG["cci_hot"],))


def _c_cci_band(ind, df, cls):
    v = ind.get("cci")
    if v is None or not _has_range(df):
        return None, "—"
    band = CONFIG["cci_band"]
    return -band <= v <= band, _num(v, 0, (-band, band))


def _c_cci_cold(ind, df, cls):
    v = ind.get("cci")
    if v is None or not _has_range(df):
        return None, "—"
    return v <= -CONFIG["cci_band"], _num(v, 0, (-CONFIG["cci_band"],))


def _c_sma_cross(ind, df, cls):
    s20, s200 = ind.get("sma20"), ind.get("sma200")
    if s20 is None or s200 is None:
        return None, "—"
    # Show the two averages rather than a restatement of the comparison —
    # the header already says which way round they need to be.
    return s20 >= s200, f"{s20:,.2f} / {s200:,.2f}"


def _c_rel_vol(threshold_key):
    def check(ind, df, cls):
        if cls in NO_VOLUME_CLASSES:
            return NA, "n/a"
        v = ind.get("volume_ratio")
        if v is None:
            return None, "—"
        edge = CONFIG[threshold_key]
        return v > edge, _num(v, 2, (edge,)) + "x"
    return check


def _crossed_up(series, level: float) -> bool | None:
    """
    True when `series` crosses up through `level` on the most recent bar —
    previous value at or below it, latest value above.

    Same-bar, matching TradingView's ↗ operator. A "cross" is a transition,
    not a state: a value that has sat above the level for weeks is not
    crossing it. Widening this to a multi-session window inflates the hit
    rate badly — at 5 sessions New Buys matched 2.5% of the universe against
    TradingView's 0.20% on identical filters. None when there is too little
    history to judge, which the strict matcher treats as a fail.
    """
    s = series.dropna()
    if len(s) < 2:
        return None
    return bool(s.iloc[-2] <= level < s.iloc[-1])


def _c_cci_cross_up(ind, df, cls):
    """CCI(20) crossing up through 45 — the ↗ form, not a level test."""
    if not _has_range(df):
        return None, "—"
    s = cci(df)
    crossed = _crossed_up(s, CONFIG["cci_hot"])
    if crossed is None:
        return None, "—"
    return crossed, _num(s.dropna().iloc[-1], 0, (CONFIG["cci_hot"],))


def _c_wr_cross(ind, df, cls):
    if not _has_range(df):
        return None, "—"
    wr = williams_r(df)
    crossed = _crossed_up(wr, CONFIG["wr_level"])
    if crossed is None:
        return None, "—"
    return crossed, _num(wr.dropna().iloc[-1], 0, (CONFIG["wr_level"],))


def _c_earnings_soon(ind, df, cls):
    """
    Reports inside the calendar window.

    The symbol's entry is injected onto `ind` as `_earnings` just before the
    criteria run — see the loop in run(). Criteria take (ind, df, cls) and
    never see the symbol, and threading a fourth argument through all sixteen
    of them to serve two would be a poor trade.
    """
    e = ind.get("_earnings")
    if not e:
        # No entry means not reporting in the window. A real answer, not a
        # missing one, so it fails rather than showing as unevaluable.
        return False, "—"
    t = e["tminus"]
    if t < 0:
        return False, f"{-t} trading days ago"
    if t == 0:
        return True, "today"
    if t == 1:
        return True, "in 1 trading day"
    return True, f"in {t} trading days"


def _c_earnings_date(ind, df, cls):
    """The report date. Informational — the window test is `ernsoon`."""
    e = ind.get("_earnings")
    if not e:
        return INFO, "—"
    return INFO, e["date"]


def _c_earnings_when(ind, df, cls):
    """
    Before or after the bell. Informational only — never excludes a row.

    Finnhub leaves this blank for roughly three quarters of entries, so
    filtering on it would throw away most of the calendar.
    """
    e = ind.get("_earnings")
    if not e:
        return INFO, "—"
    return INFO, earnings_calendar.WHEN_TEXT.get(e["when"], e["when"].upper())


def _c_day_chg(ind, df, cls):
    v = ind.get("day_change_pct")
    if v is None:
        return None, "—"
    edge = CONFIG["chg_williams"]
    return v > edge, ("+" if v >= 0 else "") + _num(v, 1, (edge,)) + "%"


CRITERIA = {
    "price":    ("Price ≥ $3",            _c_price),
    "avgvol":   ("Avg vol 30D > 100K",    _c_avg_vol),
    "perf3m":   ("Perf 3M ≥ 25%",         _c_perf("change_3m", "perf_3m_min")),
    "perf3m15": ("Perf 3M ≥ 15%",         _c_perf("change_3m", "perf_3m_newbuys")),
    "ccihot":   ("CCI 20 ≥ 45",           _c_cci_hot),
    "ccigt":    ("CCI 20 > 45",           _c_cci_gt),
    "cciband":  ("CCI 20 ≤ 45 and ≥ -45", _c_cci_band),
    "ccicold":  ("CCI 20 ≤ -45",          _c_cci_cold),
    "smacross": ("SMA 20 ≥ SMA 200",      _c_sma_cross),
    "relvol12": ("Rel vol > 1.2",         _c_rel_vol("rel_vol_newbuys")),
    "relvol5":  ("Rel vol > 5",           _c_rel_vol("rel_vol_williams")),
    "ccicross": ("CCI 20 crossed ↑ 45",   _c_cci_cross_up),
    "wrcross":  ("W%R 14 crossed ↑ -80",  _c_wr_cross),
    "chg10":    ("Day change > 10%",      _c_day_chg),
    "ernsoon":  ("Reports",               _c_earnings_soon),
    "erndate":  ("Earnings date",          _c_earnings_date),
    "ernwhen":  ("Timing",                 _c_earnings_when),
}

SCREENS = [
    {"key": "power", "label": "Power Stocks",
     "wta": {"STRONG BUY"}, "wta_label": "WTA Strong Uptrend (Strong Buy only)",
     "criteria": ["price", "perf3m", "avgvol", "ccigt", "smacross"],
     "blurb": "Established leaders: 3-month momentum with a hot CCI, the "
              "20-day above the 200-day, and a Strong Buy signal."},
    {"key": "newbuys", "label": "New Buys",
     "wta": BUY_FAMILY, "wta_label": "WTA Buy signal (Strong Uptrend or Uptrend)",
     # One CCI test, the crossing — matching the source filter's single
     # "CCI, 20 ↗ 45" chip. A separate "> 45" level test is NOT applied: the
     # crossing already implies the latest bar is above 45, so adding it only
     # duplicates half the condition.
     "criteria": ["price", "perf3m15", "avgvol", "ccicross",
                  "smacross", "relvol12"],
     "blurb": "Fresh strength: 3-month movers on above-average volume whose "
              "CCI has just crossed up through 45."},
    {"key": "williams", "label": "Williams %R Buys",
     "wta": {"STRONG BUY"}, "wta_label": "WTA Strong Uptrend (Strong Buy only)",
     "criteria": ["price", "avgvol", "relvol5", "wrcross", "chg10"],
     "blurb": "Momentum bursts: Williams %R snapping up through -80 on a big "
              "day with heavy relative volume, in a Strong Uptrend. "
              "Deliberately strict — most days it is empty."},
    {"key": "buys", "label": "Buys",
     "wta": BUY_FAMILY, "wta_label": "WTA Buy signal or Uptrend",
     "criteria": ["price", "avgvol", "ccihot"],
     "blurb": "Everything liquid with a hot CCI and a Buy-family signal."},
    {"key": "holds", "label": "Holds",
     "wta": {"HOLD"}, "wta_label": "WTA Neutral only",
     "criteria": ["price", "avgvol", "cciband"],
     "blurb": "Consolidating names: CCI inside ±45 while the signal sits at "
              "Neutral."},
    {"key": "sells", "label": "Sells",
     "wta": SELL_FAMILY, "wta_label": "WTA Sell signal (Downtrend or Strong Downtrend)",
     "criteria": ["price", "avgvol", "ccicold"],
     "blurb": "Confirmed weakness: cold CCI with a Sell-family signal."},
    {"key": "earnings", "label": "Earnings",
     # The signal is not a filter here. Both modes behave the same, which is
     # the honest answer for a calendar screen — you want everything that
     # reports, whatever its trend is doing.
     "wta": {"STRONG BUY", "BUY", "HOLD", "SELL", "STRONG SELL"},
     "wta_label": "any signal — a calendar screen does not filter on it",
     # A near miss here would just be "does not report in the window" — 524
     # rows of it. And the signal is not a filter, so its chip and footnote
     # have nothing to report either.
     "near_misses": False,
     "signal_is_filter": False,
     "criteria": ["ernsoon", "erndate", "ernwhen"],
     "blurb": "Everything in this universe reporting in the next 15 trading "
              "days, soonest first, with the signal it carries going in."},
]
SCREEN_KEYS = {s["key"]: s for s in SCREENS}

_lock = threading.Lock()
_cache: dict[tuple, dict] = {}

# Bars, indicators and the WTA signal for one universe. This is ~99% of a
# screen's cost and is identical for all six screens in both modes, so it is
# computed once per (class, universe) and every screen reads from it. Without
# it, clicking through 6 screens x 2 modes at S&P 500 size would repeat a
# 70-second pass twelve times.
_prep_lock = threading.Lock()
_prep: dict[tuple, dict] = {}


# ---------------------------------------------------------------- universe
def _universe(cls: str, extra: list[str], uni: str = "core") -> list[str]:
    if cls == "stock":
        base = universe_mod.base_symbols(uni, asset_classes.SCREENER_STOCKS)
    else:
        # Only equities have an alternate universe; the other classes use
        # their basket whatever the setting says.
        base = [s for s, _ in market_data.basket_for(cls)]
    seen = set(base)
    for s in extra:
        if s not in seen:
            base.append(s)
            seen.add(s)
    return base


def _build(key: tuple, symbols: list[str]) -> None:
    """Download bars and compute indicators + signal for a whole universe."""
    state = _prep[key]
    try:
        state["phase"] = "download"
        try:
            frames = market_data._download(symbols)
        except Exception:
            print("[screener] download failed:")
            traceback.print_exc()
            frames = {}

        state["phase"] = "compute"
        prepared, skipped, done = {}, 0, 0
        for sym in symbols:
            done += 1
            state["done"] = done
            df = frames.get(sym)
            if df is None:
                skipped += 1
                continue
            try:
                ind = snapshot(df)
                res = analyze_symbol(sym, df)
            except Exception:
                skipped += 1          # too little history to screen on
                continue
            prepared[sym] = {"df": df, "ind": ind, "signal": res.signal,
                             "trend": res.trend, "since": str(res.signal_since)}

        with _prep_lock:
            state.update(prepared=prepared, skipped=skipped, at=time.time(),
                         ready=True, building=False)
    except Exception:
        print("[screener] build failed:")
        traceback.print_exc()
        with _prep_lock:
            state.update(building=False, ready=False,
                         error="universe build failed")


def prepare(cls: str, extra: list[str], uni: str, force: bool = False) -> dict:
    """
    Shared per-symbol state for a universe, starting a background build if it
    is missing or stale.

    Never blocks. A caller arriving mid-build gets ready=False plus progress
    counters, so the page can show what is happening rather than hanging on a
    request for a minute or more.
    """
    key = (cls, uni)
    with _prep_lock:
        state = _prep.get(key)
        fresh = (state and state.get("ready")
                 and (time.time() - state["at"]) < CACHE_SECONDS)
        if fresh and not force:
            return state
        if state and state.get("building"):
            return state            # a build is already running; let it finish
        symbols = _universe(cls, extra, uni)
        state = {"ready": False, "building": True, "done": 0,
                 "total": len(symbols), "prepared": {}, "skipped": 0,
                 "symbols": symbols, "at": 0.0, "error": None,
                 "phase": "download"}
        _prep[key] = state

    threading.Thread(target=_build, args=(key, symbols), daemon=True,
                     name="screener-build-" + cls + "-" + uni).start()
    return state


# ---------------------------------------------------------------- run
MODES = [
    {"key": "wta", "label": "WTA Screeners",
     "blurb": "Base filters plus the screen's WTA signal condition."},
    {"key": "classic", "label": "Classic Screeners",
     "blurb": "The identical base filters, with the WTA condition removed."},
]
MODE_KEYS = [m["key"] for m in MODES]


def _uni_label(key: str) -> str:
    return next((u["label"] for u in universe_mod.UNIVERSES
                 if u["key"] == key), key)


def run(screen_key: str, cls: str, extra_symbols: list[str] | None = None,
        force: bool = False, mode: str = "wta", uni: str = "core",
        watchlist: set[str] | None = None) -> dict:
    """
    Evaluate one screen over one asset class. Cached like the market panels.

    `mode` decides whether the WTA signal condition participates. In "classic"
    it is dropped and a row passes on its base filters alone; the signal is
    still computed and reported so you can see what it happens to be.
    """
    screen = SCREEN_KEYS.get(screen_key)
    if screen is None or cls not in asset_classes.SCREENER_CLASSES:
        return {"error": f"unknown screen '{screen_key}' or class '{cls}'"}
    if mode not in MODE_KEYS:
        mode = "wta"

    if uni not in universe_mod.UNIVERSE_KEYS:
        uni = universe_mod.DEFAULT_UNIVERSE

    cache_key = (screen_key, cls, mode, uni)
    with _lock:
        hit = _cache.get(cache_key)
        if hit and not force and (time.time() - hit["at"]) < CACHE_SECONDS:
            return hit["data"]

    # The expensive stage, shared by every screen over this universe.
    state = prepare(cls, extra_symbols or [], uni, force=force)
    if not state.get("ready"):
        return {"building": True,
                "phase": state.get("phase", "download"),
                "done": state.get("done", 0),
                "total": state.get("total", 0),
                "universe_label": _uni_label(uni),
                "error": state.get("error")}

    symbols = state["symbols"]
    prepared = state["prepared"]
    skipped = state["skipped"]
    # Which of these are already on the watch list, so each row can show a
    # toggle. Passed in by the caller — screeners.py owns no database.
    watched = set(watchlist or ())

    crit_defs = [(k, CRITERIA[k][0], CRITERIA[k][1]) for k in screen["criteria"]]
    # One bulk call, cached, and only when a screen actually asks for it.
    cal = (earnings_calendar.calendar()
           if any(k.startswith("ern") for k in screen["criteria"]) else {})
    rows = []
    for sym in symbols:
        item = prepared.get(sym)
        if item is None:
            continue                  # already counted in `skipped`
        df, ind = item["df"], item["ind"]
        signal, trend, since = item["signal"], item["trend"], item["since"]
        if cal:
            ind["_earnings"] = cal.get(sym)

        checks = []
        for key, label, fn in crit_defs:
            try:
                ok, value = fn(ind, df, cls)
            except Exception:
                ok, value = None, "—"
            checks.append({"key": key, "label": label, "ok": ok, "value": value})

        # STRICT: every criterion must verify true. "Can't be evaluated"
        # (ok is None) is not a pass — an instrument with no volume data
        # cannot match a volume screen.
        # NA counts as satisfied: the criterion does not apply here, so it
        # cannot be a reason to exclude the row. None still counts as a fail.
        criteria_ok = all(c["ok"] is True or c["ok"] in (NA, INFO)
                          for c in checks)
        wta_ok = signal in screen["wta"]
        # Classic ignores the signal entirely — the base filters decide.
        passes = criteria_ok if mode == "classic" else (wta_ok and criteria_ok)

        rows.append({
            "symbol": sym,
            "on_watchlist": sym in watched,
            "price": ind.get("close"),
            "day_change_pct": ind.get("day_change_pct"),
            "signal": signal, "trend": trend, "signal_since": since,
            "wta_ok": wta_ok,
            "criteria_ok": criteria_ok,
            "checks": checks,
            "passes": passes,
        })

    # Newest signal first: on every screen the freshly-turned names are the
    # ones worth looking at. signal_since is an ISO date, so it sorts
    # lexicographically; rows without one fall to the bottom. Day change breaks
    # ties. The page splits these rows into its three tables in this order, so
    # one sort covers all of them.
    if screen_key == "earnings":
        # Soonest report first; everything without one sorts to the bottom.
        def _when(r):
            # Sort on the date, not the rendered wording — the text is for
            # reading, and parsing it back would break the moment it changed.
            e = next((c for c in r["checks"] if c["key"] == "erndate"), None)
            return (e or {}).get("value") or "9999-99-99"
        rows.sort(key=lambda r: (_when(r), r["symbol"]))
    else:
        rows.sort(key=lambda r: (r["signal_since"] or "0000-00-00",
                                 r["day_change_pct"] or 0), reverse=True)
    data = {
        "screen": screen_key,
        "label": screen["label"],
        "blurb": screen["blurb"],
        "mode": mode,
        "mode_label": next(m["label"] for m in MODES if m["key"] == mode),
        "wta_applied": mode != "classic",
        "near_misses": screen.get("near_misses", True),
        "signal_is_filter": screen.get("signal_is_filter", True),
        "wta_label": (screen["wta_label"] if mode != "classic"
                      else "not applied — base filters only"),
        "cls": cls,
        "class_label": asset_classes.CLASS_LABELS.get(cls, cls),
        "criteria": [{"key": k, "label": lbl} for k, lbl, _ in crit_defs],
        "rows": rows,
        "universe": len(symbols),
        "universe_key": uni,
        "universe_label": _uni_label(uni),
        "skipped": skipped,
        "passed": sum(1 for r in rows if r["passes"]),
        # Meets every numeric filter but the signal rule — the toggle's set.
        "except_wta": sum(1 for r in rows
                          if r["criteria_ok"] and not r["wta_ok"]),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": ("Yahoo Finance daily bars · WTA engine + CCI/W%R/SMA "
                   "computed locally · free"),
    }
    with _lock:
        _cache[cache_key] = {"at": time.time(), "data": data}
    return data
