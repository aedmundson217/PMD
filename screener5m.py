"""
The 5-minute options screener.

Finds option contracts to trade off a 5-minute chart. It shares nothing with
`screeners.py` — not its filters, not its prepared universe, not its cache —
because it runs on a different timeframe and answers a different question.

**Why the signal is on the underlying, not on the contract.**

Yahoo does not retain intraday history for option contracts. Measured: a
request for 60 days of 5-minute bars on AAPL260918C315 returns the same 42
rows as a request for 5 days — today's session only. A US session holds 78
five-minute bars, so a 200-period SMA needs 2.6 sessions of history that will
never exist, and the WTA engine itself needs ~65 bars to warm up. On a thin
contract it is worse still: 77% of CRK260918C14's bars had high == low, i.e.
no trade in the interval.

The underlying has 374 bars over five days. So the signal and the moving
average are computed there, and the contracts are what the screen *returns*.
This is the same conclusion the daily screens reached: the contract moves
because the underlying does.

That is a real substitution and the screen says so on its face. It is not
"the contract crossed its 200 SMA"; it is "the underlying did, and here are
the contracts on it".

**The delay.** Yahoo is 15 minutes behind, which on a 5-minute chart is three
bars. Every row carries the bar time it was computed from so the staleness is
visible rather than assumed away.
"""
from __future__ import annotations

import threading
import time
import traceback
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

import asset_classes
import earnings_calendar
import greeks as greeks_mod
import market_data
import option_symbol
import universe as universe_mod
from signal_engine import analyze_symbol

# Five days gives ~374 bars — comfortably past the 200 the SMA needs and the
# ~65 the engine needs to warm up. Asking for more costs time and buys nothing.
TIMEFRAME = "5m"
PERIOD = "5d"
SMA_PERIOD = 200

# The signals this screen is looking for. Buy family only: it exists to find
# entries.
WANTED = {"BUY", "STRONG BUY"}

# Contracts returned per qualifying underlying: calls only (the signal is
# bullish), the nearest expiry with real time left, and the strikes closest to
# spot. Three is enough to choose from without turning twenty names into a
# hundred rows.
MIN_DTE = 7
STRIKES_EACH = 3

# Chains are fetched one per qualifying underlying, so a broad-market surge
# could mean hundreds of requests. Capped, strongest first, and the screen
# reports when it has truncated rather than silently returning a subset.
MAX_UNDERLYINGS = 25

# Freshness is judged against the **bar**, not a wall-clock countdown from the
# last build. A plain 5-minute TTL let a build finishing at 15:52 serve the
# 15:50 bar until 15:57 — two minutes after 15:55 existed. Stacked on Yahoo's
# ~15-minute delay that made the screen up to 25 minutes old while the chip
# said 15:55.
MARKET_TZ = ZoneInfo("America/New_York")
BAR_MINUTES = 5
OPEN_T, CLOSE_T = dtime(9, 30), dtime(16, 0)

# A moment's grace after the bar closes: Yahoo does not publish the new bar the
# instant the clock ticks over, and rebuilding into an empty bar just wastes a
# pass over 565 symbols.
BAR_LAG_SECONDS = 45

_lock = threading.Lock()
_cache: dict[tuple, dict] = {}
_state: dict[tuple, dict] = {}


# ------------------------------------------------------------ freshness
def market_now() -> datetime:
    return datetime.now(MARKET_TZ)


def market_open(now: datetime | None = None) -> bool:
    """Regular US session, holidays excluded."""
    now = now or market_now()
    if not earnings_calendar.is_trading_day(now.date()):
        return False
    return OPEN_T <= now.time() < CLOSE_T


