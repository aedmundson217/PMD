"""
Market-wide data for the Premium Market Dashboard.

Everything here is free: daily bars come from Yahoo Finance in one batched
`yf.download` call, and every derived number is computed locally by the WTA
engine (signal_engine.py) and the free indicator library (indicators.py).

Two panels are served from here:
  * Market overview — the four major index ETFs plus VIX, each with its WTA
    signal, day change, and indicator confirmation.
  * Sector strength — the eleven SPDR sector ETFs ranked by 1-month return,
    each with its own WTA signal.

Results are cached for CACHE_SECONDS so opening the dashboard repeatedly does
not re-hit Yahoo. `warm_cache()` is called on a background thread at startup so
the first page load is already populated.
"""

from __future__ import annotations

import os
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import option_symbol
import pandas as pd
import requests
import yfinance as yf

import asset_classes
from indicators import confidence, confirmations, snapshot
from signal_engine import analyze_symbol

# (symbol, display name) — index proxies are ETFs so they carry real volume.
INDICES = [
    ("SPY", "S&P 500"),
    ("QQQ", "Nasdaq 100"),
    ("DIA", "Dow 30"),
    ("IWM", "Russell 2000"),
]

SECTORS = [
    ("XLK", "Technology"),
    ("XLF", "Financials"),
    ("XLV", "Health Care"),
    ("XLY", "Cons. Discretionary"),
    ("XLP", "Cons. Staples"),
    ("XLE", "Energy"),
    ("XLI", "Industrials"),
    ("XLB", "Materials"),
    ("XLU", "Utilities"),
    ("XLRE", "Real Estate"),
    ("XLC", "Communication Svcs"),
]

VIX = "^VIX"
BENCHMARK = "SPY"  # drives the big Market Trend Signal

# Forex — Yahoo's `<PAIR>=X` tickers give real daily OHLC (no volume, so the
# volume confirmation is simply skipped for these rows). DX-Y.NYB is the ICE
# dollar index, the risk-on/risk-off read for the whole FX block.
FOREX = [
    ("EURUSD=X", "Euro / US Dollar"),
    ("GBPUSD=X", "British Pound / US Dollar"),
    ("USDJPY=X", "US Dollar / Japanese Yen"),
    ("USDCHF=X", "US Dollar / Swiss Franc"),
    ("AUDUSD=X", "Australian Dollar / US Dollar"),
    ("USDCAD=X", "US Dollar / Canadian Dollar"),
    ("NZDUSD=X", "NZ Dollar / US Dollar"),
    ("DX-Y.NYB", "US Dollar Index"),
]

# Crypto — Yahoo's `<COIN>-USD` tickers are also Coinbase product ids, so the
# same string fetches daily history from Yahoo and a live spot from Coinbase.
CRYPTO = [
    ("BTC-USD", "Bitcoin"),
    ("ETH-USD", "Ethereum"),
    ("SOL-USD", "Solana"),
    ("XRP-USD", "XRP"),
    ("ADA-USD", "Cardano"),
    ("DOGE-USD", "Dogecoin"),
    ("LINK-USD", "Chainlink"),
    ("LTC-USD", "Litecoin"),
]

# Source labels shown on the dashboard. Nothing is ever labelled live unless a
# live quote actually came back for that row.
SRC_YAHOO = "Yahoo Finance · delayed"
SRC_COINBASE = "Coinbase · live"

CACHE_SECONDS = int(os.getenv("MARKET_CACHE_MINUTES", "15")) * 60

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None}


# ---------------------------------------------------------------- fetching
def _extract(raw: pd.DataFrame, symbol: str, single: bool) -> pd.DataFrame | None:
    """Pull one symbol's OHLCV frame out of a yf.download result."""
    try:
        df = raw if single else raw[symbol]
    except (KeyError, TypeError):
        return None
    if df is None or df.empty:
        return None
    cols = [c for c in ("Open", "High", "Low", "Close", "Volume") if c in df.columns]
    df = df[cols].dropna(subset=["Close"])
    return df if len(df) >= 60 else None


