"""
Expiry alerts for option contracts.

The signal engine reads daily bars. An option contract's bar series is short,
thin and gappy, so a signal computed on one is mostly noise — HPQ260918C30
flapped Hold/Strong Buy six times in three hours on 27 Aug, which is what the
repeat-mute default in app.py is calibrated against.

Expiry is the opposite kind of fact. It is arithmetic on a date that is fixed
the moment the contract is written, so an expiry alert fires exactly when it
should, every time, with no false positives to tune away. For a book that is
81% options by cost, it covers a loss mode the signal alerts cannot see: the
position does not drift down, it goes to zero on a known date.

Nothing here touches the database or the network. app.py supplies the symbols
and (for the moneyness flag) the underlying prices; this decides what is due.

Days are **calendar** days, matching how expiry is quoted everywhere else.
That is deliberately unlike the earnings calendar, which counts trading days:
"reports in 2 trading days" answers *when do I need to be ready*, whereas
"expires in 2 days" answers *how long does this contract still exist*, and a
contract very much continues to exist over a weekend.
"""
from __future__ import annotations

from datetime import date

import option_symbol as osym

# The rungs, in the order they fire. 0 is expiry morning itself.
LADDER = (10, 5, 2, 0)

# Inside this many days, a contract that is out of the money is flagged: it is
# running out of time to come back, and that is the shape of a total loss.
OTM_DAYS = 5

RUNG_COLOR = {10: "#1565c0", 5: "#ef6c00", 2: "#c62828", 0: "#b71c1c"}


def rung(dte: int | None) -> int | None:
    """
    The tightest rung a contract has reached, or None if it is still further
    out than the widest one.

    Deliberately *not* an exact match on the day. A contract that goes into a
    weekend at 6 days comes out at 4, and an exact-match ladder would skip its
    5-day warning entirely — which is the same silence that let four NOW
    contracts expire in this book without a word. Reaching a rung is enough;
    the caller dedupes on (symbol, rung) so it still says it only once.
    """
    if dte is None or dte < 0:
        return None
    reached = [r for r in LADDER if r >= dte]
    return min(reached) if reached else None


def rung_text(dte: int) -> str:
    """
    Says what is actually true today, not what the rung is called.

    A contract caught at 4 days on the 5-day rung must read "expires in 4
    days" — a warning that misstates the deadline it is warning about is
    worse than no warning.
    """
    if dte <= 0:
        return "expires TODAY"
    if dte == 1:
        return "expires TOMORROW"
    return f"expires in {dte} days"


def moneyness(parsed: dict, underlying: float | None) -> str | None:
    """
    ITM / ATM / OTM for a parsed contract, or None without a price.

    ATM is a 1% band around the strike, so a contract sitting on its strike is
    not reported as decisively either way.
    """
    if not parsed or underlying is None:
        return None
    strike = parsed["strike"]
    if strike <= 0:
        return None
    edge = strike * 0.01
    if abs(underlying - strike) <= edge:
        return "ATM"
    above = underlying > strike
    if parsed["cp"] == "C":
        return "ITM" if above else "OTM"
    return "OTM" if above else "ITM"


def status(symbol: str, underlying: float | None = None) -> dict | None:
    """
    Everything the UI and the mailer need about one contract, or None if the
    symbol is not an option at all.
    """
    p = osym.parse(symbol)
    if p is None:
        return None
    dte = osym.days_to_expiry(symbol)
    m = moneyness(p, underlying)
    # How far the underlying has to travel, as a percentage of the strike.
    # Signed toward profit: positive means the contract is already through
    # its strike, so a call at +3% and a put at +3% are both 3% in the money.
    away = None
    if underlying is not None and p["strike"] > 0:
        raw = (underlying - p["strike"]) / p["strike"] * 100.0
        away = raw if p["cp"] == "C" else -raw
    return {
        "symbol": symbol,
        "root": p["root"],
        "expiry": p["expiry"],
        "right": p["right"],
        "strike": p["strike"],
        "dte": dte,
        "expired": dte is not None and dte < 0,
        "rung": rung(dte),
        "moneyness": m,
        "pct_from_strike": away,
        "underlying_price": underlying,
        # The flag the ladder exists for: out of the money with days left.
        "at_risk": bool(m == "OTM" and dte is not None and 0 <= dte <= OTM_DAYS),
    }


