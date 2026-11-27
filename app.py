"""
Premium Market Tracker — Market Trend Signal-style watchlist + portfolio driven by
WTA signals.

- Watch List: add symbols one at a time or import a pipe-delimited CSV.
- Portfolio: holdings with shares + purchase price, valued live, with the same
  signal columns (MTS "Current Holdings" style).
- Every refresh compares each symbol's new signal to the stored one; any
  transition (BUY->HOLD, HOLD->BUY, ...) is recorded on the Alerts tab and
  emailed (subject "Portfolio Alert for symbol X" if the symbol is a holding,
  "Alert for symbol X" otherwise — same convention as the old MTS emails).

Run:  python app.py   (serves on http://127.0.0.1:5001)

.env (same convention as the rest of the project):
    EMAIL_ADDRESS / EMAIL_PASSWORD / SMTP_SERVER / SMTP_PORT
    ALERT_TO          # recipient; defaults to EMAIL_ADDRESS
    REFRESH_MINUTES   # background auto-refresh interval (default 15)
"""

from __future__ import annotations

import json
import os
import re
import secrets
import smtplib
import sqlite3
import threading
import time
import traceback
from datetime import datetime, time as dtime, timedelta
from email.mime.text import MIMEText
from pathlib import Path

from flask import (Flask, flash, has_request_context, jsonify, redirect,
                   render_template, request, session, url_for)

import apppaths

try:
    from dotenv import load_dotenv
    load_dotenv(apppaths.data(".env"))
except ImportError:
    pass

import yfinance as yf

import asset_classes
import csv_import
import daily_digest
import digest
import earnings
import earnings_calendar
import earnings_report
import greeks
import market_data
import alert_outcomes
import option_expiry
import option_symbol
import position_alerts
import screener5m
import screeners
import track_record
import universe
from asset_classes import CLASSES, CLASS_KEYS, CLASS_LABELS, HOLDABLE, classify
from indicators import confidence, confirmations, snapshot
from quotes import (SOURCE_COINBASE_BARS, SOURCE_YAHOO,
                    get_realtime_quotes, is_crypto)
from signal_engine import analyze_symbol

APP_DIR = apppaths.DATA_DIR
DB_PATH = apppaths.data("portfolio.db")

# Frozen builds unpack the templates to a temp folder, so Flask cannot find
# them relative to this module. From source both paths are the same folder.
app = Flask(__name__, template_folder=str(apppaths.resource("templates")))
# Rows carry a symbol, not a parsed contract. Exposing the whole status keeps
# the expiry rules in one module instead of half-restating them in Jinja.
app.jinja_env.globals["expiry_of"] = option_expiry.status
# Debug is off (this app runs unattended), which would otherwise cache the
# templates for the life of the process — edits to a template would need a
# restart to show up.
app.config["TEMPLATES_AUTO_RELOAD"] = True
# Only used to sign the flash-message cookie. A per-process random key is fine
# here — the worst case of a restart is that a pending status message is lost.
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(16)

REFRESH_MINUTES = int(os.getenv("REFRESH_MINUTES", "15"))

SIGNAL_ORDER = ["STRONG BUY", "BUY", "HOLD", "SELL", "STRONG SELL"]

# Wide enough for OCC option contracts (SPY260803C00756000 is 18 characters)
# as well as futures, FX and index tickers.
SYMBOL_PATTERN = r"[A-Za-z0-9.\-^=]{1,21}"

DEFAULT_WATCHLIST_NAME = "My Watchlist"
DEFAULT_PORTFOLIO_NAME = "My Portfolio"


def norm_symbol(raw: str | None) -> str:
    """
    Canonical form of anything a user types, pastes or imports.

    Option contracts collapse to the short form (EXEL260918C60) whichever way
    they were written, so a broker's padded OCC string and the short form are
    the same row. Everything else is just upper-cased.
    """
    return option_symbol.to_short((raw or "").strip().upper())


