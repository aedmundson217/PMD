"""
Delimited-file import for the Premium Market Dashboard.

Handles the shapes people actually paste out of a broker or a spreadsheet:
comma, pipe or tab delimited; with or without a header row; column order in
any arrangement when a header names them; prices written as "$1,600.47";
dates in ISO or US style.

Two entry points:

    parse_holdings(text)  -> (rows, problems, meta)   Portfolio import
    parse_symbols(text)   -> (rows, problems, meta)   Watch list import

Nothing here touches the database. Every row that cannot be used is reported
in `problems` with its line number and the reason, so an import never drops
part of a file silently — that matters most for holdings, where a skipped row
is a missing position.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime

import option_symbol

MAX_ROWS = 5000

# Header aliases, matched after lower-casing and stripping punctuation.
SYMBOL_KEYS = {"symbol", "ticker", "sym", "stock", "security", "instrument"}
SHARES_KEYS = {"shares", "share", "qty", "quantity", "units", "unit",
               "position", "size", "amount"}
PRICE_KEYS = {"price", "buyprice", "purchaseprice", "cost", "costbasis",
              "avgprice", "averageprice", "unitcost", "costpershare",
              "avgcost", "averagecost", "entryprice", "paid"}
DATE_KEYS = {"date", "buydate", "purchasedate", "acquired", "dateacquired",
             "tradedate", "opened", "entrydate"}
NAME_KEYS = {"name", "company", "description", "companyname"}

DATE_FORMATS = [
    "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d", "%m-%d-%Y",
    "%d-%b-%Y", "%d %b %Y", "%b %d %Y", "%b %d, %Y", "%Y%m%d",
]

# Deliberately permissive — the same character set the add-symbol form accepts,
# which covers tickers, futures (=F), forex (=X), indices (^) and OCC options.
SYMBOL_RE = re.compile(r"^[A-Za-z0-9.\-^=]{1,21}$")


def _norm(s: str) -> str:
    """Header cell -> comparable key: lowercase, letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def sniff_delimiter(text: str) -> str:
    """
    Pick the delimiter from the first non-empty line.

    Pipe is tested before comma on purpose: a pipe-delimited export often has
    commas inside company names, and guessing comma there would shred it.
    """
    line = next((l for l in text.splitlines() if l.strip()), "")
    for d in ("|", "\t", ";"):
        if d in line:
            return d
    return ","


def parse_number(raw: str) -> float | None:
    """'$1,600.47' -> 1600.47. Returns None when it isn't a number."""
    if raw is None:
        return None
    s = str(raw).strip().replace("$", "").replace(",", "").replace(" ", "")
    s = s.replace("%", "")
    if not s:
        return None
    # (12.34) is accounting notation for a negative
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        return float(s)
    except ValueError:
        return None


def parse_date(raw: str) -> str | None:
    """Any common date spelling -> 'YYYY-MM-DD'. None when unparseable."""
    s = (raw or "").strip().strip('"')
    if not s:
        return None
    s = s.split(" ")[0] if " " in s and "/" in s or "-" in s and " " in s else s
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _read(text: str):
    """Rows of trimmed cells, paired with their 1-based line number."""
    delim = sniff_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delim, skipinitialspace=True)
    rows = []
    for n, cells in enumerate(reader, start=1):
        cells = [(c or "").strip().strip('"') for c in cells]
        if any(cells):
            rows.append((n, cells))
    return rows, delim


def _header_map(cells: list[str]) -> dict[str, int] | None:
    """
    Column index per field if this row looks like a header, else None.

    A row is a header when it names a symbol column and at least one other
    known field — enough to rule out a data row that happens to start with a
    ticker called "NAME".
    """
    found: dict[str, int] = {}
    for i, cell in enumerate(cells):
        key = _norm(cell)
        if key in SYMBOL_KEYS and "symbol" not in found:
            found["symbol"] = i
        elif key in SHARES_KEYS and "shares" not in found:
            found["shares"] = i
        elif key in PRICE_KEYS and "price" not in found:
            found["price"] = i
        elif key in DATE_KEYS and "date" not in found:
            found["date"] = i
        elif key in NAME_KEYS and "name" not in found:
            found["name"] = i
    if "symbol" in found and len(found) > 1:
        return found
    return None


