"""
Real-time quote layer for Premium Market Tracker.

Priority: IBKR (TWS/Gateway) -> Schwab API -> nothing (caller falls back to
Yahoo and MUST label the data as delayed).

Every quote returned here is a real quote from a live session — if a source
is unreachable or unconfigured, its symbols are simply absent from the result
and the caller labels them honestly. No synthetic values, ever.

IBKR notes:
  - Tries ports 7496 (TWS live), 7497 (TWS paper), 4001 (Gateway live),
    4002 (Gateway paper). Market data is identical on paper vs live.
  - Client ID 40 — 29-32 are reserved by the TOS_WTA bots (see CLAUDE.md),
    41 is used by wta_tv_feeds.py.
  - Read-only: only reqMktData is ever issued, never an order.

Schwab notes:
  - Uses the existing OptionAIAgent/schwab_api_client.py client. Requires
    SCHWAB_CLIENT_ID / SCHWAB_CLIENT_SECRET in the environment and a
    completed OAuth flow (schwab_tokens.json). If absent, Schwab is skipped.
"""

from __future__ import annotations

import math
import os
import re
import sys
import traceback
from datetime import datetime
from pathlib import Path

IBKR_PORTS = (7496, 7497, 4001, 4002)
IBKR_CLIENT_ID = 40
IBKR_CONNECT_TIMEOUT = 3.0
IBKR_TICKER_WAIT = 4.0

# Sources, in the order the UI trusts them
SOURCE_IBKR = "IBKR real-time"
SOURCE_SCHWAB = "Schwab real-time"
SOURCE_COINBASE = "Coinbase real-time"
SOURCE_YAHOO = "Yahoo delayed"
# Daily candles pulled from Coinbase for coins Yahoo does not list. Real data,
# but end-of-day rather than a live quote — labelled delayed accordingly.
SOURCE_COINBASE_BARS = "Coinbase delayed"

# Yahoo crypto tickers (BTC-USD, ETH-USD, …) double as Coinbase product ids.
# {1,10}: Coinbase lists single-letter bases such as S-USD (Sonic). The
# "-USD" style suffix is distinctive enough that this stays unambiguous —
# BRK-B, DX-Y.NYB and EURUSD=X all still fall through.
CRYPTO_RE = re.compile(r"^[A-Z0-9]{1,10}-(USD|USDT|USDC|EUR|GBP)$")


def is_crypto(symbol: str) -> bool:
    return bool(CRYPTO_RE.match(symbol.upper()))


def _valid_price(p) -> bool:
    return p is not None and isinstance(p, (int, float)) \
        and not math.isnan(p) and p > 0


# ---------------------------------------------------------------- IBKR
def _ibkr_quotes(symbols: list[str]) -> dict[str, dict]:
    """
    Snapshot quotes via the official IBKR Python API (`ibapi`, the same
    package the ibkr_mcp_server venv runs in production).
    """
    try:
        from ibapi.client import EClient
        from ibapi.contract import Contract
        from ibapi.wrapper import EWrapper
    except ImportError:
        return {}  # ibapi not installed

    import socket
    import threading

    # Fast pre-check so we don't pay EClient's slower connect timeout on
    # every dead port.
    open_port = None
    for port in IBKR_PORTS:
        try:
            with socket.create_connection(("127.0.0.1", port),
                                          timeout=IBKR_CONNECT_TIMEOUT):
                open_port = port
                break
        except OSError:
            continue
    if open_port is None:
        return {}

    TICK_LAST, TICK_CLOSE, TICK_DELAYED_LAST = 4, 9, 68

    class _SnapshotApp(EWrapper, EClient):
        def __init__(self):
            EClient.__init__(self, self)
            self.ready = threading.Event()
            self.prices: dict[int, dict] = {}
            self.snapshot_done: set[int] = set()

        def nextValidId(self, orderId):
            self.ready.set()

        def tickPrice(self, reqId, tickType, price, attrib):
            if price is not None and price > 0:
                slot = self.prices.setdefault(reqId, {})
                if tickType == TICK_LAST:
                    slot["last"] = price
                elif tickType == TICK_DELAYED_LAST:
                    slot["delayed_last"] = price
                elif tickType == TICK_CLOSE:
                    slot["close"] = price

        def tickSnapshotEnd(self, reqId):
            self.snapshot_done.add(reqId)

        def error(self, *args):
            pass  # per-symbol errors just leave that symbol unquoted

    app = _SnapshotApp()
    quotes: dict[str, dict] = {}
    try:
        app.connect("127.0.0.1", open_port, clientId=IBKR_CLIENT_ID)
        thread = threading.Thread(target=app.run, daemon=True)
        thread.start()
        if not app.ready.wait(timeout=IBKR_CONNECT_TIMEOUT + 2):
            return {}

        app.reqMarketDataType(1)  # real-time; unsubscribed symbols just error out
        req_map: dict[int, str] = {}
        for i, sym in enumerate(symbols):
            contract = Contract()
            contract.symbol = sym
            contract.secType = "STK"
            contract.exchange = "SMART"
            contract.currency = "USD"
            req_id = 1000 + i
            req_map[req_id] = sym
            app.reqMktData(req_id, contract, "", True, False, [])

        deadline = IBKR_TICKER_WAIT
        waited = 0.0
        while waited < deadline and len(app.snapshot_done) < len(req_map):
            threading.Event().wait(0.25)
            waited += 0.25

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for req_id, sym in req_map.items():
            slot = app.prices.get(req_id, {})
            price = slot.get("last")
            source = SOURCE_IBKR
            if not _valid_price(price):
                price = slot.get("delayed_last")
                source = "IBKR delayed"
            if not _valid_price(price):
                # Prior close from IBKR is real data but NOT a live quote —
                # skip it so the row falls back to Yahoo and is labeled
                # delayed, rather than dressing up a stale price.
                continue
            quotes[sym] = {"price": float(price), "source": source, "time": now}
    except Exception:
        print(f"[quotes] IBKR quote fetch failed:\n{traceback.format_exc()}")
    finally:
        try:
            app.disconnect()
        except Exception:
            pass
    return quotes


