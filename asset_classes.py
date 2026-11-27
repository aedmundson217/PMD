"""
Asset classes for the Premium Market Dashboard.

Nine classes, every one of them served by a free source:

  | Class    | Data source                                        |
  |----------|----------------------------------------------------|
  | stock    | Yahoo Finance daily bars                           |
  | fund     | Yahoo Finance (ETFs + mutual funds)                |
  | futures  | Yahoo Finance continuous contracts (`=F`)          |
  | forex    | Yahoo Finance pairs (`=X`)                         |
  | crypto   | Coinbase public API spot + Yahoo history           |
  | index    | Yahoo Finance indices (`^`)                        |
  | bond     | Yahoo Finance treasury yields (`^TNX`…) + bond ETFs|
  | economy  | FRED CSV endpoint (no key)                         |
  | option   | Yahoo Finance option chains                        |

`classify()` decides which class a symbol belongs to. Yahoo's own `quoteType`
is authoritative when we have it (it is fetched once when a symbol is added);
otherwise the symbol's shape decides. Treasury yields and bond funds are pulled
out of "index"/"fund" explicitly, since Yahoo has no bond quoteType.
"""

from __future__ import annotations

import re

import option_symbol

# (key, label, holdable) — `economy` is a market view, not something you hold.
CLASSES = [
    ("stock",   "Stocks",   True),
    ("fund",    "Funds",    True),
    ("futures", "Futures",  True),
    ("forex",   "Forex",    True),
    ("crypto",  "Crypto",   True),
    ("index",   "Indices",  True),
    ("bond",    "Bonds",    True),
    ("economy", "Economy",  False),
    ("option",  "Options",  True),
]
CLASS_KEYS = [k for k, _, _ in CLASSES]
CLASS_LABELS = {k: label for k, label, _ in CLASSES}
HOLDABLE = [k for k, _, holdable in CLASSES if holdable]

# OCC contract symbols, e.g. AAPL260803C00335000
# Contracts are recognised in both the padded OCC form and the short form
# people actually type (EXEL260918C60). option_symbol.parse() owns the rules,
# including rejecting impossible expiry dates.
OPTION_RE = re.compile(r"^[A-Z]{1,6}\d{6}[CP]\d{8}$")
CRYPTO_RE = re.compile(r"^[A-Z0-9]{1,10}-(USD|USDT|USDC|EUR|GBP)$")
FOREX_RE = re.compile(r"^[A-Z]{6}=X$")

# Treasury yield indices and the common bond funds. Yahoo reports these as
# INDEX / ETF, so without this list they would land in the wrong bucket.
BOND_SYMBOLS = {
    "^IRX", "^FVX", "^TNX", "^TYX",
    "TLT", "IEF", "SHY", "AGG", "BND", "BNDX", "LQD", "HYG", "JNK",
    "TIP", "MUB", "EMB", "GOVT", "BIL", "SHV", "VCIT", "VCSH", "SCHZ",
}

QUOTE_TYPE_MAP = {
    "EQUITY": "stock",
    "ETF": "fund",
    "MUTUALFUND": "fund",
    "FUTURE": "futures",
    "CURRENCY": "forex",
    "CRYPTOCURRENCY": "crypto",
    "INDEX": "index",
    "OPTION": "option",
}


def classify(symbol: str, quote_type: str | None = None) -> str:
    """Best-known class for a symbol. Never raises; defaults to 'stock'."""
    s = (symbol or "").strip().upper()
    if not s:
        return "stock"

    # Shape wins where it is unambiguous — these can't be anything else.
    if s in BOND_SYMBOLS:
        return "bond"
    if option_symbol.is_option(s):
        return "option"
    if s.endswith("=F"):
        return "futures"
    if s.endswith("=X") or FOREX_RE.match(s):
        return "forex"
    if CRYPTO_RE.match(s):
        return "crypto"

    if quote_type:
        mapped = QUOTE_TYPE_MAP.get(quote_type.upper())
        if mapped:
            return mapped

    if s.startswith("^"):
        return "index"
    # 5-letter tickers ending in X are the US mutual fund convention (FXAIX).
    if len(s) == 5 and s.isalpha() and s.endswith("X"):
        return "fund"
    return "stock"