def _download(symbols: list[str]) -> dict[str, pd.DataFrame]:
    """
    One batched Yahoo request for every symbol the dashboard needs.

    Option contracts go out in their padded OCC form, which is the only form
    Yahoo answers to, and come back keyed by the short form the rest of the
    app uses. Every other symbol passes through untouched.
    """
    wire = {}
    for s in symbols:
        wire.setdefault(option_symbol.to_occ(s), s)

    raw = yf.download(list(wire), period="2y", interval="1d", auto_adjust=False,
                      group_by="ticker", progress=False, threads=True)
    if raw is None or raw.empty:
        return {}
    single = len(wire) == 1
    frames = {}
    for sent, sym in wire.items():
        df = _extract(raw, sent, single)
        if df is not None:
            frames[sym] = df
    return frames


def by_day(rows: list[dict]) -> list[dict]:
    """
    Order rows by today's move, biggest gain first — the default for every
    table on the Dashboard and Markets pages, so the panels read consistently.
    Rows with no day change (awaiting a first refresh) sort last.
    """
    rows.sort(key=lambda r: (r["day_change_pct"] is None,
                             -(r["day_change_pct"] or 0)))
    return rows


def _analyze(symbol: str, name: str, df: pd.DataFrame,
             source: str = SRC_YAHOO, spot: float | None = None) -> dict:
    """
    WTA signal + free indicators for one symbol, as the API shape.

    When `spot` is given it replaces today's close before anything is computed,
    so the signal reflects the live price — the same treatment equities get
    from the IBKR/Schwab quote layer. Only the latest bar is ever touched.
    """
    if spot is not None and len(df):
        df = df.copy()
        last = len(df) - 1
        df.iloc[last, df.columns.get_loc("Close")] = spot
        df.iloc[last, df.columns.get_loc("High")] = max(df.iloc[last]["High"], spot)
        df.iloc[last, df.columns.get_loc("Low")] = min(df.iloc[last]["Low"], spot)

    ind = snapshot(df)
    row = {
        "symbol": symbol,
        "name": name,
        "source": source,
        "live": source != SRC_YAHOO,
        "price": ind.get("close"),
        "day_change": ind.get("day_change"),
        "day_change_pct": ind.get("day_change_pct"),
        "change_1w": ind.get("change_1w"),
        "change_1m": ind.get("change_1m"),
        "change_3m": ind.get("change_3m"),
        "change_1y": ind.get("change_1y"),
        "rsi": ind.get("rsi"),
        "adx": ind.get("adx"),
        "range_pos_52w": ind.get("range_pos_52w"),
        "signal": None, "trend": None, "st_trend": None,
        "signal_since": None, "change_since_signal_pct": None,
        "confidence": None, "verdict": None, "error": None,
    }
    try:
        res = analyze_symbol(symbol, df)
    except Exception as exc:
        row["error"] = str(exc)
        return row

    checks = confirmations(ind)
    conf = confidence(res.signal, checks)
    row.update({
        "signal": res.signal,
        "trend": res.trend,
        "st_trend": res.st_trend,
        "signal_since": str(res.signal_since),
        "change_since_signal_pct": res.change_since_signal_pct,
        "confidence": conf["confidence"],
        "verdict": conf["verdict"],
        "bull_score": conf["bull_score"],
        "checks": checks,
    })
    return row


