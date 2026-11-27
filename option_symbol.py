"""
Option contract symbols — short form in, short form out, OCC only on the wire.

Yahoo identifies a contract by its OCC symbol, in which the strike is scaled by
1000 and zero-padded to eight digits:

    EXEL260918C00060000     root EXEL, expiry 2026-09-18, Call, strike $60

That padding is machine formatting, not something a person should have to type
or read. Throughout this app a contract is written the way a trader says it:

    EXEL260918C60           the same contract
    SPY251219P4.5           fractional strikes keep their decimal

Both forms are accepted anywhere a symbol is entered — pasting the OCC string
from a broker works — but the short form is what gets stored and displayed.
The padded form exists only inside `to_occ()`, at the moment of asking Yahoo
for data.

The root may contain digits (BRK-B style roots are hyphenated in Yahoo, and
some roots like `RIV21` exist), so the expiry is located by anchoring on the
six digits immediately before the C or P rather than by scanning left to right.
"""
from __future__ import annotations

import re
from datetime import date

# OCC: root, YYMMDD, C/P, 8-digit strike x1000.
OCC_RE = re.compile(r"^(?P<root>[A-Z][A-Z0-9.\-]{0,5}?)"
                    r"(?P<ymd>\d{6})(?P<cp>[CP])(?P<strike>\d{8})$")

# Short: same, but the strike is written plainly (60, 62.5, 0.5, 1250).
SHORT_RE = re.compile(r"^(?P<root>[A-Z][A-Z0-9.\-]{0,5}?)"
                      r"(?P<ymd>\d{6})(?P<cp>[CP])"
                      r"(?P<strike>\d{1,7}(?:\.\d{1,3})?)$")


def _valid_ymd(ymd: str) -> bool:
    """A real calendar date, so a plain ticker with digits can't masquerade."""
    try:
        date(2000 + int(ymd[:2]), int(ymd[2:4]), int(ymd[4:6]))
        return True
    except ValueError:
        return False


def parse(symbol: str) -> dict | None:
    """
    Split either form into its parts, or None when it is not a contract.

    OCC is tried first: `EXEL260918C00060000` matches SHORT_RE too (an
    8-digit integer strike is a legal short strike), and the OCC reading is
    the right one for a string of exactly that shape.
    """
    if not symbol:
        return None
    s = symbol.strip().upper()

    m = OCC_RE.match(s)
    if m and _valid_ymd(m.group("ymd")):
        strike = int(m.group("strike")) / 1000.0
    else:
        m = SHORT_RE.match(s)
        if not m or not _valid_ymd(m.group("ymd")):
            return None
        strike = float(m.group("strike"))

    ymd = m.group("ymd")
    return {
        "root": m.group("root"),
        "ymd": ymd,
        "expiry": f"20{ymd[:2]}-{ymd[2:4]}-{ymd[4:6]}",
        "cp": m.group("cp"),
        "right": "Call" if m.group("cp") == "C" else "Put",
        "strike": strike,
    }


def is_option(symbol: str) -> bool:
    return parse(symbol) is not None


def _strike_text(strike: float) -> str:
    """`60` not `60.0`; `62.5` keeps its decimal; trailing zeros are dropped."""
    text = f"{strike:.3f}".rstrip("0").rstrip(".")
    return text or "0"


def to_occ(symbol: str) -> str:
    """
    The padded form Yahoo wants. Returns the input unchanged when it is not a
    contract, so this is safe to call on every symbol at the fetch boundary.
    """
    p = parse(symbol)
    if p is None:
        return symbol.strip().upper() if symbol else symbol
    return f"{p['root']}{p['ymd']}{p['cp']}{int(round(p['strike'] * 1000)):08d}"


def to_short(symbol: str) -> str:
    """
    The form people type and read. Returns the input unchanged when it is not
    a contract, so it is safe as a blanket display filter.
    """
    p = parse(symbol)
    if p is None:
        return symbol.strip().upper() if symbol else symbol
    return f"{p['root']}{p['ymd']}{p['cp']}{_strike_text(p['strike'])}"


_NAME_STRIKE = re.compile(r"(\d+)\.(\d{3,})(?=\s|$)")


def tidy_name(name: str) -> str:
    """
    Trim the strike in a Yahoo option name to two decimals.

    Yahoo returns "AAPL Sep 2026 310.000 call". Options are quoted in cents,
    so the third decimal is never information — it is just noise in a column
    that has to stay narrow. Applied where the name is fetched rather than
    where it is drawn, so the tidy form is what gets stored.

    Only touches a decimal run of three or more, so a name that legitimately
    ends in two decimals is left alone.
    """
    if not name:
        return name
    return _NAME_STRIKE.sub(
        lambda m: f"{m.group(1)}.{m.group(2)[:2].ljust(2, '0')}", name)


def describe(symbol: str) -> str:
    """Human sentence for tooltips and names: 'EXEL $60 Call, expires 2026-09-18'."""
    p = parse(symbol)
    if p is None:
        return symbol
    return (f"{p['root']} ${_strike_text(p['strike'])} {p['right']}, "
            f"expires {p['expiry']}")


def build(root: str, ymd: str, cp: str, strike: float) -> str:
    """Short form from parts — the inverse of parse()."""
    return f"{root.upper()}{ymd}{cp.upper()}{_strike_text(float(strike))}"


def days_to_expiry(symbol: str) -> int | None:
    p = parse(symbol)
    if p is None:
        return None
    return (date.fromisoformat(p["expiry"]) - date.today()).days