# ---------------------------------------------------------------- baskets
# What the Markets page shows for each class. Every symbol here was checked
# against Yahoo — none are placeholders.
BASKETS: dict[str, list[tuple[str, str]]] = {
    "stock": [
        ("AAPL", "Apple"), ("MSFT", "Microsoft"), ("NVDA", "NVIDIA"),
        ("AMZN", "Amazon"), ("GOOGL", "Alphabet"), ("META", "Meta Platforms"),
        ("TSLA", "Tesla"), ("JPM", "JPMorgan Chase"), ("XOM", "Exxon Mobil"),
        ("UNH", "UnitedHealth"), ("WMT", "Walmart"), ("LLY", "Eli Lilly"),
    ],
    "fund": [
        ("SPY", "SPDR S&P 500"), ("QQQ", "Invesco Nasdaq 100"),
        ("VTI", "Vanguard Total Market"), ("IWM", "iShares Russell 2000"),
        ("VXUS", "Vanguard Total Intl"), ("VNQ", "Vanguard Real Estate"),
        ("GLD", "SPDR Gold Shares"), ("SCHD", "Schwab US Dividend"),
        ("ARKK", "ARK Innovation"), ("FXAIX", "Fidelity 500 Index (mutual)"),
    ],
    "futures": [
        ("ES=F", "E-mini S&P 500"), ("NQ=F", "E-mini Nasdaq 100"),
        ("YM=F", "E-mini Dow"), ("RTY=F", "E-mini Russell 2000"),
        ("CL=F", "Crude Oil WTI"), ("NG=F", "Natural Gas"),
        ("GC=F", "Gold"), ("SI=F", "Silver"), ("HG=F", "Copper"),
        ("ZC=F", "Corn"), ("ZN=F", "10-Year T-Note"), ("ZB=F", "30-Year T-Bond"),
    ],
    "index": [
        ("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq Composite"),
        ("^DJI", "Dow Jones Industrial"), ("^RUT", "Russell 2000"),
        ("^VIX", "CBOE Volatility Index"), ("^NYA", "NYSE Composite"),
        ("^FTSE", "FTSE 100"), ("^GDAXI", "DAX"),
        ("^N225", "Nikkei 225"), ("^HSI", "Hang Seng"),
    ],
    "bond": [
        ("^IRX", "13-Week T-Bill Yield"), ("^FVX", "5-Year Treasury Yield"),
        ("^TNX", "10-Year Treasury Yield"), ("^TYX", "30-Year Treasury Yield"),
        ("SHY", "iShares 1-3Y Treasury"), ("IEF", "iShares 7-10Y Treasury"),
        ("TLT", "iShares 20+Y Treasury"), ("AGG", "iShares Core US Aggregate"),
        ("LQD", "iShares Investment Grade"), ("HYG", "iShares High Yield"),
        ("TIP", "iShares TIPS"), ("EMB", "iShares EM Bonds"),
    ],
    # forex and crypto baskets live in market_data.py, which also owns their
    # live-quote handling; they are wired in there.
}


# What a symbol looks like in each class, for the "Symbol" field's hint. The
# classes are open, not a fixed menu — anything Yahoo Finance knows will work
# and be classified automatically. These are the shapes, not a whitelist.
SYMBOL_HINTS = {
    "stock":   ("AAPL", "plain ticker"),
    "fund":    ("SPY", "ETF ticker, or a 5-letter mutual fund ending in X (FXAIX)"),
    "futures": ("ES=F", "continuous contract, suffix =F"),
    "forex":   ("EURUSD=X", "pair, suffix =X"),
    "crypto":  ("BTC-USD", "coin, suffix -USD"),
    "index":   ("^GSPC", "index, prefix ^"),
    "bond":    ("^TNX", "treasury yield with prefix ^, or a bond ETF such as TLT"),
    "option":  ("EXEL260918C60",
                "Contract: ticker + YYMMDD + C or P + strike, e.g. "
                "EXEL260918C60 = EXEL $60 call expiring 2026-09-18. "
                "Broker OCC symbols paste in fine and are shortened for you."),
    "economy": ("", "statistical series — not something you can hold"),
}


# ---------------------------------------------------------------- screeners
# Stock universe for the Screeners tab. The Markets basket (12 mega caps) is
# too small to screen against, so screening uses this wider list of liquid US
# names — one batched Yahoo request — plus whatever the user tracks.
SCREENER_STOCKS = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "AMD",
    "CRM", "ORCL", "ADBE", "NFLX", "INTC", "QCOM", "MU", "PLTR", "SHOP",
    "UBER", "COIN", "SQ", "PYPL", "JPM", "BAC", "GS", "MS", "WFC", "V", "MA",
    "AXP", "UNH", "LLY", "JNJ", "PFE", "MRK", "ABBV", "XOM", "CVX", "COP",
    "SLB", "OXY", "WMT", "COST", "HD", "MCD", "NKE", "SBUX", "DIS", "BA",
    "CAT", "DE", "GE", "F", "GM", "T", "VZ", "AMT", "LIN", "FCX", "NEM",
]

# Classes the screeners run over. Options (no signal history) and economy
# (not a price series) are excluded.
SCREENER_CLASSES = ["stock", "fund", "futures", "forex", "crypto", "index", "bond"]


# ---------------------------------------------------------------- economy
# Labor and price statistics from the Bureau of Labor Statistics public API
# (v1, no registration). One batched POST covers every series below and counts
# as a single query against the keyless daily limit.
#
# FRED was the obvious first choice and its CSV endpoint is genuinely keyless,
# but it rejects Python's TLS fingerprint — curl succeeds where requests and
# urllib both get reset. BLS answers Python directly, so that is what ships.
#
# (series_id, label, mode, unit, higher_is_better)
#   mode "level" shows the observation; "yoy" shows the year-over-year change,
#   which is the only meaningful read of a price index.
BLS_SERIES = [
    ("LNS14000000",    "Unemployment Rate",       "level", "%",      False),
    ("CUUR0000SA0",    "CPI Inflation (YoY)",     "yoy",   "%",      False),
    ("CUUR0000SA0L1E", "Core CPI (YoY)",          "yoy",   "%",      False),
    ("CES0000000001",  "Nonfarm Payrolls",        "level", "K jobs", True),
    ("CES0500000003",  "Avg Hourly Earnings",     "yoy",   "%",      True),
    ("LNS11300000",    "Labor Force Participation", "level", "%",    True),
]

# Market-based macro, priced live rather than surveyed — same Yahoo pipeline
# everything else uses.
ECON_MARKET = [
    ("^IRX", "13-Week T-Bill Yield", "%"),
    ("^FVX", "5-Year Treasury Yield", "%"),
    ("^TNX", "10-Year Treasury Yield", "%"),
    ("^TYX", "30-Year Treasury Yield", "%"),
    ("DX-Y.NYB", "US Dollar Index", ""),
    ("CL=F", "Crude Oil WTI", "$"),
    ("GC=F", "Gold", "$"),
]