# ---------------------------------------------------------------- crypto spot
def coinbase_spots(symbols: list[str]) -> dict[str, float]:
    """
    Live spot prices from the Coinbase Exchange public API.

    Keyless and free (`/products/<id>/ticker`). Yahoo-style crypto tickers are
    already valid Coinbase product ids, so BTC-USD works as-is. A symbol that
    errors or times out is simply absent from the result — the caller then
    falls back to the Yahoo close and labels the row delayed.
    """
    def one(sym: str) -> tuple[str, float | None]:
        try:
            r = requests.get(
                f"https://api.exchange.coinbase.com/products/{sym}/ticker",
                headers={"User-Agent": "premium-market-dashboard"}, timeout=4)
            if r.status_code != 200:
                return sym, None
            price = float(r.json().get("price"))
        except Exception:
            return sym, None
        return sym, (price if price > 0 else None)

    if not symbols:
        return {}
    with ThreadPoolExecutor(max_workers=min(8, len(symbols))) as pool:
        results = pool.map(one, symbols)
    return {sym: price for sym, price in results if price is not None}


# Chart timeframes. `yf` is the Yahoo interval, `period` the history window
# Yahoo allows for it (intraday is capped hard: 60 days below the hour, 730
# days at the hour), `cb` the matching Coinbase granularity in seconds, and
# `label` what the button says.
TIMEFRAMES = {
    "5m":  {"label": "5m",  "yf": "5m",  "period": "60d",  "cb": 300},
    "15m": {"label": "15m", "yf": "15m", "period": "60d",  "cb": 900},
    "30m": {"label": "30m", "yf": "30m", "period": "60d",  "cb": None},
    "1h":  {"label": "1H",  "yf": "1h",  "period": "730d", "cb": 3600},
    "4h":  {"label": "4H",  "yf": "4h",  "period": "730d", "cb": None},
    "1d":  {"label": "D",   "yf": "1d",  "period": "2y",   "cb": 86400},
}
TIMEFRAME_KEYS = list(TIMEFRAMES)
DEFAULT_TIMEFRAME = "1d"

# Coinbase has no 30-minute or 4-hour granularity, so those are resampled from
# the next finest it does serve.
CB_RESAMPLE = {"30m": (900, "30min"), "4h": (3600, "4h")}


COINBASE_CANDLES = "https://api.exchange.coinbase.com/products/{}/candles"
# Coinbase returns [time, low, high, open, close, volume] — note the order is
# not OHLC. One request at daily granularity yields ~350 bars, comfortably more
# than the ~65 the WTA engine needs to warm up.
COINBASE_CANDLE_COLUMNS = ["time", "Low", "High", "Open", "Close", "Volume"]


def coinbase_bars(symbol: str, timeframe: str = DEFAULT_TIMEFRAME) -> pd.DataFrame:
    """
    OHLCV at any supported timeframe from Coinbase's public candles endpoint.

    Coinbase serves 1m/5m/15m/1h/6h/1d; the 30-minute and 4-hour views are
    resampled from the next finest granularity it does have. ~350 candles come
    back per request, comfortably past the engine's ~65-bar warm-up.
    """
    tf = TIMEFRAMES.get(timeframe, TIMEFRAMES[DEFAULT_TIMEFRAME])
    gran, rule = CB_RESAMPLE.get(timeframe, (tf["cb"], None))
    if gran is None:
        gran = 86400

    r = requests.get(COINBASE_CANDLES.format(symbol.upper()),
                     params={"granularity": gran},
                     headers={"User-Agent": "premium-market-dashboard"},
                     timeout=15)
    if r.status_code == 404:
        raise ValueError(f"{symbol}: not listed on Coinbase")
    r.raise_for_status()
    rows = r.json()
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{symbol}: no candles from Coinbase")

    rows.sort(key=lambda c: c[0])
    df = pd.DataFrame(rows, columns=COINBASE_CANDLE_COLUMNS)
    df.index = pd.to_datetime(df["time"], unit="s")
    df.index.name = "Date"
    df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float)

    if rule:
        df = df.resample(rule).agg({"Open": "first", "High": "max", "Low": "min",
                                    "Close": "last", "Volume": "sum"}).dropna()
    df.attrs["bar_source"] = "Coinbase"
    return df