def bar_floor(ts: datetime) -> datetime:
    """The 5-minute bucket a moment belongs to."""
    return ts.replace(second=0, microsecond=0,
                      minute=(ts.minute // BAR_MINUTES) * BAR_MINUTES)


def last_close(now: datetime | None = None) -> datetime:
    """The most recent session close, walking back over weekends and holidays."""
    now = now or market_now()
    d = now.date()
    if not (earnings_calendar.is_trading_day(d) and now.time() >= CLOSE_T):
        d -= timedelta(days=1)
        while not earnings_calendar.is_trading_day(d):
            d -= timedelta(days=1)
    return datetime.combine(d, CLOSE_T, tzinfo=MARKET_TZ)


def is_stale(built_at: float, now: datetime | None = None) -> bool:
    """
    True when a newer 5-minute bar should exist.

    While the market is open, a build is good for the bar it was made in and
    goes stale once the next one has had time to publish. While it is shut the
    bars are final, so a build made after the close never goes stale — the
    screen holds its last reading overnight instead of re-downloading 565
    symbols to learn nothing.
    """
    if not built_at:
        return True
    built = datetime.fromtimestamp(built_at, MARKET_TZ)
    now = now or market_now()
    if not market_open(now):
        return built < last_close(now)
    return now >= (bar_floor(built)
                   + timedelta(minutes=BAR_MINUTES, seconds=BAR_LAG_SECONDS))


# ------------------------------------------------------------------ bars
def download_5m(symbols: list[str]) -> dict[str, pd.DataFrame]:
    """
    Batched 5-minute bars. One request for the whole universe.

    Per-symbol requests would be ~500 round trips; batched it is one, and
    measured at about 95 seconds for 500 names.
    """
    if not symbols:
        return {}
    raw = yf.download(symbols, period=PERIOD, interval=TIMEFRAME,
                      group_by="ticker", progress=False, threads=True,
                      auto_adjust=False)
    out: dict[str, pd.DataFrame] = {}
    single = len(symbols) == 1
    for sym in symbols:
        try:
            df = raw if single else raw[sym]
            df = df.dropna(subset=["Close"])
        except Exception:
            continue
        if df is not None and len(df):
            out[sym] = df
    return out


# ------------------------------------------------------------- the tests
def sma_state(df) -> dict | None:
    """
    Where price sits against its own 200-period SMA, and whether it just
    crossed up.

    `crossed` is same-bar, matching how the New Buys screen treats a CCI
    cross: the previous bar at or below the average and the latest above it.
    A window of "crossed some time in the last few bars" inflates the count
    without making anything more recent.
    """
    if df is None or len(df) < SMA_PERIOD + 1:
        return None
    close = df["Close"].dropna()
    if len(close) < SMA_PERIOD + 1:
        return None
    sma = close.rolling(SMA_PERIOD).mean()
    last, prev = close.iloc[-1], close.iloc[-2]
    sma_last, sma_prev = sma.iloc[-1], sma.iloc[-2]
    if pd.isna(sma_last) or pd.isna(sma_prev):
        return None
    return {
        "price": float(last),
        "sma": float(sma_last),
        "above": bool(last >= sma_last),
        "crossed": bool(prev <= sma_prev and last > sma_last),
        "pct": float((last - sma_last) / sma_last * 100.0),
        "bar": df.index[-1],
    }


def signal_start(history, signal: str):
    """
    The timestamp of the first bar in the current signal run.

    `analyze_symbol` reports `signal_since` as a **date**, which is all a daily
    chart needs and useless on a five-minute one — every row would read
    "today". Walking back through the run recovers the actual bar, so a signal
    that started at 14:05 says so.
    """
    if history is None or "signal" not in getattr(history, "columns", []):
        return None
    sig = history["signal"].tolist()
    idx = list(history.index)
    i = len(sig) - 1
    while i > 0 and sig[i - 1] == signal:
        i -= 1
    return idx[i]


def qualifies(signal: str, sma: dict | None) -> bool:
    """Both conditions: a buy-family 5-minute signal, and price at or above
    the 200 SMA (a fresh cross is the stronger case of the same test)."""
    return bool(signal in WANTED and sma and (sma["above"] or sma["crossed"]))


# -------------------------------------------------------------- contracts
def pick_contracts(root: str, spot: float | None) -> list[dict]:
    """
    Near-the-money calls on the nearest expiry with real time left.

    One chain request per underlying, not per contract. Returns [] rather
    than raising: a name with no listed options is not an error, it just has
    nothing to show.
    """
    try:
        tk = yf.Ticker(root)
        expiries = list(tk.options or [])
    except Exception:
        return []
    if not expiries:
        return []

    use = None
    for e in expiries:
        try:
            dte = (datetime.strptime(e, "%Y-%m-%d").date()
                   - datetime.now().date()).days
        except ValueError:
            continue
        if dte >= MIN_DTE:
            use = (e, dte)
            break
    if use is None:
        return []
    expiry, dte = use

    try:
        calls = tk.option_chain(expiry).calls
    except Exception:
        return []
    if calls is None or calls.empty:
        return []

    d = calls.copy()
    if spot:
        d["_dist"] = (d["strike"] - spot).abs()
        d = d.nsmallest(STRIKES_EACH, "_dist")
    else:
        d = d.head(STRIKES_EACH)
    d = d.sort_values("strike")

    def num(row, col):
        try:
            v = float(row.get(col))
        except (TypeError, ValueError):
            return None
        return None if v != v else v

    out = []
    for _, r in d.iterrows():
        sym = option_symbol.to_short(r.get("contractSymbol") or "")
        if not sym:
            continue
        out.append({
            "symbol": sym,
            "root": root,
            "strike": num(r, "strike"),
            "expiry": expiry,
            "dte": dte,
            "bid": num(r, "bid"),
            "ask": num(r, "ask"),
            "last": num(r, "lastPrice"),
            "day_change_pct": num(r, "percentChange"),
            "volume": num(r, "volume"),
            "open_interest": num(r, "openInterest"),
            "iv": (num(r, "impliedVolatility") or 0) * 100 or None,
            "itm": bool(r.get("inTheMoney")),
        })
    return out


# ------------------------------------------------------------------ build
def _universe(uni: str, extra: list[str]) -> list[str]:
    base = universe_mod.base_symbols(uni, asset_classes.SCREENER_STOCKS)
    seen = set(base)
    for s in extra:
        # Contracts are what this screen returns, never what it scans.
        if s in seen or option_symbol.is_option(s):
            continue
        base.append(s)
        seen.add(s)
    return base


def _build(key: tuple, symbols: list[str]) -> None:
    st = _state[key]
    try:
        st["phase"] = "download"
        st["total"] = len(symbols)
        st["universe_size"] = len(symbols)
        frames = download_5m(symbols)

        st["phase"] = "signals"
        hits, skipped, done = [], 0, 0
        for sym in symbols:
            done += 1
            st["done"] = done
            df = frames.get(sym)
            if df is None or len(df) < SMA_PERIOD + 1:
                skipped += 1          # not enough 5-minute history to judge
                continue
            try:
                res = analyze_symbol(sym, df)
            except Exception:
                skipped += 1
                continue
            sma = sma_state(df)
            if not qualifies(res.signal, sma):
                continue
            start = signal_start(res.history, res.signal)
            hits.append({
                "root": sym, "signal": res.signal, "sma": sma,
                # The precise 5-minute bar, not the calendar day.
                "since": (start.strftime("%Y-%m-%d %H:%M")
                          if start is not None and hasattr(start, "strftime")
                          else str(res.signal_since)),
                # The underlying's move since that bar — the contract has no
                # intraday history of its own to measure from.
                "since_pct": res.change_since_signal_pct,
                "price_at_signal": res.price_at_signal,
            })

        # Strongest first, and a fresh cross ahead of merely being above.
        hits.sort(key=lambda h: (h["signal"] != "STRONG BUY",
                                 not h["sma"]["crossed"],
                                 -h["sma"]["pct"]))
        truncated = max(0, len(hits) - MAX_UNDERLYINGS)
        hits = hits[:MAX_UNDERLYINGS]

        st["phase"] = "chains"
        st["done"] = 0
        st["total"] = len(hits)
        rows = []
        for i, h in enumerate(hits, 1):
            st["done"] = i
            for c in pick_contracts(h["root"], h["sma"]["price"]):
                # IV comes back from the chain per contract, and the strike,
                # expiry and underlying price are all in hand — so the greeks
                # are free here, with no second fetch and no stored state.
                g = greeks_mod.compute(
                    h["sma"]["price"], c["strike"],
                    greeks_mod.years_to_expiry(c["dte"]),
                    (c["iv"] or 0) / 100.0, True)
                rows.append({**c, "signal": h["signal"], "since": h["since"],
                             "since_pct": h["since_pct"],
                             "price_at_signal": h["price_at_signal"],
                             "greeks": g, "sma": h["sma"]})

        with _lock:
            st.update(rows=rows, hits=len(hits), truncated=truncated,
                      qualified=len(hits) + truncated,
                      skipped=skipped, at=time.time(), ready=True,
                      building=False)
    except Exception:
        print("[screener5m] build failed:")
        traceback.print_exc()
        with _lock:
            st.update(building=False, ready=False, error="5m build failed")


def prepare(uni: str, extra: list[str], force: bool = False) -> dict:
    """
    Start or reuse a background build. Never blocks.

    Same contract as `screeners.prepare`: a caller arriving mid-build gets
    ready=False and progress counters so the page can show what is happening.
    """
    key = ("5m", uni)
    with _lock:
        st = _state.get(key)
        fresh = st and st.get("ready") and not is_stale(st["at"])
        if fresh and not force:
            return st
        if st and st.get("building"):
            return st
        _state[key] = {"building": True, "ready": False, "phase": "download",
                       "done": 0, "total": 0, "at": 0.0}
    symbols = _universe(uni, extra)
    threading.Thread(target=_build, args=(key, symbols), daemon=True).start()
    return _state[key]


def _sma_text(sma: dict) -> str:
    """A fresh cross said as a cross; anything else as the distance."""
    return "cross UP" if sma["crossed"] else f"above {sma['pct']:+.2f}%"


def run(uni: str = "core", extra_symbols: list[str] | None = None,
        force: bool = False, watchlist: set[str] | None = None) -> dict:
    """
    The screen, in the same JSON shape the Screeners table already renders —
    which is what gives it the Watch toggle, the sorting and the chips for
    free.

    Rows are **contracts**; the signal and the moving average on each row
    belong to the **underlying**, because a contract has no intraday history
    to compute either on. The label says so rather than leaving it implied.
    """
    st = prepare(uni, extra_symbols or [], force=force)
    if not st.get("ready"):
        return {"building": True, "phase": st.get("phase", "download"),
                "done": st.get("done", 0), "total": st.get("total", 0),
                "error": st.get("error")}

    watched = watchlist or set()
    rows = []
    for c in st["rows"]:
        sma = c["sma"]
        bar = sma["bar"]
        rows.append({
            "symbol": c["symbol"],
            "price": c["ask"] if c["ask"] else c["last"],
            "day_change_pct": c["day_change_pct"],
            "signal": c["signal"],
            "signal_since": c["since"],
            "wta_ok": True,
            # Same shape the Portfolio and Watch List rows carry, so the badge
            # cluster under the symbol renders identically.
            "opt": {
                "root": c["root"], "strike": c["strike"],
                "expiry": c["expiry"], "dte": c["dte"], "expired": False,
                "moneyness": ("ITM" if c["itm"] else "OTM"),
                "pct_from_strike": (
                    (sma["price"] - c["strike"]) / c["strike"] * 100.0
                    if c["strike"] else None),
                "underlying_price": sma["price"],
            },
            "greeks": ({"delta": c["greeks"]["delta"],
                        # Per contract, matching the Portfolio.
                        "theta_contract": c["greeks"]["theta"] * 100}
                       if c.get("greeks") else None),
            "passes": True,
            "criteria_ok": True,
            "on_watchlist": c["symbol"] in watched,
            "checks": [
                {"key": "root", "label": "Underlying", "ok": "info",
                 "value": c["root"]},
                {"key": "sig5m", "label": "WTA 5m", "ok": True,
                 "value": c["signal"]},
                {"key": "sma200", "label": "vs 200 SMA", "ok": True,
                 "value": _sma_text(sma)},
                # `signed` asks the renderer to colour this the way a
                # percentage should be read, instead of the muted grey an
                # informational value normally gets.
                {"key": "since_pct", "label": "% since signal", "ok": "info",
                 "signed": c.get("since_pct"),
                 "value": (f"{c['since_pct']:+.2f}%"
                           if c.get("since_pct") is not None else "—")},
                {"key": "spot", "label": "Underlying last", "ok": "info",
                 "value": f"{sma['price']:,.2f}"},
                {"key": "strike", "label": "Strike", "ok": "info",
                 "value": f"{c['strike']:g}" + (" ITM" if c["itm"] else "")},
                {"key": "dte", "label": "DTE", "ok": "info",
                 "value": f"{c['dte']}d"},
                {"key": "bidask", "label": "Bid / Ask", "ok": "info",
                 "value": (f"{c['bid']:.2f} / {c['ask']:.2f}"
                           if c["bid"] is not None and c["ask"] is not None
                           else "—")},
                {"key": "iv", "label": "IV", "ok": "info",
                 "value": f"{c['iv']:.0f}%" if c["iv"] else "—"},

            ],
        })

    bars = [c["sma"]["bar"] for c in st["rows"]]
    as_of = max(bars).strftime("%Y-%m-%d %H:%M") if bars else "—"
    return {
        "screen": "opt5m",
        "label": "Options 5m",
        "class_label": "contracts",
        "mode": "5m",
        "mode_label": "Options 5m",
        "chart_tf": TIMEFRAME,
        "wta_applied": True,
        "rows": rows,
        "passed": len(rows),
        # There is no near miss here: a row either met both conditions or was
        # never fetched. Explicitly false so the shared renderer hides the
        # panel rather than inferring one.
        "near_misses": False,
        "signal_is_filter": True,
        "wta_label": "Buy or Strong Buy on the underlying's 5-minute chart",
        "criteria": [{"key": k, "label": l} for k, l in (
            ("root", "Underlying"), ("sig5m", "WTA 5m"),
            ("sma200", "vs 200 SMA"), ("since_pct", "% since signal"),
            ("spot", "Underlying last"), ("strike", "Strike"),
            ("dte", "DTE"), ("bidask", "Bid / Ask"), ("iv", "IV"))],
        "universe": st.get("universe_size", 0),
        "matches": len(rows),
        "underlyings": st.get("hits", 0),
        "qualified": st.get("qualified", 0),
        "truncated": st.get("truncated", 0),
        "skipped": st.get("skipped", 0),
        "bar_time": as_of,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "Yahoo delayed (~15 min = 3 five-minute bars)",
        "blurb": (
            "Contracts on underlyings that carry a Buy or Strong Buy on the "
            "5-minute chart and sit at or above their 200-period 5-minute "
            "SMA. The signal and the average are the UNDERLYING's — an "
            "option contract has no intraday history to compute either on."),
        "note": (
            f"{st.get('qualified', 0)} of {st.get('universe_size', 0)} "
            f"underlyings met both conditions"
            + (f"; the strongest {MAX_UNDERLYINGS} are shown."
               if st.get("truncated") else ".")
            + " Being at or above the average is a far weaker test than "
              "crossing it — in a rising market most of the universe clears "
              "it — so a row reading 'cross UP' is the fresh event and one "
              "reading 'above' has been there a while. Sorted with crosses "
              "first."),
    }
