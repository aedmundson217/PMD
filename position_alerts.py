"""
Exit alerts about positions, not about symbols.

A signal alert says a trend changed. A position alert says *the thing you own*
needs a decision — and those are not the same event, because one symbol's flip
can implicate twelve contracts held at different strikes and different dates.

Two triggers:

**Exit signal.** The symbol you hold — or, for a contract, its underlying —
crosses from buy-family into sell-family. This is the exit you asked for, and
it only became trustworthy once options stopped being signalled on their own
thin series and started carrying the underlying's signal.

**Too short to wait.** The exit above has a measured cost: across this book's
underlyings, the median buy-family episode runs about 19 trading bars, roughly
27 calendar days, and 67% of the contracts held have fewer days than that left.
For those, waiting for a sell transition means waiting past expiry — the alert
would arrive about a contract that no longer exists. So a contract whose days
to expiry are shorter than its own symbol's median episode is flagged once, on
the plain arithmetic that it cannot survive to its own exit signal.

The second trigger is what makes the first one honest. Shipping the exit
transition alone would have left two thirds of the option book with an exit
rule that structurally cannot fire in time, and nothing saying so.

Nothing here touches the database or the network.
"""
from __future__ import annotations

import option_symbol as osym

# Trading bars to calendar days. Five bars a week, so a bar is 1.4 days.
BARS_TO_DAYS = 7 / 5

# Used when a symbol has too few closed episodes to have a median of its own.
# Measured across this book's underlyings: 201 closed buy-family episodes,
# median 19 bars. A default drawn from the same population beats a round
# number picked for looking reasonable.
DEFAULT_EPISODE_BARS = 19

# Below this many closed episodes, a symbol's own median is noise and the
# population default is the better estimate.
MIN_EPISODES = 4


def is_sell_family(signal: str) -> bool:
    return "SELL" in (signal or "").upper()


def is_buy_family(signal: str) -> bool:
    return "BUY" in (signal or "").upper()


def exit_transition(from_signal: str, to_signal: str) -> bool:
    """
    A move out of the buy family into the sell family.

    HOLD is not an exit. A trend engine passes through HOLD constantly on its
    way somewhere, and treating that as "get out" would fire on noise — the
    Buy->Hold transition alone accounts for 10 of the 41 alerts in this book.
    """
    return is_buy_family(from_signal) and is_sell_family(to_signal)


def buy_family_record(by_signal: dict | None) -> dict | None:
    """
    Pool BUY and STRONG BUY into one record.

    `signal_state.tr_n` is the record for whatever signal the symbol carries
    *right now*, which for a symbol sitting on HOLD says nothing about how its
    buy signals behave — exactly the number this module needs. The per-signal
    breakdown is already stored in `tr_json`, so pool it rather than recompute
    anything: n-weighted, because two episodes and twenty should not count the
    same.
    """
    if not by_signal:
        return None
    parts = [(k, v) for k, v in by_signal.items()
             if "BUY" in k.upper() and (v or {}).get("n")]
    if not parts:
        return None
    total = sum(v["n"] for _, v in parts)

    def pooled(field):
        vals = [(v["n"], v.get(field)) for _, v in parts if v.get(field) is not None]
        if not vals:
            return None
        return sum(w * x for w, x in vals) / sum(w for w, _ in vals)

    return {"n": total, "avg_bars": pooled("avg_bars"),
            "avg_mfe": pooled("avg_mfe"), "avg_mae": pooled("avg_mae")}


def episode_bars(record: dict | None) -> tuple[int, bool]:
    """
    (median bars a buy-family signal lasts on this symbol, is_measured).

    Falls back to the population figure when the symbol has too little
    history of its own, and says which it used so the alert can be honest
    about where its number came from.
    """
    if not record:
        return DEFAULT_EPISODE_BARS, False
    n = record.get("n") or 0
    bars = record.get("avg_bars")
    if n >= MIN_EPISODES and bars:
        return int(round(bars)), True
    return DEFAULT_EPISODE_BARS, False


def too_short_to_wait(symbol: str, record: dict | None = None) -> dict | None:
    """
    A contract that expires before its own exit signal could plausibly arrive.

    Returns None for anything that is not an option, is already expired, or
    has time enough. The comparison is deliberately crude — a median against
    a deadline — because the claim is only that the contract cannot *typically*
    survive to its exit, not that it definitely will not.
    """
    p = osym.parse(symbol)
    if p is None:
        return None
    dte = osym.days_to_expiry(symbol)
    if dte is None or dte < 0:
        return None
    bars, measured = episode_bars(record)
    # Rounded before the comparison, not after. Comparing against 25.2 while
    # printing "~25d" produced a row reading "25d left vs ~25d", which reads
    # as a contradiction even though it was arithmetically right.
    need = round(bars * BARS_TO_DAYS)
    if dte >= need:
        return None
    return {
        "symbol": symbol,
        "root": p["root"],
        "dte": dte,
        "needs_days": need,
        "episode_bars": bars,
        "measured": measured,
    }