def coinbase_daily_bars(symbol: str) -> pd.DataFrame:
    """
    Daily OHLCV from the Coinbase Exchange public API, shaped like a Yahoo
    frame so the rest of the pipeline cannot tell the difference.

    This is the fallback for coins Coinbase lists but Yahoo does not — around
    a tenth of Coinbase's USD catalogue, mostly newer listings. Free and
    keyless, same as the spot endpoint.
    """
    return coinbase_bars(symbol, DEFAULT_TIMEFRAME)


def coinbase_currency_name(symbol: str) -> str:
    """
    Full coin name from Coinbase, e.g. TAO-USD -> "Bittensor".

    Coinbase is the authority for coins it lists. Yahoo's info endpoint can
    answer for a ticker it has no prices for, and sometimes answers about a
    different token entirely — it returns "Together As One" for TAO, which is
    Bittensor. Preferring Coinbase avoids mislabelling a holding.
    """
    base = symbol.upper().split("-")[0]
    try:
        r = requests.get(f"https://api.exchange.coinbase.com/currencies/{base}",
                         headers={"User-Agent": "premium-market-dashboard"},
                         timeout=8)
        if r.status_code == 200:
            return (r.json().get("name") or "").strip()
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------- risk
def _risk_level(vix: float | None, bull_share: float | None) -> dict:
    """
    Plain-English risk read: VIX sets the band, breadth nudges it.

    Both inputs are real (VIX is a live index, breadth is computed from the
    sector signals). When VIX is unavailable the level says so rather than
    inventing a number.
    """
    if vix is None:
        return {"level": "Unknown", "score": None, "vix": None,
                "note": "VIX unavailable on the last fetch"}
    if vix < 15:
        level, score = "Low", 20
    elif vix < 20:
        level, score = "Moderate", 40
    elif vix < 28:
        level, score = "Elevated", 65
    elif vix < 35:
        level, score = "High", 82
    else:
        level, score = "Extreme", 95

    note = f"VIX {vix:.2f}"
    if bull_share is not None:
        note += f" · {bull_share:.0f}% of sectors bullish"
        if bull_share < 30 and score < 95:
            score = min(95, score + 10)
        elif bull_share > 70 and score > 20:
            score = max(15, score - 10)
    return {"level": level, "score": score, "vix": vix, "note": note}


# ---------------------------------------------------------------- public
def _build() -> dict:
    symbols = ([s for s, _ in INDICES] + [s for s, _ in SECTORS] + [VIX]
               + [s for s, _ in FOREX] + [s for s, _ in CRYPTO])
    frames = _download(symbols)

    indices = [_analyze(s, n, frames[s]) for s, n in INDICES if s in frames]

    sectors = by_day([_analyze(s, n, frames[s]) for s, n in SECTORS if s in frames])

    # ---- forex: Yahoo daily bars, no live feed available without a key
    forex = by_day([_analyze(s, n, frames[s], source=SRC_YAHOO)
                    for s, n in FOREX if s in frames])

    # ---- crypto: Yahoo daily bars, patched with a live Coinbase spot where
    # one comes back. Rows that miss out stay honestly labelled as delayed.
    crypto_syms = [s for s, _ in CRYPTO if s in frames]
    spots = coinbase_spots(crypto_syms)
    crypto = [
        _analyze(s, n, frames[s],
                 source=SRC_COINBASE if s in spots else SRC_YAHOO,
                 spot=spots.get(s))
        for s, n in CRYPTO if s in frames
    ]
    crypto = by_day(crypto)

    vix_price = None
    vix_change = None
    if VIX in frames:
        vix_ind = snapshot(frames[VIX])
        vix_price = vix_ind.get("close")
        vix_change = vix_ind.get("day_change_pct")

    rated = [r for r in sectors if r["signal"]]
    bull_share = (100.0 * sum(1 for r in rated if "BUY" in r["signal"]) / len(rated)
                  if rated else None)

    benchmark = next((r for r in indices if r["symbol"] == BENCHMARK), None)
    if benchmark is None and indices:
        benchmark = indices[0]

    dollar = next((r for r in forex if r["symbol"] == "DX-Y.NYB"), None)
    live_crypto = sum(1 for r in crypto if r["live"])

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "benchmark": benchmark,
        "indices": indices,
        "sectors": sectors,
        "forex": forex,
        "crypto": crypto,
        "vix": {"price": vix_price, "day_change_pct": vix_change},
        "risk": _risk_level(vix_price, bull_share),
        "sector_bull_share": bull_share,
        "dollar": dollar,
        "sources": {
            "equities": SRC_YAHOO,
            "forex": SRC_YAHOO,
            "crypto": (f"{SRC_COINBASE} ({live_crypto}/{len(crypto)}) · "
                       f"history {SRC_YAHOO}") if live_crypto else SRC_YAHOO,
            "crypto_live_count": live_crypto,
            "crypto_total": len(crypto),
        },
    }