def _valid_symbol(s: str) -> bool:
    return bool(s) and bool(SYMBOL_RE.match(s))


# ---------------------------------------------------------------- holdings
def parse_holdings(text: str):
    """
    Parse a holdings file.

    Returns (rows, problems, meta) where each row is
    {symbol, shares, price, date, name} — `date` may be None, meaning the
    caller should default it. Positional order without a header is
    symbol, shares, price, date.
    """
    raw_rows, delim = _read(text)
    problems: list[str] = []
    meta = {"delimiter": delim, "header": False, "lines": len(raw_rows)}
    if not raw_rows:
        return [], ["The file is empty."], meta

    cols = _header_map(raw_rows[0][1])
    if cols:
        meta["header"] = True
        raw_rows = raw_rows[1:]
    else:
        cols = {"symbol": 0, "shares": 1, "price": 2, "date": 3}

    def cell(cells, key):
        i = cols.get(key)
        return cells[i] if i is not None and i < len(cells) else ""

    out = []
    for line_no, cells in raw_rows[:MAX_ROWS]:
        symbol = option_symbol.to_short(cell(cells, "symbol").upper())
        if not symbol:
            continue
        if not _valid_symbol(symbol):
            problems.append(f"line {line_no}: '{symbol[:24]}' is not a valid symbol")
            continue

        shares = parse_number(cell(cells, "shares"))
        price = parse_number(cell(cells, "price"))
        if shares is None or price is None:
            missing = "shares" if shares is None else "buy price"
            problems.append(f"line {line_no} ({symbol}): missing or unreadable {missing}")
            continue
        if shares <= 0 or price <= 0:
            problems.append(f"line {line_no} ({symbol}): shares and buy price must be greater than zero")
            continue

        raw_date = cell(cells, "date")
        date = parse_date(raw_date)
        if raw_date and not date:
            problems.append(f"line {line_no} ({symbol}): date '{raw_date[:20]}' not understood — used today instead")

        out.append({"symbol": symbol, "shares": shares, "price": price,
                    "date": date, "name": cell(cells, "name")})

    if len(raw_rows) > MAX_ROWS:
        problems.append(f"stopped after {MAX_ROWS} rows")
    return out, problems, meta


# ---------------------------------------------------------------- symbols
def parse_symbols(text: str):
    """
    Parse a watch-list file: one symbol per line, optional name in the next
    column. Returns (rows, problems, meta) with rows of {symbol, name}.
    """
    raw_rows, delim = _read(text)
    problems: list[str] = []
    meta = {"delimiter": delim, "header": False, "lines": len(raw_rows)}
    if not raw_rows:
        return [], ["The file is empty."], meta

    cols = _header_map(raw_rows[0][1])
    if cols:
        meta["header"] = True
        raw_rows = raw_rows[1:]
    elif _norm(raw_rows[0][1][0]) in SYMBOL_KEYS:
        # Header naming only the symbol column, e.g. a bare "Symbol" line.
        meta["header"] = True
        raw_rows = raw_rows[1:]
        cols = {"symbol": 0, "name": 1}
    else:
        cols = {"symbol": 0, "name": 1}

    def cell(cells, key):
        i = cols.get(key)
        return cells[i] if i is not None and i < len(cells) else ""

    out, seen = [], set()
    for line_no, cells in raw_rows[:MAX_ROWS]:
        symbol = option_symbol.to_short(cell(cells, "symbol").upper())
        if not symbol:
            continue
        if not _valid_symbol(symbol):
            problems.append(f"line {line_no}: '{symbol[:24]}' is not a valid symbol")
            continue
        if symbol in seen:
            continue
        seen.add(symbol)
        out.append({"symbol": symbol, "name": cell(cells, "name")})

    if len(raw_rows) > MAX_ROWS:
        problems.append(f"stopped after {MAX_ROWS} rows")
    return out, problems, meta