# ---------------------------------------------------------------- database
def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_named_list(conn, table: str, default_name: str) -> None:
    row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
    if row and row["n"]:
        return
    conn.execute(
        f"INSERT INTO {table} (id, name, sort_order, created_at) "
        "VALUES (1, ?, 0, ?)",
        (default_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )


def _named_lists(conn, table: str) -> list[dict]:
    _ensure_named_list(conn, table, DEFAULT_WATCHLIST_NAME
                       if table == "watchlists" else DEFAULT_PORTFOLIO_NAME)
    return [dict(r) for r in conn.execute(
        f"SELECT id, name, sort_order, created_at FROM {table} "
        "ORDER BY sort_order, id").fetchall()]


def _resolve_current_list(conn, table: str, raw: str | None, session_key: str,
                          default_name: str) -> tuple[list[dict], int, dict]:
    _ensure_named_list(conn, table, default_name)
    rows = _named_lists(conn, table)
    valid = {r["id"] for r in rows}
    # Background callers (the refresh loop, the screener warmer) run on a
    # worker thread with no active HTTP request, so there is no session to
    # read or write — fall back to the raw value if given, else the first
    # list, and skip touching `session` entirely rather than crashing.
    in_request = has_request_context()

    current = None
    if raw is not None:
        try:
            picked = int(raw)
        except (TypeError, ValueError):
            picked = None
        current = picked if picked in valid else rows[0]["id"]
        if in_request:
            session[session_key] = current
    elif in_request:
        try:
            picked = int(session.get(session_key))
        except (TypeError, ValueError):
            picked = None
        current = picked if picked in valid else rows[0]["id"]
        session[session_key] = current
    else:
        current = rows[0]["id"]

    row = next(r for r in rows if r["id"] == current)
    return rows, current, row


def current_watchlist_state(conn, raw: str | None = None) -> tuple[list[dict], int, dict]:
    return _resolve_current_list(conn, "watchlists", raw,
                                 "current_watchlist_id",
                                 DEFAULT_WATCHLIST_NAME)


def current_portfolio_state(conn, raw: str | None = None) -> tuple[list[dict], int, dict]:
    return _resolve_current_list(conn, "portfolios", raw,
                                 "current_portfolio_id",
                                 DEFAULT_PORTFOLIO_NAME)


def upsert_watchlist_symbol(conn, watchlist_id: int, symbol: str,
                            name: str | None, cls: str, verified: int,
                            added_at: str | None = None) -> None:
    conn.execute(
        "INSERT INTO watchlist (watchlist_id, symbol, name, asset_class, "
        "class_verified, added_at) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(watchlist_id, symbol) DO UPDATE SET "
        "name=COALESCE(NULLIF(excluded.name,''), watchlist.name), "
        "asset_class=excluded.asset_class, synthetic=0, "
        "class_verified=excluded.class_verified",
        (watchlist_id, symbol, name, cls, verified,
         added_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )


def init_db() -> None:
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS watchlists (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS portfolios (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS watchlist (
            watchlist_id INTEGER NOT NULL DEFAULT 1,
            symbol       TEXT NOT NULL,
            name         TEXT,
            added_at     TEXT NOT NULL,
            PRIMARY KEY (watchlist_id, symbol)
        );
        CREATE TABLE IF NOT EXISTS holdings (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol         TEXT NOT NULL,
            name           TEXT,
            shares         REAL NOT NULL,
            purchase_price REAL NOT NULL,
            purchase_date  TEXT,
            added_at       TEXT NOT NULL,
            portfolio_id   INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS signal_state (
            symbol           TEXT PRIMARY KEY,
            signal           TEXT,
            trend            TEXT,
            st_trend         TEXT,
            price            REAL,
            bar_date         TEXT,
            signal_since     TEXT,
            price_at_signal  REAL,
            change_pct       REAL,
            error            TEXT,
            updated_at       TEXT
        );
        CREATE TABLE IF NOT EXISTS position_alerts (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol     TEXT NOT NULL,
            kind       TEXT NOT NULL,
            detail     TEXT,
            positions  INTEGER,
            gain       REAL,
            created_at TEXT NOT NULL,
            read       INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS option_iv (
            symbol   TEXT PRIMARY KEY,
            iv       REAL NOT NULL,
            expiry   TEXT,
            root     TEXT,
            fetched_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS retired (
            symbol      TEXT PRIMARY KEY,
            retired_at  TEXT NOT NULL,
            reason      TEXT,
            last_price  REAL,
            last_signal TEXT
        );
        CREATE TABLE IF NOT EXISTS alert_outcomes (
            alert_id    INTEGER NOT NULL,
            horizon     INTEGER NOT NULL,
            ref_symbol  TEXT NOT NULL,
            entry_date  TEXT,
            entry_price REAL,
            exit_date   TEXT,
            exit_price  REAL,
            return_pct  REAL,
            signed_return_pct REAL,
            correct     INTEGER,
            stamped_at  TEXT NOT NULL,
            PRIMARY KEY (alert_id, horizon)
        );
        CREATE TABLE IF NOT EXISTS expiry_alerts (
            symbol      TEXT NOT NULL,
            rung        INTEGER NOT NULL,
            dte         INTEGER,
            moneyness   TEXT,
            created_at  TEXT NOT NULL,
            PRIMARY KEY (symbol, rung)
        );
        CREATE TABLE IF NOT EXISTS alert_prefs (
            symbol         TEXT PRIMARY KEY,
            email_enabled  INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS settings (
            key    TEXT PRIMARY KEY,
            value  TEXT
        );
        CREATE TABLE IF NOT EXISTS alerts (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol       TEXT NOT NULL,
            from_signal  TEXT NOT NULL,
            to_signal    TEXT NOT NULL,
            price        REAL,
            created_at   TEXT NOT NULL,
            read         INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS notes (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol      TEXT,
            body        TEXT NOT NULL,
            created_at  TEXT NOT NULL
        );
        """)
        # Migrations for databases created by earlier versions
        for table, column, decl in [
            ("watchlist", "name", "TEXT"),
            ("signal_state", "st_trend", "TEXT"),
            ("signal_state", "price_source", "TEXT"),
            ("signal_state", "quote_time", "TEXT"),
            ("signal_state", "day_change_pct", "REAL"),
            ("signal_state", "prev_close", "REAL"),
            ("signal_state", "rsi", "REAL"),
            ("signal_state", "adx", "REAL"),
            ("signal_state", "confidence", "REAL"),
            ("watchlist", "asset_class", "TEXT"),
            ("holdings", "asset_class", "TEXT"),
            # 0 = guessed from the symbol's shape, 1 = confirmed by Yahoo's
            # quoteType. Shape alone can't tell SPY (ETF) from AAPL (equity),
            # so unverified rows get resolved once in the background.
            ("watchlist", "class_verified", "INTEGER NOT NULL DEFAULT 0"),
            ("holdings", "class_verified", "INTEGER NOT NULL DEFAULT 0"),
            # How close the engine's two adaptive lines are to crossing,
            # as a fraction of this symbol's own median gap. Feeds the
            # "about to flip" section of the Dashboard digest.
            ("signal_state", "flip_ratio", "REAL"),
            # Signal track record over closed historical episodes. Only
            # populated while the Track Record setting is on.
            ("signal_state", "tr_n", "INTEGER"),
            ("signal_state", "tr_win_rate", "REAL"),
            ("signal_state", "tr_avg_return", "REAL"),
            ("signal_state", "tr_avg_bars", "REAL"),
            ("signal_state", "tr_json", "TEXT"),
            # 1 = enrolled only because an option on it is tracked. These
            # refresh like any other symbol but stay out of the Watch List,
            # so watching a contract does not silently add its underlying
            # to a list you curate by hand.
            ("watchlist", "synthetic", "INTEGER NOT NULL DEFAULT 0"),
            # Shares per contract. 100 for a standard US equity option, 1 for
            # anything else. Stored per holding rather than derived, because
            # a split or special dividend leaves an *adjusted* contract on 10
            # or 50 shares, and index options have their own multipliers —
            # hardcoding 100 would be right today and silently wrong the first
            # time one of those turns up.
            ("holdings", "multiplier", "REAL"),
            ("holdings", "portfolio_id", "INTEGER NOT NULL DEFAULT 1"),
        ]:
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

        watch_cols = {r[1] for r in conn.execute("PRAGMA table_info(watchlist)")}
        if "watchlist_id" not in watch_cols:
            conn.execute("DROP TABLE IF EXISTS watchlist_new")
            conn.execute("""
                CREATE TABLE watchlist_new (
                    watchlist_id   INTEGER NOT NULL DEFAULT 1,
                    symbol         TEXT NOT NULL,
                    name           TEXT,
                    added_at       TEXT NOT NULL,
                    asset_class    TEXT,
                    class_verified INTEGER NOT NULL DEFAULT 0,
                    synthetic      INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (watchlist_id, symbol)
                )
            """)
            conn.execute(
                """INSERT INTO watchlist_new
                         (watchlist_id, symbol, name, added_at, asset_class,
                          class_verified, synthetic)
                   SELECT 1, symbol, name, added_at, asset_class,
                          class_verified, synthetic
                     FROM watchlist""")
            conn.execute("DROP TABLE watchlist")
            conn.execute("ALTER TABLE watchlist_new RENAME TO watchlist")

        _ensure_named_list(conn, "watchlists", DEFAULT_WATCHLIST_NAME)
        _ensure_named_list(conn, "portfolios", DEFAULT_PORTFOLIO_NAME)
        conn.execute(
            "UPDATE watchlist SET watchlist_id=1 "
            "WHERE watchlist_id IS NULL OR watchlist_id < 1")
        conn.execute(
            "UPDATE holdings SET portfolio_id=1 "
            "WHERE portfolio_id IS NULL OR portfolio_id < 1")

        # Signals computed on option contracts before the engine stopped
        # producing them. Nothing rewrites these rows now, so without this
        # they would sit on the page for ever, rendering identically to a
        # real signal. Idempotent, and cheap enough to run every start.
        stale = [r["symbol"] for r in conn.execute(
            "SELECT symbol FROM signal_state WHERE signal IS NOT NULL")
            if option_symbol.is_option(r["symbol"])]
        for sym in stale:
            conn.execute(
                """UPDATE signal_state SET signal=NULL, trend=NULL,
                     st_trend=NULL, signal_since=NULL, price_at_signal=NULL,
                     change_pct=NULL, confidence=NULL, tr_n=NULL,
                     tr_win_rate=NULL, tr_avg_return=NULL, tr_avg_bars=NULL,
                     tr_json=NULL, error=?
                   WHERE symbol=?""",
                (f"signal comes from {option_symbol.parse(sym)['root']}", sym))
        if stale:
            print(f"[signals] cleared {len(stale)} contract-level signal(s)")

        # Option names stored before tidy_name() carry Yahoo's three-decimal
        # strike ("310.000 call"). Rewritten once so the columns match.
        for table in ("watchlist", "holdings"):
            rows = [(r["symbol"], r["name"]) for r in conn.execute(
                f"SELECT DISTINCT symbol, name FROM {table} "
                "WHERE name IS NOT NULL AND name != ''")]
            fixed = 0
            for sym, nm in rows:
                tidy = option_symbol.tidy_name(nm)
                if tidy != nm:
                    conn.execute(f"UPDATE {table} SET name=? WHERE symbol=?",
                                 (tidy, sym))
                    fixed += 1
            if fixed:
                print(f"[names] tidied {fixed} option name(s) in {table}")

        # Backfill multipliers for rows that predate the column. Options get
        # the configured default, everything else 1.
        need = [r["symbol"] for r in conn.execute(
            "SELECT DISTINCT symbol FROM holdings WHERE multiplier IS NULL")]
        if need:
            default = default_multiplier(conn)
            for sym in need:
                conn.execute(
                    "UPDATE holdings SET multiplier=? WHERE symbol=? "
                    "AND multiplier IS NULL",
                    (default if option_symbol.is_option(sym) else 1.0, sym))
            print(f"[multiplier] set on {len(need)} symbol(s)")

        # Backfill asset classes for rows that predate the column. Done from
        # the symbol's shape alone — no network call at startup.
        for table in ("watchlist", "holdings"):
            symbols = {r["symbol"] for r in conn.execute(
                f"SELECT DISTINCT symbol FROM {table} WHERE asset_class IS NULL")}
            for symbol in symbols:
                # Every row for a symbol shares its class, so keying off the
                # symbol covers repeated holdings in one statement.
                conn.execute(
                    f"UPDATE {table} SET asset_class=? "
                    "WHERE symbol=? AND asset_class IS NULL",
                    (classify(symbol), symbol))


def reclassify_unverified() -> None:
    """
    Resolve shape-guessed asset classes against Yahoo's quoteType.

    Runs once per symbol, on a background thread — a ticker's class doesn't
    change, so a row is only ever looked up until it is marked verified.
    """
    with db() as conn:
        pending = sorted({r["symbol"] for r in conn.execute(
            "SELECT symbol FROM watchlist WHERE class_verified = 0 "
            "UNION SELECT symbol FROM holdings WHERE class_verified = 0")})
    if not pending:
        return

    for symbol in pending:
        try:
            quote_type = yf.Ticker(option_symbol.to_occ(symbol)).info.get("quoteType")
        except Exception:
            continue  # leave it unverified; the next start will retry
        if not quote_type:
            continue
        cls = classify(symbol, quote_type)
        with db() as conn:
            for table in ("watchlist", "holdings"):
                conn.execute(
                    f"UPDATE {table} SET asset_class=?, class_verified=1 "
                    "WHERE symbol=?", (cls, symbol))
    print(f"[classes] verified {len(pending)} symbol(s) against Yahoo quoteType")


def tracked_symbols(conn) -> list[str]:
    """All symbols that need signals: every tracked row plus option roots."""
    direct = {r["symbol"] for r in conn.execute(
        "SELECT symbol FROM watchlist UNION SELECT symbol FROM holdings")}
    roots = {p["root"] for s in direct
             if (p := option_symbol.parse(s)) is not None}
    return sorted(direct | roots)


DEFAULT_OPTION_MULTIPLIER = 100.0


def default_multiplier(conn) -> float:
    """Shares per contract applied to new option holdings."""
    try:
        v = float(get_setting(conn, "option_multiplier",
                              str(DEFAULT_OPTION_MULTIPLIER)))
        return v if v > 0 else DEFAULT_OPTION_MULTIPLIER
    except (TypeError, ValueError):
        return DEFAULT_OPTION_MULTIPLIER


def multiplier_for(row) -> float:
    """
    Shares per contract for one holding row.

    Uses the stored value when there is one, so an adjusted contract keeps
    whatever it was set to, and falls back to the shape of the symbol only for
    rows written before the column existed.
    """
    try:
        stored = row["multiplier"]
    except (KeyError, IndexError, TypeError):
        stored = None
    if stored:
        return float(stored)
    return (DEFAULT_OPTION_MULTIPLIER
            if option_symbol.is_option(row["symbol"]) else 1.0)


def position_value(row, price) -> float | None:
    """
    What a position is actually worth, in dollars.

    The single place this arithmetic lives. It was written out in five
    different places and only one of them applied the contract multiplier, so
    the exit-alert email and the Portfolio page quoted different P&L for the
    same position. One contract of a $9.05 call is $905, not $9.05.
    """
    if price is None:
        return None
    return (row["shares"] or 0) * price * multiplier_for(row)


def position_cost(row) -> float:
    """The same arithmetic against the price paid."""
    return (row["shares"] or 0) * (row["purchase_price"] or 0) * multiplier_for(row)


def sync_option_underlyings(conn) -> tuple[int, int]:
    """
    Mirror option underlyings into every watch list as hidden synthetic rows.

    The signal engine now also tracks the roots directly, so these rows are
    about UI bookkeeping rather than being the only thing keeping an
    underlying alive. Keeping them in each list preserves the old hidden-row
    model: if you later add the stock itself by hand it simply stops being
    synthetic on that list.

    Returns (added, removed).
    """
    tracked = {r["symbol"] for r in conn.execute(
        "SELECT symbol FROM watchlist UNION SELECT symbol FROM holdings")}
    wanted = {p["root"] for s in tracked
              if (p := option_symbol.parse(s)) is not None}
    watchlists = [r["id"] for r in conn.execute(
        "SELECT id FROM watchlists ORDER BY sort_order, id")]
    existing = {(r["watchlist_id"], r["symbol"]): r["synthetic"]
                for r in conn.execute(
                    "SELECT watchlist_id, symbol, synthetic FROM watchlist")}

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    added = 0
    for watchlist_id in watchlists:
        for root in sorted(wanted):
            if (watchlist_id, root) in existing:
                continue
            conn.execute(
                "INSERT INTO watchlist (watchlist_id, symbol, name, added_at, "
                "asset_class, synthetic) VALUES (?, ?, ?, ?, ?, 1)",
                (watchlist_id, root, None, now, classify(root)))
            added += 1

    # A synthetic row whose last contract has gone is no longer earning its
    # place. A row the user added themselves is never touched, even if it was
    # synthetic first — promote_underlying() clears the flag for that.
    stale = [(watchlist_id, symbol)
             for (watchlist_id, symbol), syn in existing.items()
             if syn and symbol not in wanted]
    for watchlist_id, root in stale:
        conn.execute(
            "DELETE FROM watchlist WHERE watchlist_id=? AND symbol=? "
            "AND synthetic=1",
            (watchlist_id, root))
    return added, len(stale)


def promote_underlying(conn, symbol: str, watchlist_id: int | None = None) -> None:
    """A symbol the user adds by hand stops being synthetic on that list."""
    if watchlist_id is None:
        conn.execute("UPDATE watchlist SET synthetic=0 WHERE symbol=?", (symbol,))
    else:
        conn.execute(
            "UPDATE watchlist SET synthetic=0 WHERE watchlist_id=? AND symbol=?",
            (watchlist_id, symbol))


def underlying_of(conn, symbol: str) -> dict | None:
    """The underlying's signal row for an option, or None."""
    p = option_symbol.parse(symbol)
    if p is None:
        return None
    row = conn.execute(
        "SELECT symbol, signal, trend, st_trend, signal_since, price, "
        "confidence FROM signal_state WHERE symbol=?", (p["root"],)).fetchone()
    return dict(row) if row else {"symbol": p["root"], "signal": None}


def attach_option_context(conn, rows) -> None:
    """
    Give every option row its underlying's signal and its own arithmetic.

    Done in one query for all the roots on the page rather than per row. The
    underlying's signal is attached as the *underlying's* — never copied into
    the row's own signal field. "Buy HAL" is not "buy the HAL 35 call": a call
    is direction plus time decay plus a strike, and silently relabelling one
    as the other would invent a judgement nobody made.
    """
    opts = [r for r in rows if option_symbol.is_option(r["symbol"])]
    if not opts:
        return
    want_greeks = feature_on(conn, "feature_greeks")
    rate = risk_free_rate(conn) if want_greeks else None
    roots = sorted({option_symbol.parse(r["symbol"])["root"] for r in opts})
    marks = ",".join("?" * len(roots))
    under = {r["symbol"]: dict(r) for r in conn.execute(
        f"""SELECT symbol, signal, trend, st_trend, signal_since, price,
                   confidence, day_change_pct
              FROM signal_state WHERE symbol IN ({marks})""", roots)}
    for r in opts:
        root = option_symbol.parse(r["symbol"])["root"]
        u = under.get(root)
        r["under"] = u
        # Moneyness needs the underlying's price, which tracking the
        # underlyings is what makes free here.
        spot = (u or {}).get("price")
        r["opt"] = option_expiry.status(r["symbol"], spot)
        if want_greeks:
            g = option_greeks(conn, r["symbol"], spot, rate)
            r["greeks"] = g
            mult = multiplier_for(r)
            # Always available: what one contract carries. This is the only
            # meaningful figure on the Watch List, where nothing is held.
            r["per_contract"] = greeks.position(g, 1, mult) if g else None
            # Only where something is actually held.
            r["pos_greeks"] = (greeks.position(g, r["shares"], mult)
                               if g and r.get("shares") else None)


def symbol_still_tracked(conn, symbol: str) -> bool:
    return symbol in set(tracked_symbols(conn))


# ---------------------------------------------------------------- alerts / email
# Email settings resolve in three steps: what the user saved on the Settings
# page, then the matching .env variable, then the default. The database comes
# first so the packaged build — which has no .env and no text editor next to
# it — is configurable from the UI alone. Anyone already running from source
# with a .env keeps working untouched until they save something.
EMAIL_DEFAULTS = {
    "email_address": "",
    "email_password": "",
    "alert_to": "",
    "smtp_server": "smtp.gmail.com",
    "smtp_port": "587",
}
EMAIL_ENV = {
    "email_address": "EMAIL_ADDRESS",
    "email_password": "EMAIL_PASSWORD",
    "alert_to": "ALERT_TO",
    "smtp_server": "SMTP_SERVER",
    "smtp_port": "SMTP_PORT",
}
# Deliberately loose: the SMTP server is the real validator. This only catches
# a typo like a missing @ before the user waits for a send to fail.
EMAIL_RE = re.compile(r"^[^@\s,]+@[^@\s,]+\.[^@\s,]+$")


def email_settings(conn) -> dict:
    cfg = {key: get_setting(conn, key, os.getenv(EMAIL_ENV[key], default))
           for key, default in EMAIL_DEFAULTS.items()}
    if not cfg["alert_to"]:
        cfg["alert_to"] = cfg["email_address"]
    return cfg


def _send_mail(cfg: dict, subject: str, body: str,
               subtype: str = "plain") -> str:
    """
    Send one message. Returns "" on success, or a message to show the user.

    `subtype` is "plain" for the signal alerts and "html" for the daily
    earnings report, which is a table.
    """
    address, password = cfg["email_address"], cfg["email_password"]
    if not address or not password:
        return "No sending address and app password saved yet."
    to_addr = cfg["alert_to"] or address
    try:
        port = int(cfg["smtp_port"])
    except (TypeError, ValueError):
        port = 587

    msg = MIMEText(body, subtype)
    msg["Subject"] = subject
    msg["From"] = address
    msg["To"] = to_addr
    try:
        with smtplib.SMTP(cfg["smtp_server"], port, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(address, password)
            smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        return ("The mail server rejected that address and password. Gmail "
                "needs a 16-character App Password, not your normal password.")
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
    return ""


def send_alert_email(symbol: str, from_signal: str, to_signal: str,
                     price: float, in_portfolio: bool,
                     price_source: str = SOURCE_YAHOO) -> None:
    with db() as conn:
        cfg = email_settings(conn)
    if not cfg["email_address"] or not cfg["email_password"]:
        return  # email not configured; in-app alert only

    prefix = "Portfolio Alert" if in_portfolio else "Alert"
    subject = f"{prefix} for symbol {symbol}: {from_signal} to {to_signal}"
    body = (f"Trend Following Symbol {symbol}'s signal changed from "
            f"{from_signal} to {to_signal}.\n\n"
            f"Last price: {price:.2f}\n"
            f"Price source: {price_source}\n"
            f"Time: {datetime.now():%Y-%m-%d %H:%M:%S}\n\n"
            f"— Premium Market Tracker (WTA signals)")
    error = _send_mail(cfg, subject, body)
    if error:
        print(f"[email] failed to send alert for {symbol}: {error}")
    else:
        print(f"[email] sent: {subject} -> {cfg['alert_to']}")


# Transition filtering. Signals collapse to three classes (STRONG BUY/BUY ->
# Buy, HOLD -> Hold, STRONG SELL/SELL -> Sell), giving these filterable
# transitions. The two "within family" entries cover e.g. Buy <-> Strong Buy.
ALL_TRANSITIONS = [
    ("BUY>HOLD", "Buy → Hold"),
    ("HOLD>BUY", "Hold → Buy"),
    ("BUY>SELL", "Buy → Sell"),
    ("SELL>BUY", "Sell → Buy"),
    ("SELL>HOLD", "Sell → Hold"),
    ("HOLD>SELL", "Hold → Sell"),
    ("BUY>BUY", "Buy ↔ Strong Buy"),
    ("SELL>SELL", "Sell ↔ Strong Sell"),
]
ALL_TRANSITION_KEYS = [k for k, _ in ALL_TRANSITIONS]


def signal_class(signal: str) -> str:
    if "BUY" in signal:
        return "BUY"
    if "SELL" in signal:
        return "SELL"
    return "HOLD"


def transition_key(from_signal: str, to_signal: str) -> str:
    return f"{signal_class(from_signal)}>{signal_class(to_signal)}"


def get_setting(conn, key: str, default: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def get_alert_filter(conn) -> set[str]:
    """Enabled transition keys; defaults to all transitions."""
    raw = get_setting(conn, "alert_filter", ",".join(ALL_TRANSITION_KEYS))
    return {k for k in raw.split(",") if k in ALL_TRANSITION_KEYS}


def filter_applies_to_email(conn) -> bool:
    return get_setting(conn, "alert_filter_emails", "0") == "1"


# Two lists, two sets of email rules. You care about them differently: a
# holding turning negative is money at risk, while a watch-list name is an
# idea — and with a long watch list, its noise will bury the alerts that
# actually cost you something.
ALERT_LISTS = [
    {"key": "portfolio", "label": "Portfolio",
     "blurb": "Symbols you hold. A symbol you both hold and watch counts here "
              "— money at risk takes priority."},
    {"key": "watchlist", "label": "Watch list",
     "blurb": "Symbols you watch but do not hold."},
]
ALERT_LIST_KEYS = [a["key"] for a in ALERT_LISTS]


def alert_window_min(conn) -> int:
    """Minutes over which a repeat of an already-announced signal is muted."""
    try:
        return max(0, int(get_setting(conn, "alert_window_min", "90")))
    except ValueError:
        return 90


def is_repeat(conn, symbol: str, to_signal: str) -> bool:
    """
    True when we have already emailed this symbol arriving at this same signal
    inside the window — i.e. it is oscillating, not telling us anything new.

    This deliberately keys on the DESTINATION signal rather than on elapsed
    time. A plain time-based cooldown would swallow a genuine move: a symbol
    that goes Hold to Strong Buy at 10:00 and Strong Buy to Strong Sell at
    10:05 must still alert, because Strong Sell is news. Under this rule it
    does — Strong Sell has not been announced in the window, so it goes out
    immediately. Only a return to somewhere we just were is muted.

    Worked example from real data — HPQ260918C30 on 2026-08-27 flapped
    Hold/Strong Buy six times in three hours. The first Hold and the first
    Strong Buy are announced; the four repeats after them are not. Six emails
    become two, and nothing new is lost.

    The in-app alert is always recorded regardless; this gates email only.
    """
    window = alert_window_min(conn)
    if window <= 0:
        return False
    cutoff = (datetime.now() - timedelta(minutes=window)).strftime(
        "%Y-%m-%d %H:%M:%S")
    return conn.execute(
        """SELECT 1 FROM alerts
            WHERE symbol = ? AND to_signal = ? AND created_at >= ?
            LIMIT 1""", (symbol, to_signal, cutoff)).fetchone() is not None


def alerts_on(conn, list_key: str) -> bool:
    """Master email switch for one list. On unless explicitly turned off."""
    return get_setting(conn, f"email_on_{list_key}", "1") == "1"


# How a list is told about a transition. The master switch above still decides
# *whether* it is told at all; this decides *when*.
EMAIL_MODES = [
    {"key": "immediate", "label": "Immediate",
     "blurb": "One email per signal change, the moment a refresh finds it."},
    {"key": "daily", "label": "Daily digest",
     "blurb": "No email at the time — the change appears in one digest a day."},
]
EMAIL_MODE_KEYS = [m["key"] for m in EMAIL_MODES]


def email_mode(conn, list_key: str) -> str:
    """
    Delivery mode for one list, defaulting to the behaviour that predates
    this setting, so an existing install keeps mailing exactly as it did.
    """
    mode = get_setting(conn, f"email_mode_{list_key}", "immediate")
    return mode if mode in EMAIL_MODE_KEYS else "immediate"


def email_filter(conn, list_key: str) -> set[str]:
    """Transitions that may email for one list. Defaults to all of them."""
    raw = get_setting(conn, f"email_filter_{list_key}",
                      ",".join(ALL_TRANSITION_KEYS))
    return {k for k in raw.split(",") if k in ALL_TRANSITION_KEYS}


def email_alerts_enabled(conn, symbol: str) -> bool:
    """Per-symbol email preference; defaults to ON when no row exists."""
    row = conn.execute(
        "SELECT email_enabled FROM alert_prefs WHERE symbol = ?",
        (symbol,)).fetchone()
    return True if row is None else bool(row["email_enabled"])


def record_transition(symbol: str, from_signal: str, to_signal: str,
                      price: float, price_source: str = SOURCE_YAHOO) -> None:
    with db() as conn:
        # Checked before this transition is written, so it only sees prior ones.
        repeat = is_repeat(conn, symbol, to_signal)
        conn.execute(
            "INSERT INTO alerts (symbol, from_signal, to_signal, price, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (symbol, from_signal, to_signal, price,
             datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        in_portfolio = conn.execute(
            "SELECT 1 FROM holdings WHERE symbol=? LIMIT 1", (symbol,)).fetchone() is not None
        if not in_portfolio:
            # An underlying enrolled for a contract you hold is where the
            # money is, even though the equity itself is not a holding. Judge
            # it by the portfolio rules, or every option position in the book
            # would quietly be governed by the watch-list ones.
            in_portfolio = any(
                (pp := option_symbol.parse(h["symbol"])) and pp["root"] == symbol
                for h in conn.execute("SELECT symbol FROM holdings"))
        # Held wins over watched: a symbol in both lists is judged by the
        # portfolio rules, because that is where the money is.
        list_key = "portfolio" if in_portfolio else "watchlist"
        key = transition_key(from_signal, to_signal)

        email_ok = email_alerts_enabled(conn, symbol)          # per symbol
        if email_ok:
            email_ok = alerts_on(conn, list_key)               # per list, master
        # A list on the daily digest is silent now and reported this evening.
        # The alert row above is already written, and the digest reads that
        # ledger, so nothing needs queueing here.
        if email_ok:
            email_ok = email_mode(conn, list_key) == "immediate"
        if email_ok:
            email_ok = key in email_filter(conn, list_key)     # per list, filter
        # Legacy: the Alerts tab view filter can additionally gate email when
        # "apply to emails" is on. Left in place so existing setups keep
        # behaving as they did.
        if email_ok and filter_applies_to_email(conn):
            email_ok = key in get_alert_filter(conn)
        # Last: mute an oscillation back to a signal already announced.
        if email_ok and repeat:
            email_ok = False
    # The in-app alert above is always recorded; email is per-symbol opt-out.
    if email_ok:
        send_alert_email(symbol, from_signal, to_signal, price, in_portfolio,
                         price_source)


# ---------------------------------------------------------------- refresh logic
def current_session_date():
    """
    The session the app should have data for.

    Before the open, the newest complete session is the previous trading day;
    during and after it, today. Anything older than this is stale, however
    recently it was fetched.
    """
    now = datetime.now(earnings_report.MARKET_TZ)
    d = now.date()
    if now.time() < dtime(9, 30):
        d -= timedelta(days=1)
    while not earnings_calendar.is_trading_day(d):
        d -= timedelta(days=1)
    return d


def _bar_date(index_value):
    return index_value.date() if hasattr(index_value, "date") else index_value


def session_bars(symbols: list[str]) -> dict:
    """
    Today's OHLCV for a whole list, built from 5-minute bars in one request.

    Yahoo frequently has no **daily** bar for the current session — it is
    absent or NaN until well after the close — so the newest daily bar is
    yesterday's and every "Day %" computed from it is yesterday's move wearing
    today's label. HOOD closed at 124.71 while the app showed 106.99 from the
    previous session, and that stale price then drove the moneyness badge, the
    greeks and the delta exposure on every contract written on it.

    The 5-minute series *is* published, so the session is rebuilt from it.
    Batched, because doing it per symbol would double a 174-symbol refresh;
    this adds one request to the whole pass.
    """
    if not symbols:
        return {}
    want = current_session_date()
    try:
        frames = screener5m.download_5m(
            [option_symbol.to_occ(s) for s in symbols])
    except Exception:
        return {}
    out = {}
    for sym in symbols:
        df = frames.get(option_symbol.to_occ(sym))
        if df is None or df.empty:
            continue
        rows = df[[_bar_date(t) == want for t in df.index]]
        if rows.empty:
            continue
        try:
            out[sym] = {
                "Open": float(rows["Open"].iloc[0]),
                "High": float(rows["High"].max()),
                "Low": float(rows["Low"].min()),
                "Close": float(rows["Close"].iloc[-1]),
                "Volume": float(rows["Volume"].sum()),
                "date": want,
            }
        except Exception:
            continue
    return out


def _append_session(df, bar):
    """Put a synthesized session bar on the end of a daily frame."""
    if df is None or df.empty or not bar:
        return df
    if _bar_date(df.index[-1]) >= bar["date"]:
        return df
    import pandas as pd
    stamp = pd.Timestamp(bar["date"])
    if getattr(df.index, "tz", None) is not None:
        stamp = stamp.tz_localize(df.index.tz)
    attrs = dict(df.attrs)
    df = df.copy()
    df.loc[stamp] = {k: bar[k] for k in ("Open", "High", "Low", "Close", "Volume")}
    df = df.sort_index()
    df.attrs.update(attrs)
    df.attrs["session_filled"] = True
    return df


def fetch_daily_bars(symbol: str, timeframe: str = "1d", session_bar=None):
    """
    Daily OHLCV for any symbol, from Yahoo where possible.

    `timeframe` is one of market_data.TIMEFRAMES (5m/15m/30m/1h/4h/1d); the
    history window follows Yahoo's per-interval cap automatically. Everything
    outside the chart uses the 1d default, so watch list, portfolio, alerts and
    screeners remain daily-signal products.

    Coinbase lists roughly 400 USD pairs and Yahoo carries most but not all of
    them — the newer listings tend to be missing. For crypto symbols Yahoo
    can't serve, fall back to Coinbase's own candles at the same timeframe,
    which return ~350 bars: plenty for the WTA engine's ~65-bar warm-up. The
    frame is shaped identically, and `df.attrs["bar_source"]` records where it
    came from so callers can label the row honestly.
    """
    tf = market_data.TIMEFRAMES.get(timeframe,
                                    market_data.TIMEFRAMES[market_data.DEFAULT_TIMEFRAME])
    try:
        # Yahoo only answers to the padded OCC form for contracts.
        tk = yf.Ticker(option_symbol.to_occ(symbol))
        df = tk.history(period=tf["period"], interval=tf["yf"], auto_adjust=False)
        if df is None or df.empty:
            raise ValueError(f"no price data returned for {symbol}")
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
        if df.empty:
            raise ValueError(f"no price data returned for {symbol}")
        df.attrs["bar_source"] = "Yahoo"
        if timeframe == "1d":
            # Only when the daily series is actually behind. `session_bar` is
            # supplied by refresh_all's batched pass; a one-off refresh falls
            # back to fetching this symbol's own intraday bars.
            if _bar_date(df.index[-1]) < current_session_date():
                bar = session_bar or session_bars([symbol]).get(symbol)
                df = _append_session(df, bar)
        return df
    except Exception:
        if is_crypto(symbol):
            return market_data.coinbase_bars(symbol, timeframe)
        raise


def lookup_meta(symbol: str) -> tuple[str, str, int]:
    """
    Best-effort (name, asset_class, verified) for a symbol.

    Yahoo's own `quoteType` is the authority on what a symbol is (EQUITY / ETF /
    MUTUALFUND / FUTURE / CURRENCY / CRYPTOCURRENCY / INDEX / OPTION). If the
    lookup fails we still classify from the symbol's shape and mark the row
    unverified so the background pass retries it later.
    """
    try:
        info = yf.Ticker(option_symbol.to_occ(symbol)).info
        name = option_symbol.tidy_name(
            info.get("shortName") or info.get("longName") or "")
        quote_type = info.get("quoteType")
    except Exception:
        name, quote_type = "", None

    # Coinbase is the authority on the coins it lists, and Yahoo occasionally
    # names a different token with the same ticker.
    if is_crypto(symbol):
        coin = market_data.coinbase_currency_name(symbol)
        if coin:
            name = coin
        return name, "crypto", 1 if (coin or quote_type) else 0

    return name, classify(symbol, quote_type), 1 if quote_type else 0


def lookup_name(symbol: str) -> str:
    return lookup_meta(symbol)[0]


class NoContractSignal(Exception):
    """Not an error: a deliberate refusal to signal an option contract."""


def refresh_symbol(symbol: str, quote: dict | None = None,
                   quote_prefetched: bool = False,
                   session_bar: dict | None = None) -> dict:
    """
    Fetch data, compute signal, persist, and record any transition.

    Daily history always comes from Yahoo. If a real-time quote (IBKR/Schwab)
    is available, today's bar is updated with it BEFORE the signal is
    computed, and the row is labeled with that source. Otherwise the row is
    honestly labeled as Yahoo delayed data.
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # An expired contract has no future price to compute anything from. Left
    # in the loop it keeps drawing quotes and, worse, keeps producing signal
    # transitions off a dead series — noise about a position that can no
    # longer move. It stays in the book (how it closed is real P&L and only
    # you know it), but it stops being treated as live.
    exp = option_expiry.status(symbol)
    if exp and exp["expired"]:
        with db() as conn:
            conn.execute(
                """INSERT INTO signal_state (symbol, signal, error, updated_at)
                   VALUES (?, NULL, ?, ?)
                   ON CONFLICT(symbol) DO UPDATE SET
                     signal=NULL, trend=NULL, st_trend=NULL, signal_since=NULL,
                     confidence=NULL, error=excluded.error,
                     updated_at=excluded.updated_at""",
                (symbol, f"expired {exp['expiry']}", now))
        return {"symbol": symbol, "signal": None, "expired": True}

    if quote is None and not quote_prefetched:
        quote = get_realtime_quotes([symbol]).get(symbol)
    try:
        bars = fetch_daily_bars(symbol, session_bar=session_bar)
        # A Coinbase-sourced frame is real data but end-of-day, so it is
        # labelled delayed unless a live spot arrives below.
        price_source = (SOURCE_COINBASE_BARS
                        if bars.attrs.get("bar_source") == "Coinbase"
                        else SOURCE_YAHOO)
        quote_time = None
        if quote is not None:
            # Patch today's bar with the live quote so the signal itself is
            # computed on real-time data. Only today's bar is ever touched —
            # a stale quote must never rewrite a completed historical bar.
            last_bar_date = bars.index[-1]
            last_bar_date = last_bar_date.date() if hasattr(last_bar_date, "date") \
                else last_bar_date
            if last_bar_date == datetime.now().date():
                p = quote["price"]
                bars.iloc[-1, bars.columns.get_loc("Close")] = p
                bars.iloc[-1, bars.columns.get_loc("High")] = max(
                    bars.iloc[-1]["High"], p)
                bars.iloc[-1, bars.columns.get_loc("Low")] = min(
                    bars.iloc[-1]["Low"], p)
                price_source = quote["source"]
                quote_time = quote["time"]
        # Free indicators over the same bars — the live quote (if any) is
        # already patched in above, so these describe the same price the
        # signal was computed on.
        ind = snapshot(bars)
    except Exception as exc:
        with db() as conn:
            conn.execute(
                "INSERT INTO signal_state (symbol, error, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(symbol) DO UPDATE SET error=excluded.error, "
                "updated_at=excluded.updated_at",
                (symbol, str(exc), now),
            )
        return {"symbol": symbol, "error": str(exc)}

    try:
        if option_symbol.is_option(symbol):
            # The engine is a daily-bar trend engine and an option series is
            # too short, thin and gappy to trend. It declines on 56% of these
            # outright; the 44% it does answer are the dangerous ones, because
            # a pill computed from a wide spread renders identically to a real
            # one. HPQ260918C30 flipped six times in three hours that way.
            # The price and day change below are real and are kept; only the
            # judgement is withheld, and the row shows the underlying's.
            raise NoContractSignal(
                f"signal comes from {option_symbol.parse(symbol)['root']}")
        result = analyze_symbol(symbol, bars)
        conf = confidence(result.signal, confirmations(ind))
    except Exception as exc:
        # Real price data, too little of it for the WTA engine — option
        # contracts especially. Keep the price and day change (they are real)
        # and record that there is no signal, rather than discarding a good
        # row as an error.
        note = str(exc).removeprefix(f"{symbol}: ")
        with db() as conn:
            conn.execute(
                """INSERT INTO signal_state
                     (symbol, signal, price, prev_close, day_change_pct,
                      price_source, quote_time, error, updated_at)
                   VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(symbol) DO UPDATE SET
                     signal=NULL, trend=NULL, st_trend=NULL,
                     price=excluded.price, prev_close=excluded.prev_close,
                     day_change_pct=excluded.day_change_pct,
                     signal_since=NULL, price_at_signal=NULL, change_pct=NULL,
                     rsi=NULL, adx=NULL, confidence=NULL,
                     price_source=excluded.price_source,
                     quote_time=excluded.quote_time, error=excluded.error,
                     updated_at=excluded.updated_at""",
                (symbol, ind.get("close"), ind.get("prev_close"),
                 ind.get("day_change_pct"), price_source, quote_time, note, now),
            )
        return {"symbol": symbol, "signal": None, "note": note}

    # How near the two adaptive lines are to crossing, relative to how wide
    # this symbol's gap normally runs. Cheap, always on: the digest needs it
    # and the frame is already in hand.
    flip_ratio = None
    try:
        gap = (result.history["line1"] - result.history["line2"]).abs()
        med = float(gap.tail(120).median())
        if med > 0:
            flip_ratio = float(gap.iloc[-1]) / med
    except Exception:
        pass

    with db() as conn:
        prev = conn.execute(
            "SELECT signal FROM signal_state WHERE symbol = ?", (symbol,)
        ).fetchone()
        want_tr = feature_on(conn, "feature_track_record")

    tr_n = tr_win = tr_avg = tr_bars = tr_json = None
    if want_tr:
        try:
            rec = track_record.analyze(result.history)
            tr_json = json.dumps(rec)
            cur = rec.get("record")
            if cur:
                tr_n = cur["n"]
                tr_win = cur["win_rate"]
                tr_avg = cur["avg_return"]
                tr_bars = cur["avg_bars"]
        except Exception:
            pass

    with db() as conn:
        conn.execute(
            """INSERT INTO signal_state
                 (symbol, signal, trend, st_trend, price, bar_date, signal_since,
                  price_at_signal, change_pct, price_source, quote_time,
                  day_change_pct, prev_close, rsi, adx, confidence,
                  flip_ratio, tr_n, tr_win_rate, tr_avg_return, tr_avg_bars,
                  tr_json, error, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                       ?, ?, ?, ?, ?, ?, NULL, ?)
               ON CONFLICT(symbol) DO UPDATE SET
                 signal=excluded.signal, trend=excluded.trend,
                 st_trend=excluded.st_trend, price=excluded.price,
                 bar_date=excluded.bar_date, signal_since=excluded.signal_since,
                 price_at_signal=excluded.price_at_signal,
                 change_pct=excluded.change_pct,
                 price_source=excluded.price_source,
                 quote_time=excluded.quote_time,
                 day_change_pct=excluded.day_change_pct,
                 prev_close=excluded.prev_close, rsi=excluded.rsi,
                 adx=excluded.adx, confidence=excluded.confidence, error=NULL,
                 flip_ratio=excluded.flip_ratio, tr_n=excluded.tr_n,
                 tr_win_rate=excluded.tr_win_rate,
                 tr_avg_return=excluded.tr_avg_return,
                 tr_avg_bars=excluded.tr_avg_bars, tr_json=excluded.tr_json,
                 updated_at=excluded.updated_at""",
            (symbol, result.signal, result.trend, result.st_trend, result.price,
             str(result.bar_date), str(result.signal_since),
             result.price_at_signal, result.change_since_signal_pct,
             price_source, quote_time, ind.get("day_change_pct"),
             ind.get("prev_close"), ind.get("rsi"), ind.get("adx"),
             conf.get("confidence"), flip_ratio, tr_n, tr_win, tr_avg,
             tr_bars, tr_json, now),
        )

    if prev and prev["signal"] and prev["signal"] != result.signal:
        record_transition(symbol, prev["signal"], result.signal, result.price,
                          price_source)
        if position_alerts.exit_transition(prev["signal"], result.signal):
            try:
                status = fire_exit_alert(symbol, prev["signal"], result.signal)
                if status not in ("off", "not held"):
                    print(f"[exit] {symbol}: {status}")
            except Exception:
                print("[exit] failed:" + chr(10) + traceback.format_exc())

    return {"symbol": symbol, "signal": result.signal}


def refresh_all() -> list[dict]:
    with db() as conn:
        # Before the sweep, not after: a contract added since the last run
        # should have its underlying priced in the same pass, not the next.
        added, removed = sync_option_underlyings(conn)
        if added or removed:
            print(f"[underlyings] +{added} -{removed}")
        symbols = tracked_symbols(conn)
    # One batch quote request for all symbols (a single IBKR connection)
    # instead of connecting per symbol.
    quotes = get_realtime_quotes(symbols)
    # One batched intraday request for the whole universe. Yahoo's batch
    # endpoint will not serve option contracts, so those come back empty and
    # simply keep their own daily bars — the underlyings, which drive every
    # option row's signal and greeks, are what this is for.
    try:
        sessions = session_bars(symbols)
        if sessions:
            print(f"[session] filled today's bar for {len(sessions)} symbol(s)")
    except Exception:
        sessions = {}
    return [refresh_symbol(s, quote=quotes.get(s), quote_prefetched=True,
                           session_bar=sessions.get(s))
            for s in symbols]


def tracked_options(conn) -> list[str]:
    return [s for s in tracked_symbols(conn) if option_symbol.is_option(s)]


def expired_options(conn) -> list[dict]:
    """Contracts past expiry that are still in the watch list or portfolio."""
    out = [option_expiry.status(s) for s in tracked_options(conn)]
    return sorted((o for o in out if o and o["expired"]),
                  key=lambda o: o["dte"])


def send_expiry_alerts(force: bool = False) -> str:
    """
    Fire the T-10/T-5/T-2/expiry-morning ladder, once per contract per rung.

    Unlike the signal alerts there is nothing probabilistic to mute here: a
    rung is reached exactly once, the dedupe is a primary key, and a contract
    that jumps a rung over a weekend still gets its warning (see
    option_expiry.rung). `force` re-sends today's ladder ignoring the dedupe,
    for the Send-one-now button.
    """
    with db() as conn:
        if not force and get_setting(conn, "expiry_alerts_on", "1") != "1":
            return "off"
        opts = tracked_options(conn)
        if not opts:
            return "no options tracked"
        already = {(r["symbol"], r["rung"]) for r in
                   conn.execute("SELECT symbol, rung FROM expiry_alerts")}

    # Only contracts near the money window need a quote — a handful, not one
    # per contract held.
    roots = sorted(option_expiry.roots_needing_price(opts))
    prices = {}
    if roots:
        try:
            prices = {k: v["price"] for k, v in
                      get_realtime_quotes(roots).items() if v.get("price")}
        except Exception:
            pass
        # The live feed is only there when IBKR is connected, and without a
        # price the out-of-the-money flag silently disappears — the one thing
        # the 5-day rung exists to tell you. A delayed close still answers
        # "which side of the strike is this on" perfectly well, so fall back
        # to it rather than send a warning with the warning missing.
        for root in roots:
            if root in prices:
                continue
            try:
                bars = fetch_daily_bars(root)
                prices[root] = float(bars["Close"].iloc[-1])
            except Exception:
                pass

    due = option_expiry.sweep(opts, prices)
    fresh = due if force else [r for r in due
                               if (r["symbol"], r["rung"]) not in already]
    if not fresh:
        return "nothing due"

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db() as conn:
        for r in fresh:
            conn.execute(
                "INSERT INTO expiry_alerts (symbol, rung, dte, moneyness, "
                "created_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(symbol, rung) DO UPDATE SET dte=excluded.dte, "
                "moneyness=excluded.moneyness, created_at=excluded.created_at",
                (r["symbol"], r["rung"], r["dte"], r["moneyness"], stamp))
        stale = expired_options(conn)
        cfg = email_settings(conn)

    if not (cfg["email_address"] and cfg["email_password"]):
        return f"logged {len(fresh)} (no email configured)"
    subject, html = option_expiry.build(
        fresh, stale, datetime.now().strftime("%A %d %B %Y, %H:%M"))
    err = _send_mail(cfg, subject, html, subtype="html")
    return f"failed: {err}" if err else f"sent {len(fresh)}"


def positions_under(conn, symbol: str) -> list[dict]:
    """
    Every holding a symbol's signal speaks for: the symbol itself, plus any
    option contract written on it.

    One flip therefore produces one alert covering twelve contracts, rather
    than twelve alerts — which is the difference between a risk warning and an
    inbox full of the same news.
    """
    rows = conn.execute(
        """SELECT h.symbol, h.shares, h.purchase_price, h.multiplier, s.price
             FROM holdings h
        LEFT JOIN signal_state s ON s.symbol = h.symbol""").fetchall()
    out = []
    for r in rows:
        p = option_symbol.parse(r["symbol"])
        root = p["root"] if p else r["symbol"]
        if root != symbol:
            continue
        cost = position_cost(r)
        value = position_value(r, r["price"])
        out.append({
            "symbol": r["symbol"], "shares": r["shares"],
            "cost": cost, "value": value,
            "gain": (value - cost) if value is not None else None,
            "gain_pct": ((value - cost) / cost * 100.0)
                        if value is not None and cost else None,
            "dte": option_symbol.days_to_expiry(r["symbol"]) if p else None,
        })
    return out


def fire_exit_alert(symbol: str, from_signal: str, to_signal: str) -> str:
    """
    A held symbol left the buy family. Say what it costs you, not just that
    it happened.

    Fired straight from record_transition, so it lands at the same moment as
    the signal alert rather than waiting for a sweep. Opportunity can wait for
    the morning digest; risk cannot.
    """
    with db() as conn:
        if get_setting(conn, "position_alerts_on", "1") != "1":
            return "off"
        rows = positions_under(conn, symbol)
        if not rows:
            return "not held"
        gain = sum(r["gain"] or 0 for r in rows)
        conn.execute(
            "INSERT INTO position_alerts (symbol, kind, detail, positions, "
            "gain, created_at) VALUES (?, 'exit', ?, ?, ?, ?)",
            (symbol, f"{from_signal} -> {to_signal}", len(rows), gain,
             datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        cfg = email_settings(conn)

    if not (cfg["email_address"] and cfg["email_password"]):
        return f"logged {len(rows)} (no email configured)"
    subject, html = position_alerts.build(
        symbol, from_signal, to_signal, rows,
        datetime.now().strftime("%A %d %B %Y, %H:%M"))
    err = _send_mail(cfg, subject, html, subtype="html")
    return f"failed: {err}" if err else f"sent ({len(rows)} positions)"


def sweep_short_contracts() -> str:
    """
    Flag contracts that cannot survive to their own exit signal.

    The exit rule above waits for a sell transition. Across this book's
    underlyings the median buy-family episode runs ~19 bars — about 27
    calendar days — and most contracts held have fewer days than that. For
    those, the exit alert is structurally unable to arrive in time, and saying
    so once is more use than a warning that never comes.

    Once per contract, deduped through the same table as the exit alerts.
    """
    with db() as conn:
        if get_setting(conn, "position_alerts_on", "1") != "1":
            return "off"
        held = [r["symbol"] for r in conn.execute(
            "SELECT DISTINCT symbol FROM holdings")]
        already = {r["symbol"] for r in conn.execute(
            "SELECT symbol FROM position_alerts WHERE kind='short'")}
        # Not tr_n/tr_avg_bars: those describe whatever signal the symbol
        # carries right now, so a symbol sitting on HOLD reports nothing about
        # how its buy signals behave. The per-signal breakdown in tr_json has
        # the number this needs.
        rate = risk_free_rate(conn)
        spots = {r["symbol"]: r["price"] for r in conn.execute(
            "SELECT symbol, price FROM signal_state WHERE price IS NOT NULL")}
        lots = conn.execute(
            "SELECT symbol, shares, multiplier FROM holdings").fetchall()
        theta_by_symbol: dict[str, float] = {}
        if feature_on(conn, "feature_greeks"):
            for lot in lots:
                p = option_symbol.parse(lot["symbol"])
                if not p:
                    continue
                g = option_greeks(conn, lot["symbol"],
                                  spots.get(p["root"]), rate)
                pos = greeks.position(g, lot["shares"], multiplier_for(lot)) \
                    if g else None
                if pos:
                    theta_by_symbol[lot["symbol"]] = (
                        theta_by_symbol.get(lot["symbol"], 0.0)
                        + pos["theta_day"])

        records = {}
        for r in conn.execute(
                "SELECT symbol, tr_json FROM signal_state "
                "WHERE tr_json IS NOT NULL"):
            try:
                by = json.loads(r["tr_json"]).get("by_signal")
            except (ValueError, TypeError):
                continue
            rec = position_alerts.buy_family_record(by)
            if rec:
                records[r["symbol"]] = rec

    flagged = []
    for sym in held:
        if sym in already:
            continue
        p = option_symbol.parse(sym)
        rec = records.get(p["root"]) if p else None
        hit = position_alerts.too_short_to_wait(sym, rec)
        if hit:
            # What the wait actually costs, where the greeks can say. "Cannot
            # wait 27 days" is true; "cannot wait 27 days, and waiting runs
            # $26.94 a day" is the version you can act on.
            hit["theta_day"] = theta_by_symbol.get(sym)
            flagged.append(hit)
    if not flagged:
        return "nothing to flag"

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db() as conn:
        conn.executemany(
            "INSERT INTO position_alerts (symbol, kind, detail, created_at) "
            "VALUES (?, 'short', ?, ?)",
            [(f["symbol"],
              f"{f['dte']}d left vs ~{f['needs_days']}d for a typical "
              f"{f['root']} signal to run"
              + (f", decay ~{f['theta_day']:.2f}/day"
                 if f.get("theta_day") else "")
              + ("" if f["measured"] else " (population median — too little "
                                          "history on this symbol)"),
              now) for f in flagged])
    return f"flagged {len(flagged)}"


def risk_free_rate(conn) -> float:
    """
    Rate used for the greeks, as a decimal.

    Short-dated equity options barely notice it — moving it from 0% to 8%
    shifts a 30-day at-the-money delta by about a thousandth — so this is a
    setting with a sane default rather than another feed to keep alive.
    """
    try:
        v = float(get_setting(conn, "risk_free_rate",
                              str(greeks.DEFAULT_RATE * 100))) / 100.0
        return v if 0 <= v < 1 else greeks.DEFAULT_RATE
    except (TypeError, ValueError):
        return greeks.DEFAULT_RATE


def refresh_option_ivs(force: bool = False) -> str:
    """
    Pull implied volatility for every tracked contract. Once a day.

    IV is the slow input and spot is the fast one, so they are fetched on
    different clocks: this walks 81-odd chains and stores the IV, and the
    greeks themselves are recomputed from the live underlying price on every
    refresh at no network cost. Fetching whole chains every fifteen minutes to
    chase a number that moves slowly would be the wrong trade.

    One request per (underlying, expiry), not per contract — 127 contracts
    here collapse to about 81 chains, and the AAPL September expiry answers
    for thirteen of them at once.
    """
    with db() as conn:
        if not force and not feature_on(conn, "feature_greeks"):
            return "off"
        syms = [s for s in tracked_symbols(conn) if option_symbol.is_option(s)]
    if not syms:
        return "no contracts tracked"

    pairs: dict[tuple, list[str]] = {}
    for s in syms:
        p = option_symbol.parse(s)
        if p and (option_symbol.days_to_expiry(s) or -1) >= 0:
            pairs.setdefault((p["root"], p["expiry"]), []).append(s)

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    found = missing = failed = 0
    for (root, expiry), members in pairs.items():
        try:
            ivs = market_data.chain_ivs(root, expiry)
        except Exception:
            failed += len(members)
            continue
        writes = []
        for s in members:
            iv = ivs.get(s)
            if iv:
                writes.append((s, iv, expiry, root, now))
            else:
                # A contract nobody has quoted. Recorded as absent rather than
                # guessed at — an invented IV would produce a confident greek.
                missing += 1
        if writes:
            with db() as conn:
                conn.executemany(
                    """INSERT INTO option_iv (symbol, iv, expiry, root,
                                              fetched_at)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(symbol) DO UPDATE SET
                         iv=excluded.iv, fetched_at=excluded.fetched_at""",
                    writes)
            found += len(writes)

    msg = f"{found} priced across {len(pairs)} chain(s)"
    if missing:
        msg += f", {missing} unquoted"
    if failed:
        msg += f", {failed} chain lookups failed"
    return msg


def option_greeks(conn, symbol: str, spot: float | None,
                  rate: float | None = None) -> dict | None:
    """
    Greeks for one contract from the live underlying price and the stored IV.

    Returns None rather than a guess when the contract has no IV on file:
    every other number on the row is measured, and a delta invented from a
    default volatility would look exactly like one that was not.
    """
    p = option_symbol.parse(symbol)
    if p is None or not spot:
        return None
    row = conn.execute("SELECT iv, fetched_at FROM option_iv WHERE symbol=?",
                       (symbol,)).fetchone()
    if not row:
        return None
    t = greeks.years_to_expiry(option_symbol.days_to_expiry(symbol))
    g = greeks.compute(spot, p["strike"], t, row["iv"], p["cp"] == "C",
                       rate if rate is not None else greeks.DEFAULT_RATE)
    if g:
        g["iv"] = row["iv"]
        g["iv_at"] = row["fetched_at"]
    return g


def outcome_reference(symbol: str) -> str:
    """
    Which series an alert is measured on.

    An option contract is measured on its underlying: the contract's own
    series is too thin to measure anything on, which is why the app stopped
    signalling contracts at all. Historical option alerts predate that change,
    and measuring them on the underlying is the only honest reading of them.
    """
    p = option_symbol.parse(symbol)
    return p["root"] if p else symbol


def stamp_alert_outcomes(limit_days: int = 400) -> str:
    """
    Fill in the forward return of every alert whose horizons have matured.

    Runs once a day. Each (alert, horizon) is written once and never rewritten
    — an outcome is a fact about a past bar, so a later run has nothing to
    correct, only gaps to fill as more horizons mature.

    One batch of bars per reference symbol, not per alert: a symbol with
    twenty alerts is fetched once.
    """
    horizon_max = max(alert_outcomes.HORIZONS)
    with db() as conn:
        rows = conn.execute(
            """SELECT a.id, a.symbol, a.to_signal, a.created_at,
                      COUNT(o.horizon) AS done
                 FROM alerts a
            LEFT JOIN alert_outcomes o ON o.alert_id = a.id
                WHERE a.created_at >= date('now', ?)
             GROUP BY a.id
               HAVING done < ?
             ORDER BY a.created_at""",
            (f"-{limit_days} day", len(alert_outcomes.HORIZONS))).fetchall()
    if not rows:
        return "nothing to stamp"

    by_ref: dict[str, list] = {}
    for r in rows:
        by_ref.setdefault(outcome_reference(r["symbol"]), []).append(r)

    stamped = skipped = 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for ref, alerts_for in by_ref.items():
        try:
            bars = fetch_daily_bars(ref)
        except Exception:
            skipped += len(alerts_for)
            continue
        writes = []
        for a in alerts_for:
            for m in alert_outcomes.measure(bars, a["created_at"],
                                            a["to_signal"]):
                writes.append((a["id"], m["horizon"], ref, m["entry_date"],
                               m["entry_price"], m["exit_date"],
                               m["exit_price"], m["return_pct"],
                               m["signed_return_pct"], m["correct"], now))
        if writes:
            with db() as conn:
                conn.executemany(
                    """INSERT INTO alert_outcomes
                         (alert_id, horizon, ref_symbol, entry_date,
                          entry_price, exit_date, exit_price, return_pct,
                          signed_return_pct, correct, stamped_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(alert_id, horizon) DO NOTHING""", writes)
            stamped += len(writes)
    msg = f"stamped {stamped} outcome(s) across {len(by_ref)} symbol(s)"
    return msg + (f", {skipped} unpriced" if skipped else "")


def alert_payoffs(conn) -> list[dict]:
    """Measured payoff per transition per horizon, for the Alerts tab."""
    rows = conn.execute(
        """SELECT a.from_signal, a.to_signal, o.horizon, o.correct,
                  o.signed_return_pct, o.ref_symbol, o.entry_date
             FROM alert_outcomes o
             JOIN alerts a ON a.id = o.alert_id""").fetchall()
    return alert_outcomes.summarise([
        {"transition": transition_key(r["from_signal"], r["to_signal"]),
         "horizon": r["horizon"], "correct": r["correct"],
         "signed_return_pct": r["signed_return_pct"],
         "ref_symbol": r["ref_symbol"], "entry_date": r["entry_date"]}
        for r in rows])


def earnings_report_scope(conn) -> tuple[set[str], str]:
    """S&P 500 plus everything tracked — the names you would recognise."""
    try:
        sp = {s.upper() for s in universe.sp500()}
    except Exception:
        sp = set()
    mine = {r["symbol"].upper() for r in conn.execute(
        "SELECT symbol FROM watchlist UNION SELECT symbol FROM holdings")}
    return sp | mine, f"S&P 500 ({len(sp)}) + tracked ({len(mine)})"


def build_brief(conn) -> dict:
    """
    The "what changed / what to do" card — exits, entries, flips, earnings.

    Lives here rather than inside the dashboard route because the morning
    report mails the same card, and two copies of this would drift: the email
    would quietly stop matching the screen it is supposed to summarise.
    """
    flip_gaps = {r["symbol"]: r["flip_ratio"] for r in conn.execute(
        "SELECT symbol, flip_ratio FROM signal_state "
        "WHERE flip_ratio IS NOT NULL")}
    badges = {}
    if feature_on(conn, "feature_earnings"):
        for r in conn.execute(
            "SELECT symbol, asset_class FROM watchlist "
            "UNION SELECT symbol, asset_class FROM holdings"):
            cls = r["asset_class"] or classify(r["symbol"])
            # Cache-only: neither the dashboard nor the mailer waits on Yahoo.
            b = earnings.badge(earnings.merged(r["symbol"], cls,
                                               allow_fetch=False))
            if b:
                badges[r["symbol"]] = b
    return digest.build(conn, flip_gaps, badges)


def morning_report_on(conn) -> bool:
    """
    Whether the morning report sends.

    Explicitly on, or implied by a list set to Daily: that mode suppresses
    the instant emails, so without the report that list would say nothing at
    all. The implication is what stops a silent setup.
    """
    if get_setting(conn, "daily_digest_on", "0") == "1":
        return True
    return any(email_mode(conn, k) == "daily" and alerts_on(conn, k)
               for k in ALERT_LIST_KEYS)


def send_daily_digest(force: bool = False) -> str:
    """
    Mail the Dashboard's "what changed / what to do" card.

    Mirrors send_earnings_report: returns a short status, and a forced send
    still stamps the day so the scheduled one does not follow an hour later.
    """
    with db() as conn:
        if not force and not morning_report_on(conn):
            return "off"
        send_time = get_setting(conn, "daily_digest_time",
                                daily_digest.DEFAULT_TIME)
        last = get_setting(conn, "daily_digest_last", "")
        if not force and not daily_digest.is_due(send_time, last):
            return "not due"
        brief = build_brief(conn)

    now = daily_digest.market_now()
    stamp = now.strftime("%Y-%m-%d")

    if not brief.get("total"):
        # A quiet day is still a day handled — do not retry every 15 minutes.
        with db() as conn:
            set_setting(conn, "daily_digest_last", stamp)
        return "nothing to report"

    subject, html = daily_digest.build(brief, now)
    with db() as conn:
        cfg = email_settings(conn)
    if not cfg["email_address"] or not cfg["email_password"]:
        return "email not configured"
    error = _send_mail(cfg, subject, html, "html")
    if error:
        return f"failed: {error}"
    with db() as conn:
        set_setting(conn, "daily_digest_last", stamp)
    return f"sent {brief['total']} item(s)"


def send_earnings_report(force: bool = False) -> str:
    """
    Mail the T-2/T-1/T-0 sweep. Returns a short status for the UI and log.

    `force` skips the schedule check so Settings can send one on demand, but
    it still stamps the day — a manual send counts as the day's report rather
    than producing a duplicate an hour later.
    """
    with db() as conn:
        if not force and get_setting(conn, "earnings_report_on", "0") != "1":
            return "off"
        send_time = get_setting(conn, "earnings_report_time",
                                earnings_report.DEFAULT_TIME)
        last = get_setting(conn, "earnings_report_last", "")
        if not force and not earnings_report.is_due(send_time, last):
            return "not due"
        scope, scope_label = earnings_report_scope(conn)

    cal = earnings_calendar.calendar()
    rows = earnings_report.sweep(cal, scope)
    now = earnings_report.market_now()
    stamp = now.strftime("%Y-%m-%d")

    if not rows:
        # Nothing due is still a day handled — do not retry every 15 minutes.
        with db() as conn:
            set_setting(conn, "earnings_report_last", stamp)
        return "nothing due"

    subject, html = earnings_report.build(
        rows, scope_label, earnings_calendar.WHEN_TEXT, now)
    with db() as conn:
        cfg = email_settings(conn)
    if not cfg["email_address"] or not cfg["email_password"]:
        return "no email configured"
    err = _send_mail(cfg, subject, html, subtype="html")
    if err:
        return f"failed: {err}"
    with db() as conn:
        set_setting(conn, "earnings_report_last", stamp)
    return f"sent {len(rows)}"


def background_refresher() -> None:
    while True:
        time.sleep(REFRESH_MINUTES * 60)
        try:
            refresh_all()
            market_data.warm_cache()
        except Exception:
            print(f"[refresh] background refresh failed:\n{traceback.format_exc()}")
        try:
            # Once a day: horizons mature on bar closes, so there is nothing
            # new to learn between refreshes.
            with db() as conn:
                last = get_setting(conn, "alert_outcomes_last", "")
            today = datetime.now().strftime("%Y-%m-%d")
            if last != today:
                print(f"[outcomes] {stamp_alert_outcomes()}")
                try:
                    status = refresh_option_ivs()
                    if status != "off":
                        print(f"[greeks] {status}")
                except Exception:
                    print("[greeks] failed:" + chr(10) + traceback.format_exc())
                print(f"[short contracts] {sweep_short_contracts()}")
                with db() as conn:
                    set_setting(conn, "alert_outcomes_last", today)
        except Exception:
            print("[outcomes] failed:" + chr(10) + traceback.format_exc())
        try:
            status = send_expiry_alerts()
            if status not in ("off", "nothing due", "no options tracked"):
                print(f"[expiry] {status}")
        except Exception:
            print(f"[expiry] failed:" + chr(10) + traceback.format_exc())
        try:
            # Fires on the first tick at or after the send time, so it lands
            # within REFRESH_MINUTES of it rather than to the second.
            status = send_earnings_report()
            if status not in ("off", "not due"):
                print(f"[earnings report] {status}")
        except Exception:
            print(f"[earnings report] failed:\n{traceback.format_exc()}")
        try:
            # Same cadence rule as the earnings report: the first tick at or
            # after the send time carries it.
            status = send_daily_digest()
            if status not in ("off", "not due"):
                print(f"[daily digest] {status}")
        except Exception:
            print(f"[daily digest] failed:\n{traceback.format_exc()}")


def cleanup_signal_state(symbol: str, reason: str = "removed") -> None:
    """
    Retire a symbol that nothing references any more — do not erase it.

    This used to DELETE the signal_state row. That quietly destroyed evidence:
    remove the losers from a list and every measurement computed over what is
    left ratchets upward, not because anything performed better but because
    the failures are no longer in the sample. HIT_RATE.pdf already shows these
    samples are hard to tell from chance; pruning them makes the number an
    artefact of housekeeping.

    So the row stays and the symbol is recorded in `retired` with the price
    and signal it carried when it went. Cleaning the display is fine; cleaning
    the evidence is not.
    """
    with db() as conn:
        if symbol_still_tracked(conn, symbol):
            return
        last = conn.execute(
            "SELECT price, signal FROM signal_state WHERE symbol = ?",
            (symbol,)).fetchone()
        conn.execute(
            """INSERT INTO retired (symbol, retired_at, reason, last_price,
                                    last_signal)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(symbol) DO UPDATE SET
                 retired_at=excluded.retired_at, reason=excluded.reason,
                 last_price=excluded.last_price,
                 last_signal=excluded.last_signal""",
            (symbol, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), reason,
             (last or {})["price"] if last else None,
             (last or {})["signal"] if last else None))


def retired_symbols(conn) -> list[dict]:
    """
    What has been removed, newest first.

    Anything tracked again is filtered out here rather than deleted from the
    table, so re-adding a symbol shows up immediately however it was added.
    """
    rows = conn.execute(
        """SELECT r.symbol, r.retired_at, r.reason, r.last_price,
                  r.last_signal, s.signal_since, s.tr_n, s.tr_win_rate
             FROM retired r
        LEFT JOIN signal_state s ON s.symbol = r.symbol
         ORDER BY r.retired_at DESC""").fetchall()
    live = {r["symbol"] for r in conn.execute(
        "SELECT symbol FROM watchlist UNION SELECT symbol FROM holdings")}
    return [dict(r) for r in rows if r["symbol"] not in live]


def unread_count() -> int:
    with db() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS n FROM alerts WHERE read = 0").fetchone()["n"]


# The seven shipped looks. `swatch` is the two colors the picker previews with.
THEMES = [
    {"key": "professional", "label": "Financial Professional",
     "blurb": "Navy, slate and gold — Bloomberg terminal meets modern SaaS.",
     "swatch": ["#12213a", "#c9a227"]},
    {"key": "modern", "label": "Modern Tech",
     "blurb": "Charcoal with teal and cyan — sleek and futuristic.",
     "swatch": ["#111b24", "#22d3ee"]},
    {"key": "classic", "label": "Classic",
     "blurb": "The original member-area look: black headers, tan tabs, glossy orbs.",
     "swatch": ["#1c1c1c", "#58b515"]},
    {"key": "terminal", "label": "Dark Trader",
     "blurb": "Black and graphite with neon signals, monospace numerals.",
     "swatch": ["#080b10", "#00e676"]},
    {"key": "minimal", "label": "Minimal White",
     "blurb": "White, soft gray and muted blue — maximum clarity.",
     "swatch": ["#ffffff", "#5b7fa6"]},
    {"key": "slate", "label": "Slate",
     "blurb": "Professional light/dark with filled signal pills.",
     "swatch": ["#f1f5f9", "#2563eb"]},
    {"key": "aurora", "label": "Aurora Glass",
     "blurb": "Vibrant glassmorphism with gradient accents.",
     "swatch": ["#8b5cf6", "#ec4899"]},
]
THEME_KEYS = [t["key"] for t in THEMES]

LAYOUTS = [
    {"key": "dashboard", "label": "Dashboard", "blurb": "Sidebar + cards + quick actions"},
    {"key": "focus", "label": "Focus", "blurb": "Sidebar collapsed — more room for data"},
]

CHART_TYPES = [
    {"key": "candlestick", "label": "Candles",
     "blurb": "Body from open to close, wick to the high and low"},
    {"key": "bar", "label": "Bars",
     "blurb": "OHLC bars — open tick left, close tick right"},
    {"key": "line", "label": "Line", "blurb": "Closing price only"},
]
CHART_TYPE_KEYS = [c["key"] for c in CHART_TYPES]

EXPORT_DELIMS = [
    {"key": "comma", "label": "Comma", "char": ",", "ext": "csv",
     "blurb": "Standard CSV. Opens directly in Excel and Sheets."},
    {"key": "pipe", "label": "Pipe", "char": "|", "ext": "csv",
     "blurb": "Safe when a field itself contains commas."},
    {"key": "tab", "label": "Tab", "char": "\t", "ext": "tsv",
     "blurb": "Pastes straight into a spreadsheet cell range."},
]
EXPORT_DELIM_KEYS = {d["key"]: d for d in EXPORT_DELIMS}


def export_delim(conn) -> dict:
    """Which delimiter exports use. The same four the importer already sniffs."""
    key = get_setting(conn, "export_delimiter", "comma")
    return EXPORT_DELIM_KEYS.get(key, EXPORT_DELIM_KEYS["comma"])


@app.context_processor
def inject_chrome():
    """Theme, layout and the alert badge are available to every template."""
    with db() as conn:
        theme = get_setting(conn, "theme", "professional")
        layout = get_setting(conn, "layout", "dashboard")
        chart_type = get_setting(conn, "chart_type", "candlestick")
        timeframe = get_setting(conn, "timeframe", market_data.DEFAULT_TIMEFRAME)
        unread = conn.execute(
            "SELECT COUNT(*) AS n FROM alerts WHERE read = 0").fetchone()["n"]
    return {"theme": theme, "themes": THEMES, "layout": layout,
            "layouts": LAYOUTS, "unread": unread,
            "chart_type": chart_type, "chart_types": CHART_TYPES,
            "timeframe": timeframe,
            "session_date": str(current_session_date()),
            "export_delim": export_delim(conn),
            "timeframes": [{"key": k, **v} for k, v in market_data.TIMEFRAMES.items()],
            "refresh_minutes": REFRESH_MINUTES,
            "symbol_pattern": SYMBOL_PATTERN}


def class_of(conn, symbol: str, cache: dict | None = None) -> str:
    """
    Stored class for a tracked symbol, falling back to its shape.

    Alerts outlive the watch-list row that produced them, so a symbol that has
    since been removed still resolves to a sensible class rather than dropping
    out of the filter entirely.
    """
    if cache is not None and symbol in cache:
        return cache[symbol]
    row = conn.execute(
        "SELECT asset_class FROM watchlist WHERE symbol=? "
        "UNION SELECT asset_class FROM holdings WHERE symbol=? LIMIT 1",
        (symbol, symbol)).fetchone()
    cls = (row["asset_class"] if row and row["asset_class"] else classify(symbol))
    if cache is not None:
        cache[symbol] = cls
    return cls


def symbol_suggestions(conn, cls: str) -> list[dict]:
    """
    Symbols to offer in the Symbol field for an asset class.

    A convenience, never a restriction: the field accepts anything Yahoo
    Finance knows and the class is detected afterwards. Sources are the class's
    market basket, the wider screener universe for stocks, and whatever the
    user already tracks in that class — so their own names surface first.
    """
    out: dict[str, str] = {}

    if cls in ("all", "stock"):
        for sym in asset_classes.SCREENER_STOCKS:
            out.setdefault(sym, "")
    for key in (CLASS_KEYS if cls == "all" else [cls]):
        for sym, name in market_data.basket_for(key):
            out[sym] = name

    rows = conn.execute(
        "SELECT symbol, name, asset_class FROM watchlist "
        "UNION SELECT symbol, name, asset_class FROM holdings").fetchall()
    for r in rows:
        row_cls = r["asset_class"] or classify(r["symbol"])
        if cls == "all" or row_cls == cls:
            out[r["symbol"]] = r["name"] or out.get(r["symbol"], "")

    return [{"symbol": s, "name": out[s]} for s in sorted(out)]


def class_filters(counts: dict, keys: list[str] | None = None) -> list[dict]:
    """Filter-chip data for a page: label + how many rows are in each class."""
    return [{"key": k, "label": CLASS_LABELS[k], "count": counts.get(k, 0)}
            for k in (keys or HOLDABLE)]


@app.route("/theme/<name>", methods=["POST"])
def set_theme(name):
    if name in THEME_KEYS:
        with db() as conn:
            set_setting(conn, "theme", name)
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/timeframe/<name>", methods=["POST"])
def set_timeframe(name):
    """Remember the chart timeframe. 204 so the page can switch without reloading."""
    if name not in market_data.TIMEFRAMES:
        return ("unknown timeframe", 400)
    with db() as conn:
        set_setting(conn, "timeframe", name)
    return ("", 204)


@app.route("/chart_type/<name>", methods=["POST"])
def set_chart_type(name):
    """
    Remember the chart style. Answers 204 so the page can switch instantly in
    canvas and persist in the background, without a reload.
    """
    if name not in CHART_TYPE_KEYS:
        return ("unknown chart type", 400)
    with db() as conn:
        set_setting(conn, "chart_type", name)
    return ("", 204)


@app.route("/layout/<name>", methods=["POST"])
def set_layout(name):
    if name in [l["key"] for l in LAYOUTS]:
        with db() as conn:
            set_setting(conn, "layout", name)
    return redirect(request.referrer or url_for("dashboard"))


# ---------------------------------------------------------------- routes: dashboard
def portfolio_summary(conn) -> dict:
    """Totals for the dashboard card — same math as the Portfolio tab."""
    rows = conn.execute(
        """SELECT h.symbol, h.shares, h.purchase_price, h.multiplier,
                  s.signal, s.price
             FROM holdings h
        LEFT JOIN signal_state s ON s.symbol = h.symbol""").fetchall()
    total_cost = total_value = 0.0
    unpriced = 0
    by_signal = {sig: 0 for sig in SIGNAL_ORDER}
    for r in rows:
        total_cost += position_cost(r)
        if r["price"] is None:
            unpriced += 1
        else:
            total_value += position_value(r, r["price"])
        if r["signal"] in by_signal:
            by_signal[r["signal"]] += 1
    gain = total_value - total_cost if rows else 0.0
    return {
        "holdings": len(rows), "unpriced": unpriced,
        "total_cost": total_cost, "total_value": total_value,
        "gain": gain,
        "gain_pct": (gain / total_cost * 100.0) if total_cost else 0.0,
        "by_signal": by_signal,
    }


def watchlist_breadth(conn) -> dict:
    """Signal mix across everything tracked — the app's own market breadth."""
    rows = conn.execute(
        """SELECT s.symbol, s.signal FROM signal_state s
            WHERE s.symbol IN (SELECT symbol FROM watchlist
                               UNION SELECT symbol FROM holdings)
              AND s.signal IS NOT NULL""").fetchall()
    counts = {sig: 0 for sig in SIGNAL_ORDER}
    for r in rows:
        if r["signal"] in counts:
            counts[r["signal"]] += 1
    total = sum(counts.values())
    bullish = counts["STRONG BUY"] + counts["BUY"]
    bearish = counts["STRONG SELL"] + counts["SELL"]
    return {
        "counts": counts, "total": total,
        "bull_pct": (bullish / total * 100.0) if total else None,
        "bear_pct": (bearish / total * 100.0) if total else None,
    }


@app.route("/")
def dashboard():
    """
    Premium Market Dashboard — sidebar shell, card grid, quick-action rail.

    The page renders instantly from the local database (portfolio, breadth,
    alerts) and fills the market panels from /api/dashboard so a slow Yahoo
    fetch never blocks first paint.
    """
    with db() as conn:
        summary = portfolio_summary(conn)
        breadth = watchlist_breadth(conn)
        recent = conn.execute(
            "SELECT * FROM alerts ORDER BY id DESC LIMIT 8").fetchall()
        # Same rule as the Alerts tab and the email rules: held wins over
        # watched, because that is where the money is.
        held_syms = {r["symbol"] for r in conn.execute(
            "SELECT DISTINCT symbol FROM holdings")}
        recent = [{**dict(a),
                   "source": "portfolio" if a["symbol"] in held_syms else "watchlist",
                   "source_label": "Portfolio" if a["symbol"] in held_syms
                                   else "Watch list"}
                  for a in recent]
        movers = conn.execute(
            """SELECT s.symbol, s.signal, s.price, s.day_change_pct,
                      s.change_pct, s.confidence
                 FROM signal_state s
                WHERE s.day_change_pct IS NOT NULL
                  AND s.symbol IN (SELECT symbol FROM watchlist
                                   UNION SELECT symbol FROM holdings)
             ORDER BY ABS(s.day_change_pct) DESC LIMIT 6""").fetchall()
        # Biggest absolute moves are what earns a place in the panel, but the
        # rows themselves read best in the same descending-by-day order as
        # every other table on the page.
        movers = sorted(movers, key=lambda r: -(r["day_change_pct"] or 0))
        watched = conn.execute(
            """SELECT w.symbol, w.name, s.signal, s.price, s.day_change_pct,
                      s.change_pct, s.confidence, s.signal_since
                 FROM (SELECT symbol,
                              MAX(COALESCE(NULLIF(name, ''), symbol)) AS name
                         FROM watchlist
                        WHERE synthetic = 0
                     GROUP BY symbol) w
            LEFT JOIN signal_state s ON s.symbol = w.symbol
             ORDER BY s.day_change_pct IS NULL, s.day_change_pct DESC
             LIMIT 12""").fetchall()
        notes = conn.execute(
            "SELECT * FROM notes ORDER BY id DESC LIMIT 6").fetchall()

        # "What changed / what to do" — deltas rather than state.
        brief = build_brief(conn)

    return render_template("dashboard.html", summary=summary, breadth=breadth,
                           recent=recent, movers=movers, watched=watched,
                           notes=notes, brief=brief, active_tab="dashboard")


@app.route("/api/dashboard")
def api_dashboard():
    """Market overview panels — indices, sectors, VIX, risk read."""
    return jsonify(market_data.get_market_overview(
        force=request.args.get("force") == "1"))


@app.route("/api/indicators/<symbol>")
def api_indicators(symbol):
    """Free indicator panel for one symbol: values + WTA confirmation."""
    symbol = norm_symbol(symbol)
    try:
        bars = fetch_daily_bars(symbol)
        result = analyze_symbol(symbol, bars)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    ind = snapshot(bars)
    checks = confirmations(ind)
    return jsonify({
        "symbol": symbol,
        "signal": result.signal,
        "trend": result.trend,
        "indicators": ind,
        "checks": checks,
        "confidence": confidence(result.signal, checks),
    })


# ---------------------------------------------------------------- routes: markets
@app.route("/markets")
def markets():
    """Asset-class browser — one pill per class we can price for free."""
    cls = (request.args.get("cls") or "stock").lower()
    if cls not in CLASS_KEYS:
        cls = "stock"
    symbol = norm_symbol(request.args.get("symbol")) or "SPY"
    return render_template("markets.html", cls=cls, classes=CLASSES,
                           option_symbol=symbol, active_tab="markets")


@app.route("/api/markets/<cls>")
def api_markets(cls):
    """Basket for one asset class: WTA signal + free indicators + source."""
    cls = cls.lower()
    if cls not in CLASS_KEYS:
        return jsonify({"error": f"unknown asset class '{cls}'"}), 404
    force = request.args.get("force") == "1"
    if cls == "economy":
        return jsonify(market_data.get_economy(force=force))
    if cls == "option":
        return jsonify(market_data.get_option_chain(
            (request.args.get("symbol") or "SPY").upper(),
            request.args.get("expiry")))
    return jsonify(market_data.get_class_panel(cls, force=force))


def feature_on(conn, key: str, default: str = "0") -> bool:
    """
    Optional features are off by default: each costs real work per symbol, and
    a dashboard that silently got slower is worse than one missing a badge.
    """
    return get_setting(conn, key, default) == "1"


FEATURES = [
    {"key": "feature_greeks",
     "label": "Option greeks",
     "blurb": "Delta and theta on every option row, plus delta-adjusted "
              "exposure and the daily cost of decay. Delta says how much a "
              "contract actually tracks its underlying &mdash; a 0.15-delta "
              "call barely responds to the signal its row shows. Theta says "
              "what waiting costs.",
     "cost": "One option-chain request per underlying and expiry, once a "
             "day. The greeks themselves are recomputed from the live "
             "underlying price on every refresh, at no network cost."},
    {"key": "feature_track_record", "label": "Signal track record",
     "blurb": "Score every past signal this symbol produced — win rate, "
              "average gain and hold length — and show where the current one "
              "sits against them. Adds a strip under the signal gauge and a "
              "Hit rate column to the watch list.",
     "cost": "Computed from bars already in memory during each refresh. "
             "Roughly 5 ms per symbol; no extra network calls."},
    {"key": "feature_earnings", "label": "Earnings date badge",
     "blurb": "Flag symbols reporting soon, so a fresh signal computed on "
              "price history alone is not mistaken for a view on the event "
              "about to reprice the stock.",
     "cost": "One Yahoo calendar call per symbol, cached for a day and "
             "fetched in the background. Stocks and funds only."},
]


def screener_universe(conn) -> str:
    """
    Which symbol set the screeners run over. Stored as a setting because the
    S&P 500 universe costs ~70 s to build and not everyone wants to pay it.
    """
    val = get_setting(conn, "screener_universe", universe.DEFAULT_UNIVERSE)
    return val if val in universe.UNIVERSE_KEYS else universe.DEFAULT_UNIVERSE


# ---------------------------------------------------------------- routes: screeners
FIVE_MIN_KEY = "opt5m"


@app.route("/screeners")
def screeners_page():
    """The six fixed screens, switchable by screen and asset class."""
    screen = (request.args.get("screen") or "power").lower()
    if screen not in screeners.SCREEN_KEYS and screen != FIVE_MIN_KEY:
        screen = "power"
    cls = (request.args.get("cls") or "stock").lower()
    if cls not in asset_classes.SCREENER_CLASSES:
        cls = "stock"
    mode = (request.args.get("mode") or "wta").lower()
    if mode not in screeners.MODE_KEYS:
        mode = "wta"
    with db() as conn:
        uni = screener_universe(conn)
    return render_template(
        "screeners.html", screen=screen, screens=screeners.SCREENS, cls=cls,
        classes=[(k, CLASS_LABELS[k]) for k in asset_classes.SCREENER_CLASSES],
        mode=mode, modes=screeners.MODES, uni=uni,
        five_min=FIVE_MIN_KEY,
        universes=universe.UNIVERSES, active_tab="screeners")


@app.route("/api/symbols/<cls>")
def api_symbols(cls):
    """Suggested symbols for one asset class (or 'all')."""
    cls = cls.lower()
    if cls != "all" and cls not in CLASS_KEYS:
        return jsonify({"error": f"unknown asset class '{cls}'"}), 404
    with db() as conn:
        rows = symbol_suggestions(conn, cls)
    example, hint = asset_classes.SYMBOL_HINTS.get(cls, ("", ""))
    return jsonify({"asset_class": cls, "count": len(rows),
                    "example": example, "hint": hint, "symbols": rows})


def screener5m_args() -> dict:
    """Universe, extra symbols and the active watch list for the 5-minute screen."""
    with db() as conn:
        uni = screener_universe(conn)
        # Stocks you track join the scan; contracts never do — they are what
        # the screen returns, not what it looks at.
        extra = [r["symbol"] for r in conn.execute(
            "SELECT symbol FROM watchlist WHERE synthetic = 0 "
            "UNION SELECT symbol FROM holdings")
            if not option_symbol.is_option(r["symbol"])]
        _, watchlist_id, _ = current_watchlist_state(conn)
        watched = {r["symbol"] for r in conn.execute(
            "SELECT symbol FROM watchlist "
            "WHERE watchlist_id = ? AND synthetic = 0",
            (watchlist_id,))}
    return {"uni": uni, "extra_symbols": extra, "watchlist": watched}


def screener5m_warmer() -> None:
    """
    Keep the 5-minute screen current while the market is open.

    On its own clock rather than the 15-minute refresher: a screen built on
    5-minute bars that only rebuilt every fifteen would be three bars behind
    before anyone opened it. `prepare` decides whether a rebuild is actually
    due, so this only wakes up often enough to notice a bar closing.

    Outside market hours it does nothing — the bars are final, and re-reading
    565 symbols overnight would learn nothing.
    """
    while True:
        try:
            if screener5m.market_open():
                args = screener5m_args()
                # `prepare` takes `extra`, `run` takes `extra_symbols` — same
                # list, two different parameter names on the two functions.
                screener5m.prepare(uni=args["uni"], extra=args["extra_symbols"])
        except Exception:
            print("[screener5m] warm failed:" + chr(10) + traceback.format_exc())
        time.sleep(30)


@app.route("/api/screener5m")
def api_screener5m():
    """
    The 5-minute options screen. Its own endpoint, not a key on
    /api/screeners, because it shares none of that machinery — different
    timeframe, different universe cache, its own two conditions.
    """
    return jsonify(screener5m.run(force=request.args.get("force") == "1",
                                  **screener5m_args()))


@app.route("/api/screeners/<key>")
def api_screeners(key):
    key = key.lower()
    cls = (request.args.get("cls") or "stock").lower()
    if key not in screeners.SCREEN_KEYS or cls not in asset_classes.SCREENER_CLASSES:
        return jsonify({"error": f"unknown screen '{key}' or class '{cls}'"}), 404
    # Tracked symbols of this class join the fixed universe, so anything you
    # watch or hold is always screened too. Underlyings enrolled automatically
    # are excluded: they are there so an option row has a signal, not because
    # you chose to screen them, and folding 46 of them in would quietly change
    # every screen's counts.
    with db() as conn:
        rows = conn.execute(
            "SELECT symbol, asset_class FROM watchlist WHERE synthetic = 0 "
            "UNION SELECT symbol, asset_class FROM holdings").fetchall()
        uni = screener_universe(conn)
        _, watchlist_id, _ = current_watchlist_state(conn)
        watched = {r["symbol"] for r in conn.execute(
            "SELECT symbol FROM watchlist "
            "WHERE watchlist_id = ? AND synthetic = 0",
            (watchlist_id,))}
    extra = [r["symbol"] for r in rows
             if (r["asset_class"] or classify(r["symbol"])) == cls]
    mode = (request.args.get("mode") or "wta").lower()
    return jsonify(screeners.run(key, cls, extra,
                                 force=request.args.get("force") == "1",
                                 mode=mode, uni=uni, watchlist=watched))


# ---------------------------------------------------------------- routes: notes
@app.route("/notes/add", methods=["POST"])
def add_note():
    body = (request.form.get("body") or "").strip()
    symbol = norm_symbol(request.form.get("symbol")) or None
    if body:
        with db() as conn:
            conn.execute(
                "INSERT INTO notes (symbol, body, created_at) VALUES (?, ?, ?)",
                (symbol, body[:500],
                 datetime.now().strftime("%Y-%m-%d %H:%M")))
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/notes/remove/<int:note_id>", methods=["POST"])
def remove_note(note_id):
    with db() as conn:
        conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    return redirect(request.referrer or url_for("dashboard"))


# ---------------------------------------------------------------- routes: settings
@app.route("/settings/export", methods=["POST"])
def settings_export():
    """Pick the delimiter table exports use."""
    key = (request.form.get("delimiter") or "").lower()
    if key not in EXPORT_DELIM_KEYS:
        flash("Unknown delimiter.", "error")
        return redirect(url_for("settings_page"))
    with db() as conn:
        set_setting(conn, "export_delimiter", key)
    flash(f"Exports now use {EXPORT_DELIM_KEYS[key]['label'].lower()} "
          f"delimiters.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/settings/greeks", methods=["POST"])
def settings_greeks():
    """Set the rate used for the greeks, or refetch implied volatility now."""
    if request.form.get("action") == "refetch":
        flash(f"Implied volatility: {refresh_option_ivs(force=True)}.", "ok")
        return redirect(url_for("settings_page"))
    raw = (request.form.get("rate") or "").strip()
    try:
        v = float(raw)
        if not 0 <= v < 100:
            raise ValueError
    except ValueError:
        flash(f"{raw or 'That'} is not a usable rate — give it as a "
              f"percentage, e.g. 4 for 4%.", "error")
        return redirect(url_for("settings_page"))
    with db() as conn:
        set_setting(conn, "risk_free_rate", str(v))
    flash(f"Greeks now use a {v:g}% risk-free rate.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/settings/multiplier", methods=["POST"])
def settings_multiplier():
    """
    Set the default contract multiplier, or override one symbol's.

    Changing the default deliberately does **not** rewrite existing holdings.
    A stored multiplier is a fact about a contract you already own — an
    adjusted one really is on 10 shares — and silently restating it because
    the default moved would corrupt the position it was set for. Existing rows
    are only changed by naming the symbol.
    """
    symbol = norm_symbol(request.form.get("symbol") or "")
    raw = (request.form.get("multiplier") or "").strip()
    try:
        value = float(raw)
        if value <= 0:
            raise ValueError
    except ValueError:
        flash(f"{raw or 'That'} is not a usable multiplier — it must be a "
              f"positive number of shares per contract.", "error")
        return redirect(url_for("settings_page"))

    with db() as conn:
        if symbol:
            hit = conn.execute(
                "UPDATE holdings SET multiplier=? WHERE symbol=?",
                (value, symbol)).rowcount
            if not hit:
                flash(f"{symbol} is not in your portfolio.", "error")
            else:
                flash(f"{symbol} set to {value:g} shares per contract "
                      f"({hit} lot{'' if hit == 1 else 's'}).", "ok")
        else:
            set_setting(conn, "option_multiplier", str(value))
            flash(f"New option holdings will use {value:g} shares per "
                  f"contract. Existing holdings keep what they have.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/settings/position-alerts", methods=["POST"])
def settings_position_alerts():
    """Turn position exit alerts on or off, or run the short-contract sweep."""
    if request.form.get("action") == "sweep":
        flash(f"Short-contract sweep: {sweep_short_contracts()}.", "ok")
        return redirect(url_for("settings_page"))
    want_on = request.form.get("on") == "1"
    with db() as conn:
        set_setting(conn, "position_alerts_on", "1" if want_on else "0")
    flash(f"Position exit alerts {'on' if want_on else 'off'}.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/settings/expiry-alerts", methods=["POST"])
def settings_expiry_alerts():
    """Turn the expiry ladder on or off, or fire today's rungs now."""
    if request.form.get("action") == "test":
        status = send_expiry_alerts(force=True)
        flash(f"Option expiry alerts: {status}.",
              "ok" if status.startswith(("sent", "logged", "nothing"))
              else "error")
        return redirect(url_for("settings_page"))
    want_on = request.form.get("on") == "1"
    with db() as conn:
        set_setting(conn, "expiry_alerts_on", "1" if want_on else "0")
    flash(f"Option expiry alerts {'on' if want_on else 'off'}.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/settings/earnings-report", methods=["POST"])
def settings_earnings_report():
    """Save the daily report schedule, or send one now."""
    want_on = request.form.get("on") == "1"
    raw = (request.form.get("time") or "").strip()
    h, m = earnings_report.parse_time(raw)
    with db() as conn:
        set_setting(conn, "earnings_report_on", "1" if want_on else "0")
        set_setting(conn, "earnings_report_time", f"{h:02d}:{m:02d}")

    if request.form.get("action") == "test":
        status = send_earnings_report(force=True)
        flash(f"Daily earnings report: {status}.",
              "ok" if status.startswith(("sent", "nothing")) else "error")
    else:
        flash(f"Daily earnings report {'on' if want_on else 'off'}"
              f"{f', {h:02d}:{m:02d} New York' if want_on else ''}.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/settings/feature/<key>", methods=["POST"])
def settings_feature(key):
    """Turn one optional feature on or off."""
    key = "feature_" + key.lower()
    feat = next((f for f in FEATURES if f["key"] == key), None)
    if feat is None:
        flash("Unknown feature.", "error")
        return redirect(url_for("settings_page"))

    want = request.form.get("on") == "1"
    with db() as conn:
        set_setting(conn, key, "1" if want else "0")
        pairs = [(r["symbol"], r["asset_class"] or classify(r["symbol"]))
                 for r in conn.execute(
                     "SELECT symbol, asset_class FROM watchlist "
                     "UNION SELECT symbol, asset_class FROM holdings")]

    if not want:
        # Leave the stored numbers alone rather than deleting them: turning
        # the feature back on then costs nothing until the next refresh.
        flash(f"{feat['label']} turned off.", "ok")
        return redirect(url_for("settings_page"))

    if key == "feature_earnings":
        threading.Thread(target=earnings.warm, args=(pairs,), daemon=True,
                         name="earnings-warm").start()
        flash(f"{feat['label']} turned on. Fetching the calendar for "
              f"{len(pairs)} tracked symbols in the background.", "ok")
    else:
        # Track record is computed during a refresh, so the columns stay
        # empty until one happens. Kick one off rather than showing blanks.
        threading.Thread(target=refresh_all, daemon=True,
                         name="track-record-warm").start()
        flash(f"{feat['label']} turned on. Refreshing "
              f"{len(pairs)} tracked symbols to score their history.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/settings/universe", methods=["POST"])
def settings_universe():
    """
    Switch the screener universe. Building S&P 500 bars takes about 70 s, so
    the build is kicked off here in the background: by the time the user
    reaches the Screeners tab it is usually already warm.
    """
    choice = (request.form.get("universe") or "").lower()
    if choice not in universe.UNIVERSE_KEYS:
        flash("Unknown universe.", "error")
        return redirect(url_for("settings_page"))
    with db() as conn:
        set_setting(conn, "screener_universe", choice)
        rows = conn.execute(
            "SELECT symbol, asset_class FROM watchlist WHERE synthetic = 0 "
            "UNION SELECT symbol, asset_class FROM holdings").fetchall()
    extra = [r["symbol"] for r in rows
             if (r["asset_class"] or classify(r["symbol"])) == "stock"]
    label = next(u["label"] for u in universe.UNIVERSES if u["key"] == choice)
    try:
        state = screeners.prepare("stock", extra, choice)
        if state.get("ready"):
            flash(f"Screener universe set to {label} — already loaded.", "ok")
        else:
            flash(f"Screener universe set to {label}. Loading "
                  f"{state.get('total', 0)} symbols in the background.", "ok")
    except Exception:
        flash(f"Screener universe set to {label}.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/settings/email", methods=["POST"])
def settings_email():
    """
    Save the mail account signal alerts are sent from and to.

    The password field is left blank when one is already stored — the browser
    would otherwise need the real password in the page source to round-trip
    it. Blank therefore means "leave the saved one alone", and clearing the
    account is a separate explicit action.
    """
    if request.form.get("action") == "clear":
        # Clear the account, but put the server and port back to their
        # defaults rather than blanking them — otherwise turning email back on
        # means retyping smtp.gmail.com and 587 for no reason.
        with db() as conn:
            for key, default in EMAIL_DEFAULTS.items():
                set_setting(conn, key, default)
        flash("Email alerts turned off. In-app alerts still work.", "ok")
        return redirect(url_for("settings_page"))

    # Only ever act on a submission that actually carries the form. A POST
    # without these fields is not the settings page — it is a stray request,
    # and treating its absent fields as empty strings would silently wipe a
    # working account. Turning email off has its own explicit button.
    if "email_address" not in request.form:
        flash("That request did not come from the settings form.", "error")
        return redirect(url_for("settings_page"))

    address = (request.form.get("email_address") or "").strip()
    alert_to = (request.form.get("alert_to") or "").strip()
    server = (request.form.get("smtp_server") or "").strip() or "smtp.gmail.com"
    port = (request.form.get("smtp_port") or "").strip() or "587"
    password = request.form.get("email_password") or ""

    if address and not EMAIL_RE.match(address):
        flash(f"{address} does not look like an email address.", "error")
        return redirect(url_for("settings_page"))
    if alert_to and not EMAIL_RE.match(alert_to):
        flash(f"{alert_to} does not look like an email address.", "error")
        return redirect(url_for("settings_page"))
    if not port.isdigit() or not (1 <= int(port) <= 65535):
        flash(f"{port} is not a valid port number.", "error")
        return redirect(url_for("settings_page"))

    # Emptying the address field is how you would *expect* to switch alerts
    # off, but it is also what a mis-click looks like. Make it say so rather
    # than discarding a working account, and point at the button that means it.
    if not address:
        with db() as conn:
            current = email_settings(conn)
        if current["email_address"]:
            flash("Sending address left blank. Use Turn off if you meant to "
                  "stop email alerts.", "error")
            return redirect(url_for("settings_page"))

    with db() as conn:
        set_setting(conn, "email_address", address)
        set_setting(conn, "alert_to", alert_to)
        set_setting(conn, "smtp_server", server)
        set_setting(conn, "smtp_port", port)
        if password:
            set_setting(conn, "email_password", password)
        cfg = email_settings(conn)

    if not cfg["email_password"]:
        flash("Saved, but no app password yet — alerts stay in-app until one "
              "is entered.", "error")
    else:
        flash(f"Email alerts will be sent to {cfg['alert_to']}. "
              f"Send a test to confirm the password works.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/settings/email/test", methods=["POST"])
def settings_email_test():
    """Prove the account works now, rather than at the next signal change."""
    with db() as conn:
        cfg = email_settings(conn)
    error = _send_mail(
        cfg,
        "Premium Market Dashboard — test message",
        "This is a test from your Premium Market Dashboard.\n\n"
        "If you are reading it, signal alerts will reach you at this "
        f"address.\n\nTime: {datetime.now():%Y-%m-%d %H:%M:%S}\n",
    )
    if error:
        flash(f"Test email failed. {error}", "error")
    else:
        flash(f"Test email sent to {cfg['alert_to']}. "
              f"Check that inbox, including spam.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/settings")
def settings_page():
    with db() as conn:
        tracked = len(tracked_symbols(conn))
        uni = screener_universe(conn)
        features = [{**f, "on": feature_on(conn, f["key"])} for f in FEATURES]
        retired = retired_symbols(conn)
        exports = {"current": export_delim(conn), "options": EXPORT_DELIMS}
        digest_cfg = {
            "time": get_setting(conn, "daily_digest_time",
                                daily_digest.DEFAULT_TIME),
            "last": get_setting(conn, "daily_digest_last", ""),
            "on": morning_report_on(conn),
            "explicit": get_setting(conn, "daily_digest_on", "0") == "1",
            "lists": [a["label"] for a in ALERT_LISTS
                      if email_mode(conn, a["key"]) == "daily"
                      and alerts_on(conn, a["key"])],
        }
        mult_default = default_multiplier(conn)
        iv_row = conn.execute(
            "SELECT COUNT(*) c, MAX(fetched_at) at FROM option_iv").fetchone()
        greek_cfg = {
            "on": feature_on(conn, "feature_greeks"),
            "rate": risk_free_rate(conn) * 100,
            "priced": iv_row["c"],
            "at": iv_row["at"],
        }
        # Only the ones that disagree with the default are worth listing —
        # showing all 71 contracts would bury the one that matters.
        odd = conn.execute(
            """SELECT symbol, multiplier, COUNT(*) AS lots
                 FROM holdings
                WHERE multiplier IS NOT NULL
                  AND multiplier != ?
                  AND multiplier != 1
             GROUP BY symbol, multiplier ORDER BY symbol""",
            (mult_default,)).fetchall()
        mult = {
            "default": mult_default,
            "contracts": conn.execute(
                "SELECT COUNT(*) c FROM holdings WHERE multiplier > 1"
            ).fetchone()["c"],
            "odd": [dict(r) for r in odd],
        }
        pos_alerts = {
            "on": get_setting(conn, "position_alerts_on", "1") == "1",
            "exits": conn.execute(
                "SELECT COUNT(*) c FROM position_alerts WHERE kind='exit'"
            ).fetchone()["c"],
            "short": conn.execute(
                "SELECT COUNT(*) c FROM position_alerts WHERE kind='short'"
            ).fetchone()["c"],
        }
        exp_alerts = {
            "on": get_setting(conn, "expiry_alerts_on", "1") == "1",
            "tracked": len(tracked_options(conn)),
            "expired": len(expired_options(conn)),
            "sent": conn.execute(
                "SELECT COUNT(*) c FROM expiry_alerts").fetchone()["c"],
        }
        ern_report = {
            "on": get_setting(conn, "earnings_report_on", "0") == "1",
            "time": get_setting(conn, "earnings_report_time",
                                earnings_report.DEFAULT_TIME),
            "last": get_setting(conn, "earnings_report_last", ""),
        }
        email = email_settings(conn)
    email_configured = bool(email["email_address"] and email["email_password"])
    return render_template("settings.html", tracked=tracked,
                           uni=uni, universes=universe.UNIVERSES,
                           features=features, ern_report=ern_report,
                           exp_alerts=exp_alerts, pos_alerts=pos_alerts,
                           mult=mult, greek_cfg=greek_cfg, exports=exports,
                           digest_cfg=digest_cfg,
                           retired=retired,
                           market_now=earnings_report.market_now().strftime(
                               "%H:%M %Z"),
                           email_configured=email_configured,
                           email=email,
                           has_password=bool(email["email_password"]),
                           alert_to=email["alert_to"],
                           cache_minutes=market_data.CACHE_SECONDS // 60,
                           active_tab="settings")


# ---------------------------------------------------------------- routes: watch list
@app.route("/watchlist")
def index():
    """
    One named watch list at a time, filterable by class via ?cls=.

    The signal tally and the delayed-data banner describe the rows actually on
    screen, so a filtered view never reports counts you can't see.
    """
    selected = (request.args.get("cls") or "all").lower()
    if selected not in CLASS_KEYS:
        selected = "all"

    with db() as conn:
        watchlists, watchlist_id, current_watchlist = current_watchlist_state(
            conn, request.args.get("wl"))
        all_rows = conn.execute(
            """SELECT w.symbol, w.name, w.asset_class, w.added_at, s.signal,
                      s.trend, s.st_trend, s.price, s.bar_date, s.signal_since,
                      s.price_at_signal, s.change_pct, s.price_source,
                      s.quote_time, s.day_change_pct, s.confidence, s.rsi, s.adx,
                      s.tr_n, s.tr_win_rate, s.tr_avg_return, s.tr_avg_bars,
                      s.error, s.updated_at,
                      COALESCE(p.email_enabled, 1) AS email_enabled,
                      EXISTS(SELECT 1 FROM holdings h
                              WHERE h.symbol = w.symbol) AS is_held
                 FROM watchlist w
            LEFT JOIN signal_state s ON s.symbol = w.symbol
            LEFT JOIN alert_prefs  p ON p.symbol = w.symbol
                WHERE w.watchlist_id = ?
                  AND w.synthetic = 0
             ORDER BY w.symbol""",
            (watchlist_id,)).fetchall()
        show_tr = feature_on(conn, "feature_track_record")
        show_earn = feature_on(conn, "feature_earnings")

    class_counts: dict[str, int] = {}
    rows = []
    for r in all_rows:
        cls = r["asset_class"] or classify(r["symbol"])
        class_counts[cls] = class_counts.get(cls, 0) + 1
        if selected == "all" or cls == selected:
            rows.append({**dict(r), "asset_class": cls,
                         "class_label": CLASS_LABELS.get(cls, cls.title())})

    with db() as conn:
        attach_option_context(conn, rows)

    if show_earn:
        for r in rows:
            r["earnings"] = earnings.badge(
                earnings.merged(r["symbol"], r["asset_class"],
                                allow_fetch=False))

    counts = {sig: 0 for sig in SIGNAL_ORDER}
    delayed = 0
    for r in rows:
        if r["signal"] in counts:
            counts[r["signal"]] += 1
        if r["signal"] and (r["price_source"] or SOURCE_YAHOO) == SOURCE_YAHOO:
            delayed += 1

    with db() as conn:
        suggestions = symbol_suggestions(conn, selected)
    example, hint = asset_classes.SYMBOL_HINTS.get(selected, ("", ""))

    with db() as conn:
        n_expired = len([e for e in expired_options(conn)
                         if e["symbol"] in {r["symbol"] for r in rows}])
    return render_template("index.html", rows=rows, counts=counts,
                           n_expired=n_expired,
                           show_tr=show_tr, show_earn=show_earn,
                           delayed=delayed, unread=unread_count(),
                           filters=class_filters(class_counts),
                           selected=selected, total_rows=len(all_rows),
                           suggestions=suggestions,
                           symbol_example=example, symbol_hint=hint,
                           watchlists=watchlists,
                           current_watchlist=current_watchlist,
                           current_watchlist_id=watchlist_id,
                           active_tab="watchlist",
                           refresh_minutes=REFRESH_MINUTES)


@app.route("/watchlists/create", methods=["POST"])
def watchlists_create():
    name = (request.form.get("name") or "").strip()
    selected = (request.form.get("cls") or "").strip().lower()
    if not name:
        flash("Give the new watch list a name.", "error")
        return redirect(url_for("index"))
    with db() as conn:
        order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 AS n FROM watchlists"
        ).fetchone()["n"]
        cur = conn.execute(
            "INSERT INTO watchlists (name, sort_order, created_at) VALUES (?, ?, ?)",
            (name[:80], order, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        watchlist_id = cur.lastrowid
        sync_option_underlyings(conn)
    session["current_watchlist_id"] = watchlist_id
    flash(f"Watch list created: {name[:80]}.", "ok")
    params = {"wl": watchlist_id}
    if selected:
        params["cls"] = selected
    return redirect(url_for("index", **params))


@app.route("/watchlists/<int:watchlist_id>/rename", methods=["POST"])
def watchlists_rename(watchlist_id):
    name = (request.form.get("name") or "").strip()
    selected = (request.form.get("cls") or "").strip().lower()
    if not name:
        flash("Give the watch list a name.", "error")
        return redirect(url_for("index", wl=watchlist_id))
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM watchlists WHERE id = ?", (watchlist_id,)).fetchone()
        if row is None:
            flash("That watch list no longer exists.", "error")
            return redirect(url_for("index"))
        conn.execute("UPDATE watchlists SET name=? WHERE id=?",
                     (name[:80], watchlist_id))
    session["current_watchlist_id"] = watchlist_id
    flash("Watch list renamed.", "ok")
    params = {"wl": watchlist_id}
    if selected:
        params["cls"] = selected
    return redirect(url_for("index", **params))


@app.route("/watchlists/<int:watchlist_id>/delete", methods=["POST"])
def watchlists_delete(watchlist_id):
    selected = (request.form.get("cls") or "").strip().lower()
    gone: set[str] = set()
    with db() as conn:
        rows = _named_lists(conn, "watchlists")
        if len(rows) <= 1:
            flash("Keep at least one watch list.", "warn")
            keep_id = rows[0]["id"]
        else:
            row = conn.execute(
                "SELECT id, name FROM watchlists WHERE id = ?",
                (watchlist_id,)).fetchone()
            if row is None:
                flash("That watch list no longer exists.", "error")
                keep_id = rows[0]["id"]
            else:
                gone = {r["symbol"] for r in conn.execute(
                    "SELECT symbol FROM watchlist WHERE watchlist_id = ?",
                    (watchlist_id,))}
                conn.execute("DELETE FROM watchlist WHERE watchlist_id = ?",
                             (watchlist_id,))
                conn.execute("DELETE FROM watchlists WHERE id = ?",
                             (watchlist_id,))
                _ensure_named_list(conn, "watchlists", DEFAULT_WATCHLIST_NAME)
                keep_id = _named_lists(conn, "watchlists")[0]["id"]
                flash(f"Watch list deleted: {row['name']}.", "ok")
    session["current_watchlist_id"] = keep_id
    for symbol in gone:
        cleanup_signal_state(symbol)
    params = {"wl": keep_id}
    if selected:
        params["cls"] = selected
    return redirect(url_for("index", **params))


@app.route("/add", methods=["POST"])
def add_symbol():
    symbol = norm_symbol(request.form.get("symbol"))
    selected = (request.form.get("cls") or "").strip().lower()
    with db() as conn:
        _, watchlist_id, _ = current_watchlist_state(conn, request.form.get("wl"))
        if symbol:
            name, cls, verified = lookup_meta(symbol)
            upsert_watchlist_symbol(conn, watchlist_id, symbol, name, cls, verified)
            promote_underlying(conn, symbol, watchlist_id)
        else:
            cls = None
    if symbol:
        refresh_symbol(symbol)
    params = {"wl": watchlist_id}
    if selected:
        params["cls"] = selected
    return redirect(url_for("index", **params))


@app.route("/api/watchlist/toggle/<symbol>", methods=["POST"])
def api_watchlist_toggle(symbol):
    """
    Add or remove one symbol, returning JSON rather than redirecting.

    The Screeners page is rendered from a fetch, so a redirect would throw
    away the results you are looking at. This lets a row toggle in place.

    Adding kicks the first refresh onto a background thread: `lookup_meta`
    plus a signal computation takes a second or two, and a toggle should not
    sit there spinning.
    """
    symbol = norm_symbol(symbol)
    if not symbol:
        return jsonify({"error": "bad symbol"}), 400

    raw = request.args.get("wl") or request.form.get("wl")
    with db() as conn:
        _, watchlist_id, _ = current_watchlist_state(conn, raw)
        on = conn.execute(
            "SELECT 1 FROM watchlist WHERE watchlist_id = ? AND symbol = ?",
            (watchlist_id, symbol)).fetchone() is not None

    if on:
        with db() as conn:
            conn.execute(
                "DELETE FROM watchlist WHERE watchlist_id = ? AND symbol = ?",
                (watchlist_id, symbol))
        cleanup_signal_state(symbol)
        return jsonify({"symbol": symbol, "on_watchlist": False,
                        "watchlist_id": watchlist_id})

    name, cls, verified = lookup_meta(symbol)
    with db() as conn:
        upsert_watchlist_symbol(conn, watchlist_id, symbol, name, cls, verified)
        promote_underlying(conn, symbol, watchlist_id)
    threading.Thread(target=refresh_symbol, args=(symbol,), daemon=True,
                     name=f"add-{symbol}").start()
    return jsonify({"symbol": symbol, "on_watchlist": True, "name": name,
                    "watchlist_id": watchlist_id})


@app.route("/import", methods=["POST"])
def import_watchlist():
    """
    Import symbols from a delimited file (comma, pipe, tab or semicolon).

    One symbol per line; an optional second column is used as the name,
    otherwise the name is looked up from Yahoo. A header row is detected and
    skipped. Unusable lines are reported rather than dropped quietly.
    """
    file = request.files.get("file")
    with db() as conn:
        _, watchlist_id, _ = current_watchlist_state(conn, request.form.get("wl"))
    if not file or not file.filename:
        flash("No file chosen.", "warn")
        return redirect(url_for("index", wl=watchlist_id))
    try:
        text = file.read().decode("utf-8-sig", errors="replace")
    except Exception:
        flash("That file could not be read as text.", "warn")
        return redirect(url_for("index", wl=watchlist_id))

    rows, problems, meta = csv_import.parse_symbols(text)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if rows:
        with db() as conn:
            for r in rows:
                upsert_watchlist_symbol(
                    conn, watchlist_id, r["symbol"], r["name"],
                    classify(r["symbol"]), 0, now)

        # The import writes a shape-based class immediately so the rows are
        # usable at once; Yahoo's quoteType then refines it per symbol.
        for r in rows:
            symbol = r["symbol"]
            looked_up, cls, verified = lookup_meta(symbol)
            with db() as conn:
                if looked_up and not r["name"]:
                    conn.execute(
                        "UPDATE watchlist SET name=? "
                        "WHERE watchlist_id=? AND symbol=?",
                        (looked_up, watchlist_id, symbol))
                conn.execute(
                    "UPDATE watchlist SET asset_class=?, class_verified=?, "
                    "synthetic=0 WHERE watchlist_id=? AND symbol=?",
                    (cls, verified, watchlist_id, symbol))
            refresh_symbol(symbol)

    kind = {"|": "pipe-delimited", ",": "comma-delimited",
            "	": "tab-delimited", ";": "semicolon-delimited"}.get(
                meta["delimiter"], "delimited")
    if rows:
        flash(f"Imported {len(rows)} symbol{'s' if len(rows) != 1 else ''} "
              f"from a {kind} file.", "ok")
    elif not problems:
        flash("No symbols found in that file.", "warn")
    for problem in problems[:12]:
        flash(problem, "warn")
    if len(problems) > 12:
        flash(f"...and {len(problems) - 12} more lines skipped.", "warn")

    return redirect(url_for("index", wl=watchlist_id))


@app.route("/remove-selected", methods=["POST"])
def remove_selected():
    """
    Remove every ticked symbol in one go.

    The form posts the symbols themselves rather than row indexes, so a list
    that re-sorted or was filtered between render and submit still deletes
    exactly what was ticked. Unknown symbols are ignored rather than failing
    the whole batch.
    """
    symbols = [norm_symbol(s) for s in request.form.getlist("symbols")]
    symbols = [s for s in symbols if s]
    with db() as conn:
        _, watchlist_id, _ = current_watchlist_state(conn, request.form.get("wl"))
    if not symbols:
        flash("Nothing selected.", "error")
        return redirect(url_for("index", wl=watchlist_id))

    with db() as conn:
        known = {r["symbol"] for r in conn.execute(
            "SELECT symbol FROM watchlist "
            "WHERE watchlist_id = ? AND synthetic = 0",
            (watchlist_id,))}
        hit = [s for s in symbols if s in known]
        conn.executemany(
            "DELETE FROM watchlist WHERE watchlist_id = ? AND symbol = ?",
            [(watchlist_id, s) for s in hit])
    for s in hit:
        cleanup_signal_state(s)

    if hit:
        shown = ", ".join(hit[:6]) + (f" and {len(hit) - 6} more"
                                      if len(hit) > 6 else "")
        flash(f"Removed {len(hit)} symbol{'' if len(hit) == 1 else 's'} "
              f"from the watch list: {shown}.", "ok")
    else:
        flash("None of the selected symbols were on this watch list.", "error")
    params = {"wl": watchlist_id}
    if request.form.get("cls"):
        params["cls"] = request.form.get("cls")
    return redirect(url_for("index", **params))


@app.route("/remove/<symbol>", methods=["POST"])
def remove_symbol(symbol):
    symbol = norm_symbol(symbol)
    with db() as conn:
        _, watchlist_id, _ = current_watchlist_state(conn, request.form.get("wl"))
        conn.execute(
            "DELETE FROM watchlist WHERE watchlist_id = ? AND symbol = ?",
            (watchlist_id, symbol))
    cleanup_signal_state(symbol)
    return redirect(request.referrer or url_for("index", wl=watchlist_id))


@app.route("/refresh", methods=["POST"])
def refresh_all_route():
    refresh_all()
    # Market panels are cached separately; refresh them off-thread so the
    # redirect isn't held up by a second Yahoo round trip.
    threading.Thread(target=market_data.warm_cache, daemon=True).start()
    return redirect(request.referrer or url_for("index"))


@app.route("/refresh/<symbol>", methods=["POST"])
def refresh_one_route(symbol):
    refresh_symbol(norm_symbol(symbol))
    return redirect(request.referrer or url_for("index"))


# ---------------------------------------------------------------- routes: portfolio
@app.route("/portfolio")
def portfolio():
    """
    One named portfolio at a time, filterable by class via ?cls=. Totals
    always reflect what is on screen; the per-class counts next to each
    filter are computed over the whole active portfolio so an empty class is
    visibly empty rather than missing.
    """
    selected = (request.args.get("cls") or "all").lower()
    if selected not in CLASS_KEYS:
        selected = "all"

    with db() as conn:
        portfolios, portfolio_id, current_portfolio = current_portfolio_state(
            conn, request.args.get("pf"))
        rows = conn.execute(
            """SELECT h.id, h.symbol, h.name, h.asset_class, h.shares,
                      h.purchase_price, h.purchase_date, h.multiplier,
                      s.bar_date, s.signal, s.trend,
                      s.st_trend, s.price, s.signal_since, s.price_source,
                      s.quote_time, s.day_change_pct, s.confidence,
                      s.error, s.updated_at,
                      COALESCE(p.email_enabled, 1) AS email_enabled
                 FROM holdings h
            LEFT JOIN signal_state s ON s.symbol = h.symbol
            LEFT JOIN alert_prefs p ON p.symbol = h.symbol
                WHERE h.portfolio_id = ?
             ORDER BY h.symbol, h.id""",
            (portfolio_id,)).fetchall()

    class_counts = {k: 0 for k in CLASS_KEYS}
    class_value = {k: 0.0 for k in CLASS_KEYS}
    holdings = []
    total_cost = total_value = 0.0
    delayed = 0
    for r in rows:
        cls = r["asset_class"] or classify(r["symbol"])
        cost = position_cost(r)
        value = position_value(r, r["price"])
        class_counts[cls] = class_counts.get(cls, 0) + 1
        class_value[cls] = class_value.get(cls, 0.0) + (value or 0.0)

        if selected != "all" and cls != selected:
            continue
        if r["signal"] and (r["price_source"] or SOURCE_YAHOO) == SOURCE_YAHOO:
            delayed += 1
        gain = (value - cost) if value is not None else None
        gain_pct = (gain / cost * 100.0) if gain is not None and cost else None
        total_cost += cost
        if value is not None:
            total_value += value
        holdings.append({**dict(r), "asset_class": cls, "cost": cost,
                         "value": value, "gain": gain, "gain_pct": gain_pct,
                         "class_label": CLASS_LABELS.get(cls, cls.title())})

    total_gain = total_value - total_cost if holdings else 0.0
    total_gain_pct = (total_gain / total_cost * 100.0) if total_cost else 0.0

    # Only classes you can actually hold get a filter chip.
    filters = [{"key": k, "label": CLASS_LABELS[k], "count": class_counts.get(k, 0),
                "value": class_value.get(k, 0.0)} for k in HOLDABLE]

    with db() as conn:
        suggestions = symbol_suggestions(conn, selected)
    example, hint = asset_classes.SYMBOL_HINTS.get(selected, ("", ""))

    with db() as conn:
        n_expired = len([e for e in expired_options(conn)
                         if e["symbol"] in {h["symbol"] for h in holdings}])
        attach_option_context(conn, holdings)
    # Dollars at cost is not the size of a directional bet. A book of
    # out-of-the-money calls can show $28,952 invested while carrying far less
    # exposure than that, or an in-the-money one far more, and only delta
    # says which.
    expo = greeks.exposure([
        {**(h.get("pos_greeks") or {}),
         "underlying_price": (h.get("under") or {}).get("price")}
        for h in holdings if h.get("pos_greeks")])
    expo["contracts"] = sum(1 for h in holdings if h.get("pos_greeks"))
    expo["uncovered"] = sum(
        1 for h in holdings
        if option_symbol.is_option(h["symbol"]) and not h.get("pos_greeks"))
    return render_template("portfolio.html", holdings=holdings,
                           n_expired=n_expired, expo=expo,
                           total_cost=total_cost, total_value=total_value,
                           total_gain=total_gain, total_gain_pct=total_gain_pct,
                           delayed=delayed, unread=unread_count(),
                           filters=filters, selected=selected,
                           total_holdings=len(rows),
                           suggestions=suggestions,
                           symbol_example=example, symbol_hint=hint,
                           portfolios=portfolios,
                           current_portfolio=current_portfolio,
                           current_portfolio_id=portfolio_id,
                           active_tab="portfolio",
                           refresh_minutes=REFRESH_MINUTES)


@app.route("/portfolios/create", methods=["POST"])
def portfolios_create():
    name = (request.form.get("name") or "").strip()
    selected = (request.form.get("cls") or "").strip().lower()
    if not name:
        flash("Give the new portfolio a name.", "error")
        return redirect(url_for("portfolio"))
    with db() as conn:
        order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 AS n FROM portfolios"
        ).fetchone()["n"]
        cur = conn.execute(
            "INSERT INTO portfolios (name, sort_order, created_at) VALUES (?, ?, ?)",
            (name[:80], order, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        portfolio_id = cur.lastrowid
    session["current_portfolio_id"] = portfolio_id
    flash(f"Portfolio created: {name[:80]}.", "ok")
    params = {"pf": portfolio_id}
    if selected:
        params["cls"] = selected
    return redirect(url_for("portfolio", **params))


@app.route("/portfolios/<int:portfolio_id>/rename", methods=["POST"])
def portfolios_rename(portfolio_id):
    name = (request.form.get("name") or "").strip()
    selected = (request.form.get("cls") or "").strip().lower()
    if not name:
        flash("Give the portfolio a name.", "error")
        return redirect(url_for("portfolio", pf=portfolio_id))
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM portfolios WHERE id = ?", (portfolio_id,)).fetchone()
        if row is None:
            flash("That portfolio no longer exists.", "error")
            return redirect(url_for("portfolio"))
        conn.execute("UPDATE portfolios SET name=? WHERE id=?",
                     (name[:80], portfolio_id))
    session["current_portfolio_id"] = portfolio_id
    flash("Portfolio renamed.", "ok")
    params = {"pf": portfolio_id}
    if selected:
        params["cls"] = selected
    return redirect(url_for("portfolio", **params))


@app.route("/portfolios/<int:portfolio_id>/delete", methods=["POST"])
def portfolios_delete(portfolio_id):
    selected = (request.form.get("cls") or "").strip().lower()
    gone: set[str] = set()
    with db() as conn:
        rows = _named_lists(conn, "portfolios")
        if len(rows) <= 1:
            flash("Keep at least one portfolio.", "warn")
            keep_id = rows[0]["id"]
        else:
            row = conn.execute(
                "SELECT id, name FROM portfolios WHERE id = ?",
                (portfolio_id,)).fetchone()
            if row is None:
                flash("That portfolio no longer exists.", "error")
                keep_id = rows[0]["id"]
            else:
                gone = {r["symbol"] for r in conn.execute(
                    "SELECT DISTINCT symbol FROM holdings WHERE portfolio_id = ?",
                    (portfolio_id,))}
                conn.execute("DELETE FROM holdings WHERE portfolio_id = ?",
                             (portfolio_id,))
                conn.execute("DELETE FROM portfolios WHERE id = ?",
                             (portfolio_id,))
                _ensure_named_list(conn, "portfolios", DEFAULT_PORTFOLIO_NAME)
                keep_id = _named_lists(conn, "portfolios")[0]["id"]
                flash(f"Portfolio deleted: {row['name']}.", "ok")
    session["current_portfolio_id"] = keep_id
    for symbol in gone:
        cleanup_signal_state(symbol)
    params = {"pf": keep_id}
    if selected:
        params["cls"] = selected
    return redirect(url_for("portfolio", **params))


@app.route("/portfolio/add", methods=["POST"])
def portfolio_add():
    symbol = norm_symbol(request.form.get("symbol"))
    selected = (request.form.get("cls") or "").strip().lower()
    try:
        shares = float(request.form.get("shares") or 0)
        price = float(request.form.get("purchase_price") or 0)
    except ValueError:
        return redirect(url_for("portfolio"))
    purchase_date = (request.form.get("purchase_date") or "").strip() or \
        datetime.now().strftime("%Y-%m-%d")

    cls = None
    with db() as conn:
        _, portfolio_id, _ = current_portfolio_state(conn, request.form.get("pf"))
        if symbol and shares > 0 and price > 0:
            name, cls, verified = lookup_meta(symbol)
            conn.execute(
                "INSERT INTO holdings (portfolio_id, symbol, name, asset_class, "
                "class_verified, shares, purchase_price, purchase_date, "
                "multiplier, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (portfolio_id, symbol, name, cls, verified, shares, price,
                 purchase_date,
                 default_multiplier(conn)
                 if option_symbol.is_option(symbol) else 1.0,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
    if symbol and shares > 0 and price > 0:
        refresh_symbol(symbol)
    params = {"pf": portfolio_id}
    if selected:
        params["cls"] = selected
    elif cls:
        params["cls"] = cls
    return redirect(url_for("portfolio", **params))


@app.route("/portfolio/import", methods=["POST"])
def portfolio_import():
    """
    Bulk-add holdings from a delimited file (comma, pipe, tab or semicolon).

    Columns are matched by header name when one is present, so any order
    works; without a header the order is symbol, shares, buy price, buy date.
    Rows that cannot be used are reported rather than dropped quietly — a
    silently skipped holding is a missing position.
    """
    file = request.files.get("file")
    with db() as conn:
        _, portfolio_id, _ = current_portfolio_state(conn, request.form.get("pf"))
    if not file or not file.filename:
        flash("No file chosen.", "warn")
        return redirect(url_for("portfolio", pf=portfolio_id))
    try:
        text = file.read().decode("utf-8-sig", errors="replace")
    except Exception:
        flash("That file could not be read as text.", "warn")
        return redirect(url_for("portfolio", pf=portfolio_id))

    rows, problems, meta = csv_import.parse_holdings(text)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today = datetime.now().strftime("%Y-%m-%d")

    if rows:
        with db() as conn:
            for r in rows:
                conn.execute(
                    "INSERT INTO holdings (portfolio_id, symbol, name, asset_class, "
                    "class_verified, shares, purchase_price, purchase_date, "
                    "multiplier, added_at) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
                    (portfolio_id, r["symbol"], r["name"], classify(r["symbol"]),
                     r["shares"], r["price"], r["date"] or today,
                     default_multiplier(conn)
                     if option_symbol.is_option(r["symbol"]) else 1.0, now))

        # Price and classify each distinct symbol once, not once per lot.
        for symbol in dict.fromkeys(r["symbol"] for r in rows):
            name, cls, verified = lookup_meta(symbol)
            with db() as conn:
                conn.execute(
                    "UPDATE holdings SET asset_class=?, class_verified=?, "
                    "name=COALESCE(NULLIF(name,''), ?) "
                    "WHERE portfolio_id=? AND symbol=?",
                    (cls, verified, name, portfolio_id, symbol))
            refresh_symbol(symbol)

    kind = {"|": "pipe-delimited", ",": "comma-delimited",
            "	": "tab-delimited", ";": "semicolon-delimited"}.get(
                meta["delimiter"], "delimited")
    if rows:
        flash(f"Imported {len(rows)} holding{'s' if len(rows) != 1 else ''} "
              f"from a {kind} file.", "ok")
    elif not problems:
        flash("No holdings found in that file.", "warn")
    for problem in problems[:12]:
        flash(problem, "warn")
    if len(problems) > 12:
        flash(f"...and {len(problems) - 12} more rows skipped.", "warn")

    return redirect(url_for("portfolio", pf=portfolio_id))


@app.route("/remove-expired", methods=["POST"])
def remove_expired():
    """
    Remove only contracts that are past expiry, from one list.

    Deliberately a separate, explicit action rather than something the refresh
    loop does on its own. How a contract closed — worthless, assigned, or sold
    early — is real P&L that only you know, and deleting the row would erase
    the record of it before you had written it down anywhere.
    """
    scope = request.form.get("scope", "watchlist")
    if scope not in ("watchlist", "portfolio"):
        flash("Unknown list.", "error")
        return redirect(url_for("index"))

    with db() as conn:
        if scope == "portfolio":
            _, current_id, _ = current_portfolio_state(conn, request.form.get("pf"))
            here = [r["symbol"] for r in conn.execute(
                "SELECT symbol FROM holdings WHERE portfolio_id = ?",
                (current_id,))]
        else:
            _, current_id, _ = current_watchlist_state(conn, request.form.get("wl"))
            here = [r["symbol"] for r in conn.execute(
                "SELECT symbol FROM watchlist "
                "WHERE watchlist_id = ? AND synthetic = 0",
                (current_id,))]
        gone = [s for s in here
                if (st := option_expiry.status(s)) and st["expired"]]
        if not gone:
            flash("Nothing expired in this list.", "warn")
            if scope == "portfolio":
                return redirect(url_for("portfolio", pf=current_id))
            return redirect(url_for("index", wl=current_id))
        if scope == "portfolio":
            conn.executemany(
                "DELETE FROM holdings WHERE portfolio_id = ? AND symbol = ?",
                [(current_id, s) for s in gone])
        else:
            conn.executemany(
                "DELETE FROM watchlist WHERE watchlist_id = ? AND symbol = ?",
                [(current_id, s) for s in gone])
    for s in gone:
        cleanup_signal_state(s, reason="expired")
    shown = ", ".join(sorted(set(gone))[:6])
    more = len(set(gone)) - 6
    flash(f"Removed {len(gone)} expired contract"
          f"{'' if len(gone) == 1 else 's'}: {shown}"
          f"{f' and {more} more' if more > 0 else ''}.", "ok")
    if scope == "portfolio":
        return redirect(url_for("portfolio", pf=current_id))
    return redirect(url_for("index", wl=current_id))


@app.route("/portfolio/remove-selected", methods=["POST"])
def portfolio_remove_selected():
    """
    Remove every ticked holding in one go.

    Holdings are keyed by row id, not symbol — the same symbol can be held
    more than once at different prices, and ticking one lot must not delete
    the others.
    """
    try:
        ids = [int(v) for v in request.form.getlist("ids")]
    except ValueError:
        flash("Bad selection.", "error")
        return redirect(url_for("portfolio"))
    with db() as conn:
        _, portfolio_id, _ = current_portfolio_state(conn, request.form.get("pf"))
    if not ids:
        flash("Nothing selected.", "error")
        return redirect(url_for("portfolio", pf=portfolio_id))

    marks = ",".join("?" * len(ids))
    with db() as conn:
        rows = conn.execute(
            f"SELECT id, symbol FROM holdings "
            f"WHERE portfolio_id = ? AND id IN ({marks})",
            [portfolio_id, *ids]).fetchall()
        found = [r["id"] for r in rows]
        symbols = {r["symbol"] for r in rows}
        conn.executemany("DELETE FROM holdings WHERE id = ?",
                         [(i,) for i in found])
    # Only after the deletes — a symbol held in another lot keeps its signal.
    for s in symbols:
        cleanup_signal_state(s)

    if found:
        shown = ", ".join(sorted(symbols)[:6]) + (
            f" and {len(symbols) - 6} more" if len(symbols) > 6 else "")
        flash(f"Removed {len(found)} holding{'' if len(found) == 1 else 's'}: "
              f"{shown}.", "ok")
    else:
        flash("None of the selected holdings still exist.", "error")
    params = {"pf": portfolio_id}
    if request.form.get("cls"):
        params["cls"] = request.form.get("cls")
    return redirect(url_for("portfolio", **params))


@app.route("/portfolio/remove/<int:holding_id>", methods=["POST"])
def portfolio_remove(holding_id):
    with db() as conn:
        _, portfolio_id, _ = current_portfolio_state(conn, request.form.get("pf"))
        row = conn.execute(
            "SELECT symbol FROM holdings WHERE portfolio_id = ? AND id = ?",
            (portfolio_id, holding_id)).fetchone()
        conn.execute(
            "DELETE FROM holdings WHERE portfolio_id = ? AND id = ?",
            (portfolio_id, holding_id))
    if row:
        cleanup_signal_state(row["symbol"])
    return redirect(request.referrer or url_for("portfolio", pf=portfolio_id))


# ---------------------------------------------------------------- routes: alerts
@app.route("/alerts")
def alerts_page():
    """
    Alerts for every asset class, with two independent filters: the transition
    filter (Buy → Hold, …) and an asset-class filter via ?cls=.
    """
    selected = (request.args.get("cls") or "all").lower()
    if selected not in CLASS_KEYS:
        selected = "all"

    cache: dict[str, str] = {}
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM alerts ORDER BY id DESC LIMIT 1000").fetchall()
        enabled = get_alert_filter(conn)
        apply_email = filter_applies_to_email(conn)
        rules = [{**a,
                  "on": alerts_on(conn, a["key"]),
                  "mode": email_mode(conn, a["key"]),
                  "tx": email_filter(conn, a["key"])} for a in ALERT_LISTS]
        window = alert_window_min(conn)
        digest_time = get_setting(conn, "daily_digest_time",
                                  daily_digest.DEFAULT_TIME)
        digest_last = get_setting(conn, "daily_digest_last", "")
        # Held wins over watched, matching how the email rules judge a
        # symbol. An underlying counts as held when a contract on it is held:
        # the money is in the contract, so labelling its alert "Watch list"
        # would misstate where the exposure is — and would not match the
        # rules that actually decided whether it emailed.
        held = {r["symbol"] for r in conn.execute(
            "SELECT DISTINCT symbol FROM holdings")}
        held |= {p["root"] for s in held
                 if (p := option_symbol.parse(s)) is not None}
        tagged = [{**dict(a),
                   "asset_class": class_of(conn, a["symbol"], cache),
                   "source": "portfolio" if a["symbol"] in held else "watchlist",
                   "source_label": "Portfolio" if a["symbol"] in held
                                   else "Watch list"}
                  for a in rows]

    # Class counts are taken after the transition filter, so a chip's number
    # always matches what clicking it shows.
    by_transition = [a for a in tagged
                     if transition_key(a["from_signal"], a["to_signal"]) in enabled]
    def class_tally(items):
        out: dict[str, int] = {}
        for a in items:
            out[a["asset_class"]] = out.get(a["asset_class"], 0) + 1
        return out

    src = (request.args.get("src") or "all").lower()
    if src not in ("all",) + tuple(ALERT_LIST_KEYS):
        src = "all"
    # Source counts come after the transition filter but before the class
    # filter, so each pill's number matches what clicking it shows.
    source_counts = {"all": len(by_transition)}
    for k in ALERT_LIST_KEYS:
        source_counts[k] = sum(1 for a in by_transition if a["source"] == k)
    by_source = [a for a in by_transition if src == "all" or a["source"] == src]

    shown = [a for a in by_source
             if selected == "all" or a["asset_class"] == selected]
    for a in shown:
        a["class_label"] = CLASS_LABELS.get(a["asset_class"],
                                            a["asset_class"].title())

    return render_template("alerts.html", alerts=shown,
                           hidden=len(rows) - len(by_transition),
                           class_hidden=len(by_source) - len(shown),
                           src=src, source_counts=source_counts,
                           position_alerts=[dict(r) for r in conn.execute(
                               """SELECT symbol, kind, detail, positions,
                                         gain, created_at FROM position_alerts
                                  ORDER BY created_at DESC, id DESC
                                  LIMIT 25""")],
                           payoffs=alert_payoffs(conn),
                           payoff_min=alert_outcomes.MIN_SAMPLES,
                           expiry_alerts=[dict(r) for r in conn.execute(
                               """SELECT symbol, rung, dte, moneyness,
                                         created_at FROM expiry_alerts
                                  ORDER BY created_at DESC, dte LIMIT 25""")],
                           sources=ALERT_LISTS, window=window,
                           modes=EMAIL_MODES, digest_time=digest_time,
                           digest_last=digest_last,
                           transitions=ALL_TRANSITIONS, enabled=enabled,
                           apply_email=apply_email, rules=rules,
                           filters=class_filters(class_tally(by_source)),
                           selected=selected, total_alerts=len(by_transition),
                           unread=unread_count(), active_tab="alerts",
                           refresh_minutes=REFRESH_MINUTES)


@app.route("/alerts/rules", methods=["POST"])
def alerts_rules():
    """Save the per-list email rules from the Alerts tab."""
    with db() as conn:
        for a in ALERT_LISTS:
            k = a["key"]
            set_setting(conn, f"email_on_{k}",
                        "1" if request.form.get(f"on_{k}") else "0")
            mode = request.form.get(f"mode_{k}")
            if mode in EMAIL_MODE_KEYS:
                set_setting(conn, f"email_mode_{k}", mode)
            chosen = [v for v in request.form.getlist(f"tx_{k}")
                      if v in ALL_TRANSITION_KEYS]
            set_setting(conn, f"email_filter_{k}", ",".join(chosen))
        try:
            win = max(0, min(1440, int(request.form.get("window") or 0)))
        except ValueError:
            win = 90
        set_setting(conn, "alert_window_min", str(win))
        raw = (request.form.get("digest_time") or "").strip()
        if daily_digest.valid_time(raw):
            set_setting(conn, "daily_digest_time", raw)
        # else keep the stored time rather than one the schedule would ignore
    flash("Email alert rules saved.", "ok")
    return redirect(url_for("alerts_page"))


@app.route("/settings/daily-digest", methods=["POST"])
def settings_daily_digest():
    """
    Set the hour the digest goes out, or send one now.

    The per-list Immediate/Daily choice lives on the Alerts tab beside the
    transition filters it interacts with; only the schedule is set here, next
    to the other scheduled mail.
    """
    if request.form.get("action") == "test":
        status = send_daily_digest(force=True)
        flash(f"Daily digest: {status}.",
              "error" if status.startswith("failed") else "ok")
        return redirect(url_for("settings_page"))
    raw = (request.form.get("time") or "").strip()
    if not daily_digest.valid_time(raw):
        flash("Give the time as HH:MM, for example 09:00.", "error")
        return redirect(url_for("settings_page"))
    on = "1" if request.form.get("on") else "0"
    with db() as conn:
        set_setting(conn, "daily_digest_time", raw)
        set_setting(conn, "daily_digest_on", on)
    flash(f"Morning report {'on' if on == '1' else 'off'} "
          f"— {raw} New York time.", "ok")
    return redirect(url_for("settings_page"))


@app.route("/alerts/digest/send", methods=["POST"])
def alerts_digest_send():
    """Send the digest now — the only way to see one without waiting a day."""
    status = send_daily_digest(force=True)
    flash(f"Daily digest: {status}.",
          "error" if status.startswith("failed") else "ok")
    return redirect(url_for("alerts_page"))


@app.route("/alerts/filter", methods=["POST"])
def set_alert_filter():
    selected = [k for k in request.form.getlist("transition")
                if k in ALL_TRANSITION_KEYS]
    with db() as conn:
        set_setting(conn, "alert_filter", ",".join(selected))
        set_setting(conn, "alert_filter_emails",
                    "1" if request.form.get("apply_email") else "0")
    return redirect(url_for("alerts_page"))


@app.route("/alerts/toggle-all", methods=["POST"])
def toggle_all_email_alerts():
    """
    Turn the per-symbol email switch on or off for a whole list at once.

    Applies to the rows currently shown, so a class-filtered view toggles only
    that class — the same rule the Remove All checkbox follows. Preferences
    are per symbol, so a portfolio held in several lots is one switch.
    """
    scope = (request.form.get("scope") or "watchlist").lower()
    if scope not in ("watchlist", "portfolio"):
        scope = "watchlist"
    want_on = request.form.get("on") == "1"
    cls = (request.form.get("cls") or "").lower()

    with db() as conn:
        if scope == "watchlist":
            _, current_id, _ = current_watchlist_state(conn, request.form.get("wl"))
            rows = conn.execute(
                "SELECT DISTINCT symbol, asset_class FROM watchlist "
                "WHERE watchlist_id = ? AND synthetic = 0",
                (current_id,)).fetchall()
        else:
            _, current_id, _ = current_portfolio_state(conn, request.form.get("pf"))
            rows = conn.execute(
                "SELECT DISTINCT symbol, asset_class FROM holdings "
                "WHERE portfolio_id = ?",
                (current_id,)).fetchall()
        symbols = [r["symbol"] for r in rows
                   if not cls or (r["asset_class"] or classify(r["symbol"])) == cls]
        conn.executemany(
            "INSERT INTO alert_prefs (symbol, email_enabled) VALUES (?, ?) "
            "ON CONFLICT(symbol) DO UPDATE SET email_enabled=excluded.email_enabled",
            [(s, 1 if want_on else 0) for s in symbols])

    where = CLASS_LABELS.get(cls, cls).lower() if cls else "shown"
    flash(f"Email alerts turned {'on' if want_on else 'off'} for "
          f"{len(symbols)} {where} {scope} symbol"
          f"{'' if len(symbols) == 1 else 's'}.", "ok")
    if scope == "watchlist":
        return redirect(request.referrer or url_for("index", wl=current_id))
    return redirect(request.referrer or url_for("portfolio", pf=current_id))


@app.route("/alerts/toggle/<symbol>", methods=["POST"])
def toggle_email_alerts(symbol):
    symbol = norm_symbol(symbol)
    with db() as conn:
        current = email_alerts_enabled(conn, symbol)
        conn.execute(
            "INSERT INTO alert_prefs (symbol, email_enabled) VALUES (?, ?) "
            "ON CONFLICT(symbol) DO UPDATE SET email_enabled=excluded.email_enabled",
            (symbol, 0 if current else 1),
        )
    return redirect(request.referrer or url_for("portfolio"))


@app.route("/alerts/read", methods=["POST"])
def mark_alerts_read():
    with db() as conn:
        conn.execute("UPDATE alerts SET read = 1 WHERE read = 0")
    return redirect(request.referrer or url_for("alerts_page"))


# ---------------------------------------------------------------- routes: screener
# Classes whose price history is too short (or that have no price series at
# all) for the WTA engine. Charted honestly rather than hidden.
NO_SIGNAL_CLASSES = {
    "option": ("Option contracts list only weeks or months before expiry — far "
               "less than the ~65 bars the WTA engine needs to warm up — so "
               "these chart as plain price bars with no signal."),
    "economy": ("Economic series are statistical releases, not a price series, "
                "so they have no candlestick chart or WTA signal."),
}


@app.route("/screener")
def screener():
    """
    Chart any symbol — it does NOT have to be on the watch list. Untracked
    symbols are charted live from the history API; the header stats are then
    filled in by the chart response rather than from the database.

    The asset-class pills filter the tracked-symbol picker and offer that
    class's market basket, so you can flip between charts inside a class
    without knowing the tickers.
    """
    symbol = norm_symbol(request.args.get("symbol"))
    selected = (request.args.get("cls") or "all").lower()
    if selected not in CLASS_KEYS:
        selected = "all"

    # A link can ask for a timeframe without changing the stored one. The
    # Options 5m screen sends ?tf=5m so its rows open on the chart they were
    # found on; clicking one should not silently repoint every other chart in
    # the app at five minutes.
    want_tf = (request.args.get("tf") or "").lower()
    override_tf = want_tf if want_tf in market_data.TIMEFRAMES else None

    with db() as conn:
        _, watchlist_id, _ = current_watchlist_state(conn)
        rows = conn.execute(
            "SELECT symbol, asset_class FROM watchlist "
            "UNION SELECT symbol, asset_class FROM holdings ORDER BY symbol"
        ).fetchall()

        class_counts: dict[str, int] = {}
        symbols = []
        for r in rows:
            cls = r["asset_class"] or classify(r["symbol"])
            class_counts[cls] = class_counts.get(cls, 0) + 1
            if selected == "all" or cls == selected:
                symbols.append(r["symbol"])

        # Quick-switch chips: the market basket for the selected class, so a
        # class you own nothing in still has something to chart. Options have
        # no fixed basket — their chips come from a live chain instead.
        if selected == "option":
            chain = market_data.get_option_chain(
                (request.args.get("under") or "SPY").upper())
            calls = [c for c in (chain.get("calls") or []) if c.get("contract")]
            mid = len(calls) // 2
            basket = [{"symbol": c["contract"],
                       "name": f"{chain.get('symbol')} {chain.get('expiry')} "
                               f"call @ {c['strike']:.0f}"}
                      for c in calls[max(0, mid - 3):mid + 3]]
        elif selected not in ("all", "economy"):
            basket = [{"symbol": s, "name": n}
                      for s, n in market_data.basket_for(selected)]
        else:
            basket = []

        if not symbol:
            # Prefer a tracked symbol in the class; fall back to that class's
            # basket so picking "Futures" charts a future, not the old default.
            if symbols:
                symbol = symbols[0]
            elif basket:
                symbol = basket[0]["symbol"]
            elif rows:
                symbol = rows[0]["symbol"]
            else:
                symbol = ""

        state = conn.execute(
            "SELECT * FROM signal_state WHERE symbol = ?", (symbol,)).fetchone() \
            if symbol else None
        name_row = conn.execute(
            "SELECT name FROM watchlist WHERE watchlist_id = ? AND symbol = ? "
            "UNION SELECT name FROM holdings WHERE symbol = ? LIMIT 1",
            (watchlist_id, symbol, symbol)).fetchone() if symbol else None
        on_watchlist = conn.execute(
            "SELECT 1 FROM watchlist "
            "WHERE watchlist_id = ? AND symbol = ? AND synthetic = 0",
            (watchlist_id, symbol)).fetchone() is not None if symbol else False
        symbol_class = class_of(conn, symbol) if symbol else None
        suggestions = symbol_suggestions(conn, selected)

    return render_template(
        "screener.html", symbol=symbol, symbols=symbols, state=state,
        on_watchlist=on_watchlist, name=name_row["name"] if name_row else "",
        filters=class_filters(class_counts, CLASS_KEYS), selected=selected,
        basket=basket, symbol_class=symbol_class, suggestions=suggestions,
        symbol_example=asset_classes.SYMBOL_HINTS.get(selected, ("", ""))[0],
        symbol_hint=asset_classes.SYMBOL_HINTS.get(selected, ("", ""))[1],
        symbol_class_label=CLASS_LABELS.get(symbol_class, "") if symbol_class else "",
        no_signal_note=NO_SIGNAL_CLASSES.get(selected),
        unread=unread_count(), active_tab="screener",
        refresh_minutes=REFRESH_MINUTES,
        # Passed last so it wins over the context processor's stored value.
        **({"timeframe": override_tf} if override_tf else {}))


@app.route("/screener/add", methods=["POST"])
def screener_add():
    """Add the charted symbol to the active watch list, staying on the Screener."""
    symbol = norm_symbol(request.form.get("symbol"))
    if symbol:
        name, cls, verified = lookup_meta(symbol)
        with db() as conn:
            _, watchlist_id, _ = current_watchlist_state(conn, request.form.get("wl"))
            upsert_watchlist_symbol(conn, watchlist_id, symbol, name, cls, verified)
            promote_underlying(conn, symbol, watchlist_id)
        refresh_symbol(symbol)
    return redirect(url_for("screener", symbol=symbol))


@app.route("/api/history/<symbol>")
def api_history(symbol):
    """
    Daily OHLC + the WTA signal on every bar, for the Screener chart.

    All values are computed from real Yahoo daily bars by the same engine that
    drives the tables — nothing here is synthesized.
    """
    symbol = norm_symbol(symbol)
    bars_back = int(request.args.get("bars", 180))
    timeframe = (request.args.get("interval") or "1d").lower()
    if timeframe not in market_data.TIMEFRAMES:
        timeframe = market_data.DEFAULT_TIMEFRAME
    try:
        bars = fetch_daily_bars(symbol, timeframe)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400

    # Short-history instruments have real price bars but not the ~65 the WTA
    # engine needs to warm up. Chart the price rather than refusing, and say
    # plainly that there is no signal.
    #
    # Option contracts are refused outright, not for want of bars but because
    # the answer would be untrustworthy — the same refusal the tables make.
    # Charting a contract with signal arrows on it while its row in the
    # Portfolio says the signal comes from the underlying would be the app
    # contradicting itself on the same fact.
    result = None
    signal_note = None
    try:
        if option_symbol.is_option(symbol):
            raise NoContractSignal(
                f"signal comes from {option_symbol.parse(symbol)['root']} — "
                "an option's price series is too short and thin to trend")
        result = analyze_symbol(symbol, bars)
    except Exception as exc:
        signal_note = str(exc)

    hist = (result.history if result is not None else bars).tail(bars_back)
    out = []
    prev_signal = None
    intraday = timeframe != "1d"
    for ts, row in hist.iterrows():
        if intraday and hasattr(ts, "strftime"):
            date = ts.strftime("%Y-%m-%d %H:%M")
        elif hasattr(ts, "date"):
            date = ts.date().isoformat()
        else:
            date = str(ts)
        signal = row["signal"] if result is not None else None
        out.append({
            "date": date,
            "open": float(row["Open"]), "high": float(row["High"]),
            "low": float(row["Low"]), "close": float(row["Close"]),
            "volume": float(row.get("Volume", 0) or 0),
            "signal": signal,
            "changed": (result is not None and prev_signal is not None
                        and signal != prev_signal),
        })
        prev_signal = signal

    # Track record and earnings ride along with the chart payload so the page
    # makes one request, and so untracked symbols get them too.
    with db() as conn:
        want_tr = feature_on(conn, "feature_track_record")
        want_earn = feature_on(conn, "feature_earnings")
    cls = classify(symbol)
    record = None
    # Episodes are only meaningful on daily bars — the stored signal history
    # and every stat derived from it are computed on the daily timeframe.
    if want_tr and result is not None:
        if intraday:
            # Episodes are only meaningful on the daily timeframe — that is the
            # signal the watch list, alerts and screeners all use. Say so
            # rather than silently dropping the strip.
            record = {"intraday": True}
        else:
            try:
                record = track_record.analyze(result.history)
            except Exception:
                record = None
    earn = (earnings.badge(earnings.merged(symbol, cls, allow_fetch=True))
            if want_earn else None)

    # For a contract, the signal that does exist — the underlying's — so the
    # page can point at it rather than leaving a dead end.
    under = None
    if option_symbol.is_option(symbol):
        with db() as conn:
            under = underlying_of(conn, symbol)

    return jsonify({
        "symbol": symbol,
        "bars": out,
        "track_record": record,
        "earnings": earn,
        "current_signal": result.signal if result else None,
        "trend": result.trend if result else None,
        "signal_since": str(result.signal_since) if result else None,
        "has_signal": result is not None,
        "signal_note": signal_note,
        "underlying": under,
        "asset_class": classify(symbol),
        "bar_source": bars.attrs.get("bar_source", "Yahoo"),
        "interval": timeframe,
        "intraday": intraday,
        "available": len(bars),
    })


# ---------------------------------------------------------------- routes: api
@app.route("/api/portfolio")
def api_portfolio():
    with db() as conn:
        _, watchlist_id, _ = current_watchlist_state(conn, request.args.get("wl"))
        rows = conn.execute(
            """SELECT w.symbol, w.name, s.signal, s.trend, s.st_trend, s.price,
                      s.bar_date, s.signal_since, s.price_at_signal, s.change_pct,
                      s.price_source, s.quote_time, s.day_change_pct,
                      s.rsi, s.adx, s.confidence, s.error, s.updated_at
                 FROM watchlist w
            LEFT JOIN signal_state s ON s.symbol = w.symbol
                WHERE w.watchlist_id = ?
                  AND w.synthetic = 0
             ORDER BY w.symbol""",
            (watchlist_id,)).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/holdings")
def api_holdings():
    with db() as conn:
        _, portfolio_id, _ = current_portfolio_state(conn, request.args.get("pf"))
        rows = conn.execute(
            """SELECT h.id, h.symbol, h.name, h.shares, h.purchase_price,
                      h.purchase_date, h.multiplier,
                      s.signal, s.price, s.price_source,
                      s.quote_time, s.day_change_pct, s.confidence, s.updated_at
                 FROM holdings h
            LEFT JOIN signal_state s ON s.symbol = h.symbol
                WHERE h.portfolio_id = ?
             ORDER BY h.symbol, h.id""",
            (portfolio_id,)).fetchall()
    return jsonify([dict(r) for r in rows])


# ---------------------------------------------------------------- main
init_db()

if __name__ == "__main__":
    threading.Thread(target=background_refresher, daemon=True).start()
    # The 5-minute screen keeps its own clock; the 15-minute refresher would
    # leave it three bars behind.
    threading.Thread(target=screener5m_warmer, daemon=True).start()
    # Populate the market overview cache before the first dashboard hit.
    threading.Thread(target=market_data.warm_cache, daemon=True).start()
    # Resolve any asset classes still guessed from the symbol's shape.
    threading.Thread(target=reclassify_unverified, daemon=True).start()
    # PORT lets a second instance run alongside the usual one for testing.
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5001")), debug=False)