def sweep(symbols, prices: dict | None = None) -> list[dict]:
    """
    Contracts standing on a rung today, soonest expiry first.

    `prices` maps an underlying root to its last price, and is optional —
    without it the rows simply carry no moneyness, and the ladder still fires.
    """
    prices = prices or {}
    out = []
    for s in symbols:
        st = status(s, prices.get(osym.parse(s)["root"]) if osym.parse(s) else None)
        if st and st["rung"] is not None:
            out.append(st)
    out.sort(key=lambda r: (r["dte"], r["symbol"]))
    return out


def roots_needing_price(symbols) -> set[str]:
    """
    Underlyings worth quoting for the moneyness flag.

    Only contracts inside the OTM window need one, so this is a handful of
    quotes rather than one per contract held.
    """
    out = set()
    for s in symbols:
        p = osym.parse(s)
        if not p:
            continue
        dte = osym.days_to_expiry(s)
        if dte is not None and 0 <= dte <= OTM_DAYS:
            out.add(p["root"])
    return out


def describe(st: dict) -> str:
    """One line for a row: 'HPQ 30 Call · expires in 5 days · OTM'."""
    bits = [f"{st['root']} {st['strike']:g} {st['right']}",
            rung_text(st["dte"])]
    if st["moneyness"]:
        bits.append(st["moneyness"])
    return " · ".join(bits)


def build(rows: list[dict], expired: list[dict], now_text: str
          ) -> tuple[str, str]:
    """(subject, html). Called only when there is something to say."""
    at_risk = [r for r in rows if r["at_risk"]]
    today = [r for r in rows if r["dte"] == 0]
    head = f"{len(rows)} expiring"
    if today:
        head = f"{len(today)} expiring TODAY, {len(rows) - len(today)} upcoming"
    subject = f"Option expiry — {head}"
    if at_risk:
        subject += f", {len(at_risk)} out of the money"

    body = ""
    for r in rows:
        colour = RUNG_COLOR.get(r["rung"], "#555")
        risk = ('<b style="color:#b71c1c">out of the money</b>'
                if r["at_risk"] else (r["moneyness"] or "&mdash;"))
        body += f"""
        <tr>
          <td style="font-weight:bold">{r['symbol']}</td>
          <td>{r['root']} {r['strike']:g} {r['right']}</td>
          <td style="color:{colour};font-weight:bold">
            {rung_text(r['dte'])}</td>
          <td>{r['expiry']}</td>
          <td>{risk}</td>
        </tr>"""

    stale = ""
    if expired:
        rowsx = "".join(
            f"<li><b>{e['symbol']}</b> &mdash; expired {e['expiry']}"
            f" ({-e['dte']} days ago)</li>" for e in expired)
        stale = f"""
<div class="stale">
  <p><strong>Still in your book, already expired:</strong></p>
  <ul>{rowsx}</ul>
  <p>These are no longer priced or signalled. Remove them from the Portfolio
     or Watch List when you have recorded how they closed.</p>
</div>"""

    html = f"""<html><head><style>
body {{ font-family: Arial, sans-serif; margin: 20px; color:#222; }}
h2 {{ color:#1890ff; border-bottom:2px solid #1890ff; padding-bottom:8px; }}
table {{ border-collapse:collapse; width:100%; margin-top:10px; }}
th,td {{ padding:8px; text-align:left; border-bottom:1px solid #ddd; }}
th {{ background:#1890ff; color:#fff; }}
.summary {{ background:#e6f7ff; padding:15px; border-left:4px solid #1890ff;
            margin:20px 0; }}
.stale {{ background:#fff4f4; padding:12px 15px; border-left:4px solid #c62828;
          margin:20px 0; }}
.note {{ color:#666; font-size:12px; margin-top:24px; }}
</style></head><body>
<h2>Option expiry</h2>
<div class="summary">
  <p><strong>{now_text}</strong></p>
  <p><strong>Expiring today:</strong> {len(today)} &nbsp;|&nbsp;
     <strong>on the ladder:</strong> {len(rows)} &nbsp;|&nbsp;
     <strong>out of the money inside {OTM_DAYS} days:</strong> {len(at_risk)}</p>
</div>
<table>
  <tr><th>Symbol</th><th>Contract</th><th>Expiry</th><th>Date</th>
      <th>Moneyness</th></tr>
  {body}
</table>
{stale}
<p class="note">
  Alerts fire at {', '.join(str(d) for d in LADDER[:-1])} days and on expiry
  morning, once per contract per rung. Days are calendar days, as expiry is
  quoted. Moneyness is measured against the underlying's last price and is
  shown only for contracts inside {OTM_DAYS} days.
  <br><br>
  Sent by the Premium Market Dashboard. Turn this off under
  Settings &rarr; Option expiry alerts.
</p>
</body></html>"""
    return subject, html