def get_market_overview(force: bool = False) -> dict:
    """Cached market panel. Serves the last good payload if a refetch fails."""
    with _lock:
        fresh = _cache["data"] is not None and \
            (time.time() - _cache["at"]) < CACHE_SECONDS
        if fresh and not force:
            return _cache["data"]
    try:
        data = _build()
    except Exception:
        print(f"[market] overview build failed:\n{traceback.format_exc()}")
        with _lock:
            if _cache["data"] is not None:
                stale = dict(_cache["data"])
                stale["stale"] = True
                return stale
        return {"generated_at": None, "benchmark": None, "indices": [],
                "sectors": [], "forex": [], "crypto": [], "dollar": None,
                "vix": {"price": None, "day_change_pct": None},
                "risk": {"level": "Unknown", "score": None, "vix": None,
                         "note": "market data fetch failed"},
                "sector_bull_share": None, "sources": {},
                "error": "market data fetch failed"}
    with _lock:
        _cache["data"] = data
        _cache["at"] = time.time()
    return data


def warm_cache() -> None:
    try:
        get_market_overview(force=True)
        print("[market] overview cache warmed")
    except Exception:
        print(f"[market] cache warm failed:\n{traceback.format_exc()}")


# ================================================================ Markets page
# One basket per asset class, each cached independently so switching tabs is
# instant after the first visit.
_class_lock = threading.Lock()
_class_cache: dict[str, dict] = {}


def basket_for(cls: str) -> list[tuple[str, str]]:
    """The (symbol, name) basket this app shows for an asset class."""
    if cls == "forex":
        return FOREX
    if cls == "crypto":
        return CRYPTO
    return asset_classes.BASKETS.get(cls, [])


_basket = basket_for  # internal alias kept for readability below


def _build_class(cls: str) -> dict:
    """Signals + free indicators for one asset class's basket."""
    basket = _basket(cls)
    if not basket:
        return {"asset_class": cls, "rows": [], "source": SRC_YAHOO,
                "error": f"no basket defined for {cls}"}

    frames = _download([s for s, _ in basket])

    spots: dict[str, float] = {}
    if cls == "crypto":
        spots = coinbase_spots([s for s, _ in basket if s in frames])

    rows = []
    for sym, name in basket:
        if sym not in frames:
            continue
        live = sym in spots
        rows.append(_analyze(sym, name, frames[sym],
                             source=SRC_COINBASE if live else SRC_YAHOO,
                             spot=spots.get(sym)))

    by_day(rows)
    live_n = sum(1 for r in rows if r["live"])
    if cls == "crypto" and live_n:
        source = f"{SRC_COINBASE} ({live_n}/{len(rows)}) · history {SRC_YAHOO}"
    else:
        source = SRC_YAHOO

    rated = [r for r in rows if r["signal"]]
    return {
        "asset_class": cls,
        "label": asset_classes.CLASS_LABELS.get(cls, cls.title()),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "rows": rows,
        "source": source,
        "live_count": live_n,
        "bull_share": (100.0 * sum(1 for r in rated if "BUY" in r["signal"])
                       / len(rated)) if rated else None,
    }