def describe_exit(sym: str, holdings: list[dict], from_signal: str,
                  to_signal: str) -> str:
    """One line naming what the flip actually implicates."""
    n = len(holdings)
    what = f"{n} position{'' if n == 1 else 's'}"
    if any(osym.is_option(h["symbol"]) for h in holdings):
        opts = sum(1 for h in holdings if osym.is_option(h["symbol"]))
        what = (f"{opts} contract{'' if opts == 1 else 's'}"
                if opts == n else f"{n} positions ({opts} contracts)")
    return f"{sym} {from_signal} → {to_signal} — {what}"


def build(sym: str, from_signal: str, to_signal: str, rows: list[dict],
          now_text: str) -> tuple[str, str]:
    """
    (subject, html) for one exit event.

    `rows` are the affected holdings, each with symbol, shares, cost, value,
    gain, gain_pct and (for contracts) dte.
    """
    total_cost = sum(r.get("cost") or 0 for r in rows)
    total_value = sum(r.get("value") or 0 for r in rows)
    gain = total_value - total_cost
    pct = (gain / total_cost * 100.0) if total_cost else 0.0

    body = ""
    for r in sorted(rows, key=lambda x: (x.get("dte") is None,
                                         x.get("dte") or 0)):
        dte = r.get("dte")
        left = "&mdash;" if dte is None else (
            f"<b style=\"color:#c62828\">{dte}d</b>" if dte <= 10 else f"{dte}d")
        g = r.get("gain")
        colour = "#2e7d32" if (g or 0) >= 0 else "#c62828"
        body += f"""
        <tr>
          <td style="font-weight:bold">{r['symbol']}</td>
          <td>{r.get('shares') or ''}</td>
          <td>{('%.2f' % r['cost']) if r.get('cost') is not None else '&mdash;'}</td>
          <td>{('%.2f' % r['value']) if r.get('value') is not None else '&mdash;'}</td>
          <td style="color:{colour};font-weight:bold">
            {('%+.2f' % g) if g is not None else '&mdash;'}
            {('(%+.1f%%)' % r['gain_pct']) if r.get('gain_pct') is not None else ''}</td>
          <td>{left}</td>
        </tr>"""

    subject = (f"Exit signal — {sym} {from_signal} → {to_signal} "
               f"({len(rows)} position{'' if len(rows) == 1 else 's'}, "
               f"{gain:+,.0f})")

    html = f"""<html><head><style>
body {{ font-family: Arial, sans-serif; margin: 20px; color:#222; }}
h2 {{ color:#c62828; border-bottom:2px solid #c62828; padding-bottom:8px; }}
table {{ border-collapse:collapse; width:100%; margin-top:10px; }}
th,td {{ padding:8px; text-align:left; border-bottom:1px solid #ddd; }}
th {{ background:#c62828; color:#fff; }}
.summary {{ background:#fff4f4; padding:15px; border-left:4px solid #c62828;
            margin:20px 0; }}
.note {{ color:#666; font-size:12px; margin-top:24px; }}
</style></head><body>
<h2>Exit signal &mdash; {sym}</h2>
<div class="summary">
  <p><strong>{now_text}</strong></p>
  <p><strong>{sym}</strong> moved <strong>{from_signal} &rarr;
     {to_signal}</strong>, out of the buy family.</p>
  <p><strong>Positions affected:</strong> {len(rows)} &nbsp;|&nbsp;
     <strong>cost:</strong> {total_cost:,.2f} &nbsp;|&nbsp;
     <strong>value:</strong> {total_value:,.2f} &nbsp;|&nbsp;
     <strong>unrealised:</strong> {gain:+,.2f} ({pct:+.1f}%)</p>
</div>
<table>
  <tr><th>Position</th><th>Qty</th><th>Cost</th><th>Value</th>
      <th>Unrealised</th><th>Days left</th></tr>
  {body}
</table>
<p class="note">
  One email per underlying, not per position &mdash; a symbol carrying twelve
  contracts would otherwise send twelve. Contract rows follow the
  underlying&rsquo;s signal, since an option&rsquo;s own price series is too
  short and thin for the engine to trend.
  <br><br>
  Sent by the Premium Market Dashboard. Turn this off under
  Settings &rarr; Position exit alerts.
</p>
</body></html>"""
    return subject, html