# ---------------------------------------------------------------- Schwab
def _schwab_quotes(symbols: list[str]) -> dict[str, dict]:
    client_id = os.getenv("SCHWAB_CLIENT_ID")
    client_secret = os.getenv("SCHWAB_CLIENT_SECRET")
    if not client_id or not client_secret:
        return {}

    # The Schwab client lives in the parent OptionAIAgent directory
    parent = str(Path(__file__).parent.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    try:
        from schwab_api_client import SchwabClient
        client = SchwabClient(client_id, client_secret)
    except Exception:
        print(f"[quotes] Schwab client unavailable:\n{traceback.format_exc()}")
        return {}

    quotes: dict[str, dict] = {}
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for sym in symbols:
        try:
            data = client.get_quote(sym)
        except Exception:
            continue
        if not data:
            continue
        q = data.get("quote", data)
        price = q.get("lastPrice") or q.get("mark") or q.get("closePrice")
        if _valid_price(price):
            quotes[sym] = {"price": float(price), "source": SOURCE_SCHWAB,
                           "time": now}
    return quotes


# ---------------------------------------------------------------- Coinbase
def _coinbase_quotes(symbols: list[str]) -> dict[str, dict]:
    """
    Spot prices for crypto pairs from the keyless Coinbase Exchange public API.

    Free, no account, no key. Crypto trades 24/7, so this is the only source
    here that is reliably live outside equity hours.
    """
    pairs = [s for s in symbols if is_crypto(s)]
    if not pairs:
        return {}
    try:
        from market_data import coinbase_spots
    except ImportError:
        return {}

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return {sym: {"price": price, "source": SOURCE_COINBASE, "time": now}
            for sym, price in coinbase_spots(pairs).items()
            if _valid_price(price)}


# ---------------------------------------------------------------- public
def get_realtime_quotes(symbols: list[str]) -> dict[str, dict]:
    """
    Returns {symbol: {"price", "source", "time"}} for every symbol a
    real-time source could quote. Symbols absent from the result have NO
    real-time quote available — callers must fall back to Yahoo and label
    the row as delayed.

    Crypto goes to Coinbase first (it is the authoritative venue for those
    pairs and needs no credentials); everything else tries IBKR then Schwab.
    """
    if not symbols:
        return {}
    quotes = _coinbase_quotes(symbols)
    # Don't pay IBKR's port scan when the only symbols left are crypto pairs
    # it wouldn't quote as stocks anyway.
    remaining = [s for s in symbols if s not in quotes and not is_crypto(s)]
    if remaining:
        quotes.update(_ibkr_quotes(remaining))
    remaining = [s for s in remaining if s not in quotes]
    if remaining:
        quotes.update(_schwab_quotes(remaining))
    return quotes