def get_class_panel(cls: str, force: bool = False) -> dict:
    """Cached basket for one asset class. Serves stale data if a refetch fails."""
    with _class_lock:
        hit = _class_cache.get(cls)
        if hit and not force and (time.time() - hit["at"]) < CACHE_SECONDS:
            return hit["data"]
    try:
        data = _build_class(cls)
    except Exception:
        print(f"[market] class panel '{cls}' failed:\n{traceback.format_exc()}")
        with _class_lock:
            hit = _class_cache.get(cls)
        if hit:
            stale = dict(hit["data"])
            stale["stale"] = True
            return stale
        return {"asset_class": cls, "rows": [], "source": SRC_YAHOO,
                "error": "market data fetch failed"}
    with _class_lock:
        _class_cache[cls] = {"at": time.time(), "data": data}
    return data


# ---------------------------------------------------------------- economy
BLS_URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
TREASURY_URL = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service"
                "/v2/accounting/od/avg_interest_rates"
                "?sort=-record_date&page%5Bsize%5D=14")

_econ_lock = threading.Lock()
_econ_cache: dict = {"at": 0.0, "data": None}
# BLS series are monthly and the keyless API allows 25 queries a day, so a long
# cache is both correct and necessary. One batched POST covers every series.
ECON_CACHE_SECONDS = 6 * 3600

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _bls_batch(series_ids: list[str]) -> dict[str, list[dict]]:
    """
    All requested BLS series in one POST — newest observation first.

    M13 rows are annual averages, not months, so they are dropped; leaving them
    in would make a year-over-year comparison silently wrong.
    """
    this_year = int(time.strftime("%Y"))
    r = requests.post(
        BLS_URL,
        json={"seriesid": series_ids, "startyear": str(this_year - 2),
              "endyear": str(this_year)},
        headers={"Content-Type": "application/json"}, timeout=25)
    r.raise_for_status()
    payload = r.json()
    if payload.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(payload.get("status", "BLS request failed"))

    out: dict[str, list[dict]] = {}
    for s in payload.get("Results", {}).get("series", []):
        obs = []
        for d in s.get("data", []):
            if d.get("period", "").upper() == "M13":
                continue
            try:
                obs.append({"year": int(d["year"]),
                            "month": int(d["period"][1:]),
                            "value": float(d["value"])})
            except (KeyError, ValueError):
                continue
        out[s["seriesID"]] = obs  # already newest-first
    return out


def _econ_stat_rows() -> list[dict]:
    """Labor and price statistics from BLS."""
    specs = asset_classes.BLS_SERIES
    blank = [{"group": "Labor & Prices", "series": sid, "label": label,
              "unit": unit, "value": None, "period": None, "change": None,
              "state": "neutral", "source": "BLS", "error": "unavailable"}
             for sid, label, _, unit, _ in specs]
    try:
        data = _bls_batch([sid for sid, *_ in specs])
    except Exception:
        print(f"[economy] BLS fetch failed:\n{traceback.format_exc()}")
        return blank

    rows = []
    for sid, label, mode, unit, higher_is_better in specs:
        obs = data.get(sid) or []
        base = {"group": "Labor & Prices", "series": sid, "label": label,
                "unit": unit, "value": None, "period": None, "change": None,
                "state": "neutral", "source": "BLS", "error": None}
        if not obs:
            rows.append({**base, "error": "no observations"})
            continue

        latest = obs[0]
        period = f"{MONTHS[latest['month'] - 1]} {latest['year']}"

        if mode == "yoy":
            year_ago = obs[12] if len(obs) > 12 else None
            if not year_ago or not year_ago["value"]:
                rows.append({**base, "period": period,
                             "error": "not enough history"})
                continue
            value = (latest["value"] - year_ago["value"]) / year_ago["value"] * 100.0
            prev_m = obs[1] if len(obs) > 1 else None
            prev_ya = obs[13] if len(obs) > 13 else None
            prev = ((prev_m["value"] - prev_ya["value"]) / prev_ya["value"] * 100.0
                    if prev_m and prev_ya and prev_ya["value"] else None)
        else:
            value = latest["value"]
            prev = obs[1]["value"] if len(obs) > 1 else None

        change = (value - prev) if prev is not None else None
        if higher_is_better is None or change is None or abs(change) < 1e-9:
            state = "neutral"
        else:
            state = "bull" if (change > 0) == higher_is_better else "bear"
        rows.append({**base, "value": value, "period": period,
                     "change": change, "state": state})
    return rows


def _econ_market_rows() -> list[dict]:
    """Market-priced macro — yields, the dollar, oil and gold, from Yahoo."""
    specs = asset_classes.ECON_MARKET
    try:
        frames = _download([s for s, _, _ in specs])
    except Exception:
        print(f"[economy] market leg failed:\n{traceback.format_exc()}")
        frames = {}

    rows = []
    for sym, label, unit in specs:
        base = {"group": "Rates & Commodities", "series": sym, "label": label,
                "unit": unit, "value": None, "period": None, "change": None,
                "state": "neutral", "source": "Yahoo Finance", "error": None}
        if sym not in frames:
            rows.append({**base, "error": "unavailable"})
            continue
        ind = snapshot(frames[sym])
        rows.append({**base,
                     "value": ind.get("close"),
                     "period": "latest close",
                     "change": ind.get("day_change"),
                     "change_pct": ind.get("day_change_pct"),
                     # These are levels, not good/bad — the arrow carries the
                     # direction and the reader supplies the interpretation.
                     "state": "neutral"})
    return rows


def _econ_treasury_rows() -> list[dict]:
    """Average interest rate the Treasury pays on marketable debt."""
    base = {"group": "Federal Debt", "series": "avg_interest_rates",
            "label": "Avg Rate on Marketable Debt", "unit": "%",
            "value": None, "period": None, "change": None, "state": "neutral",
            "source": "US Treasury FiscalData", "error": None}
    try:
        r = requests.get(TREASURY_URL, timeout=20)
        r.raise_for_status()
        records = [d for d in r.json().get("data", [])
                   if d.get("security_desc") == "Total Marketable"]
        if not records:
            return [{**base, "error": "no observations"}]
        latest = records[0]
        value = float(latest["avg_interest_rate_amt"])
        prev = float(records[1]["avg_interest_rate_amt"]) if len(records) > 1 else None
        return [{**base, "value": value, "period": latest.get("record_date"),
                 "change": (value - prev) if prev is not None else None}]
    except Exception:
        print(f"[economy] treasury leg failed:\n{traceback.format_exc()}")
        return [{**base, "error": "unavailable"}]


def get_economy(force: bool = False) -> dict:
    """
    Economy tab — all three legs are free and keyless.

      Labor & Prices     BLS public API v1 (one batched POST)
      Rates & Commodities Yahoo Finance
      Federal Debt       US Treasury FiscalData
    """
    with _econ_lock:
        if (_econ_cache["data"] is not None and not force
                and (time.time() - _econ_cache["at"]) < ECON_CACHE_SECONDS):
            return _econ_cache["data"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        legs = list(pool.map(lambda f: f(), (_econ_stat_rows,
                                             _econ_market_rows,
                                             _econ_treasury_rows)))
    rows = [r for leg in legs for r in leg]

    data = {
        "asset_class": "economy",
        "label": "Economy",
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "rows": rows,
        "source": ("BLS public API · US Treasury FiscalData · Yahoo Finance "
                   "— all free, no key"),
        "ok": sum(1 for r in rows if r["value"] is not None),
        "total": len(rows),
    }
    with _econ_lock:
        _econ_cache["data"] = data
        _econ_cache["at"] = time.time()
    return data


# ---------------------------------------------------------------- options
_opt_lock = threading.Lock()
_opt_cache: dict[str, dict] = {}
OPTION_CACHE_SECONDS = 300


def chain_ivs(root: str, expiry: str) -> dict[str, float]:
    """
    Implied volatility for every contract on one expiry, as a decimal.

    Deliberately untrimmed, unlike get_option_chain: that returns the strikes
    near spot because that is what the picker shows, but a position can sit
    anywhere on the chain and a greek needs the IV of the contract actually
    held.

    Keyed by short contract symbol, so it joins straight onto the holdings.
    Raises on a failed fetch — the caller decides what a missing expiry means.
    """
    tk = yf.Ticker(root)
    chain = tk.option_chain(expiry)
    out: dict[str, float] = {}
    for df in (chain.calls, chain.puts):
        if df is None or df.empty:
            continue
        for _, r in df.iterrows():
            try:
                iv = float(r.get("impliedVolatility"))
            except (TypeError, ValueError):
                continue
            # Yahoo returns NaN freely, and a zero IV is a contract nobody has
            # quoted rather than a contract that cannot move.
            if iv != iv or iv <= 0:
                continue
            sym = option_symbol.to_short(r.get("contractSymbol") or "")
            if sym:
                out[sym] = iv
    return out


def get_option_chain(symbol: str, expiry: str | None = None,
                     around: int = 8) -> dict:
    """
    Free (delayed) option chain from Yahoo, trimmed to the strikes that matter.

    Returns the nearest `around` strikes either side of spot for both calls and
    puts, plus the list of available expirations so the UI can offer a picker.
    """
    symbol = (symbol or "").upper()
    key = f"{symbol}|{expiry or ''}"
    with _opt_lock:
        hit = _opt_cache.get(key)
        if hit and (time.time() - hit["at"]) < OPTION_CACHE_SECONDS:
            return hit["data"]

    try:
        tk = yf.Ticker(symbol)
        expirations = list(tk.options or [])
        if not expirations:
            raise ValueError(f"no listed options for {symbol}")
        use = expiry if expiry in expirations else expirations[0]
        chain = tk.option_chain(use)

        hist = tk.history(period="5d", interval="1d")
        spot = float(hist["Close"].iloc[-1]) if len(hist) else None

        def side(df, kind):
            if df is None or df.empty:
                return []
            d = df.copy()
            if spot is not None:
                d["_dist"] = (d["strike"] - spot).abs()
                d = d.nsmallest(around * 2, "_dist")
            d = d.sort_values("strike")
            out = []
            for _, r in d.iterrows():
                def num(col):
                    v = r.get(col)
                    try:
                        v = float(v)
                    except (TypeError, ValueError):
                        return None
                    return None if v != v else v  # NaN check
                out.append({
                    "kind": kind,
                    # Short form on screen; the OCC string stays internal.
                    "contract": option_symbol.to_short(r.get("contractSymbol") or ""),
                    "strike": num("strike"),
                    "last": num("lastPrice"),
                    "bid": num("bid"),
                    "ask": num("ask"),
                    "change_pct": num("percentChange"),
                    "volume": num("volume"),
                    "open_interest": num("openInterest"),
                    "iv": (num("impliedVolatility") or 0) * 100 or None,
                    "itm": bool(r.get("inTheMoney")),
                })
            return out

        data = {
            "asset_class": "option",
            "label": "Options",
            "symbol": symbol,
            "spot": spot,
            "expiry": use,
            "expirations": expirations[:16],
            "calls": side(chain.calls, "call"),
            "puts": side(chain.puts, "put"),
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source": "Yahoo Finance option chain · delayed (free)",
            "error": None,
        }
    except Exception as exc:
        data = {"asset_class": "option", "label": "Options", "symbol": symbol,
                "spot": None, "expiry": None, "expirations": [],
                "calls": [], "puts": [],
                "source": "Yahoo Finance option chain · delayed (free)",
                "error": str(exc)}

    with _opt_lock:
        _opt_cache[key] = {"at": time.time(), "data": data}
    return data
