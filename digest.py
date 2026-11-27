"""
"What changed / what to do" — the morning card.

The rest of the Dashboard shows *state*: what everything is right now. This
shows *deltas*: what moved since you last looked, sized by what it is worth to
you, ordered so the item that costs the most money if ignored sits at the top.

Pure aggregation over tables the app already maintains — holdings,
signal_state and the alerts ledger. No network, no new computation, so it
renders with the rest of the page.

Four groups, in priority order:

  exits     holdings whose signal has turned Sell-family — real money, live
  entries   watch-list names that have turned Buy-family — opportunity
  flips     positions sitting close to their next signal change — a warning
  earnings  held or watched names reporting within the week (when enabled)

`flips` uses the engine's own two adaptive lines: the signal changes when they
cross, so the gap between them, measured against how wide that gap normally
runs for this symbol, is a direct read on how close the next change is. A gap
at 20% of its typical width means the lines have nearly converged.
"""
from __future__ import annotations

from datetime import datetime, timedelta

BUY_FAMILY = {"BUY", "STRONG BUY"}
SELL_FAMILY = {"SELL", "STRONG SELL"}

# A gap this far below its own median counts as "closing in on a flip".
FLIP_RATIO = 0.35
# How far back a transition still counts as news.
LOOKBACK_DAYS = 5


def _fmt_money(v: float | None) -> str:
    if v is None:
        return "—"
    return f"${v:,.0f}"


def _since(iso: str | None) -> str:
    """'today' / 'yesterday' / 'N days ago' from an ISO timestamp."""
    if not iso:
        return ""
    try:
        d = datetime.fromisoformat(iso.replace("Z", "")).date()
    except Exception:
        return ""
    n = (datetime.now().date() - d).days
    return "today" if n <= 0 else "yesterday" if n == 1 else f"{n} days ago"


def build(conn, flip_gaps: dict[str, float] | None = None,
          earnings_badges: dict[str, dict] | None = None) -> dict:
    """
    Assemble the digest.

    `flip_gaps` maps symbol -> gap ratio (current line gap / its median), and
    `earnings_badges` maps symbol -> badge dict. Both are optional: the card
    degrades to the sections it can fill rather than failing.
    """
    cutoff = (datetime.now() - timedelta(days=LOOKBACK_DAYS)).strftime(
        "%Y-%m-%d %H:%M:%S")

    # Latest transition per symbol inside the window. MAX(id) picks the most
    # recent row per symbol without a correlated subquery.
    trans = {}
    for r in conn.execute(
        """SELECT symbol, from_signal, to_signal, price, created_at, MAX(id)
             FROM alerts WHERE created_at >= ? GROUP BY symbol""", (cutoff,)):
        trans[r["symbol"]] = dict(r)

    holdings = {}
    for r in conn.execute(
        # COALESCE, not a bare column: a row written before the multiplier
        # existed would otherwise NULL out the whole sum.
        """SELECT h.symbol, SUM(h.shares) AS shares,
                  SUM(h.shares * COALESCE(h.multiplier, 1)) AS shares_eq,
                  SUM(h.shares * h.purchase_price
                      * COALESCE(h.multiplier, 1)) AS cost,
                  MAX(h.name) AS name
             FROM holdings h GROUP BY h.symbol"""):
        holdings[r["symbol"]] = dict(r)

    state = {r["symbol"]: dict(r) for r in conn.execute(
        """SELECT t.symbol, s.signal, s.price, s.day_change_pct, s.change_pct,
                  s.signal_since, s.confidence, t.asset_class
             FROM (SELECT symbol, MAX(asset_class) AS asset_class
                     FROM (SELECT symbol, asset_class FROM watchlist
                           UNION ALL
                           SELECT symbol, asset_class FROM holdings)
                 GROUP BY symbol) t
        LEFT JOIN signal_state s ON s.symbol = t.symbol""")}

    watched = {r["symbol"] for r in conn.execute(
        "SELECT DISTINCT symbol FROM watchlist")}

    exits, entries, flips, earn = [], [], [], []

    for sym, st in state.items():
        sig = st.get("signal")
        if not sig:
            continue
        held = holdings.get(sym)
        # shares_eq already carries the contract multiplier, so one call at
        # $9.05 is $905 here as it is everywhere else.
        value = (held["shares_eq"] * st["price"]
                 if held and st.get("price") else None)
        tr = trans.get(sym)
        base = {
            "symbol": sym,
            "name": (held or {}).get("name") or sym,
            "signal": sig,
            "price": st.get("price"),
            "day_change_pct": st.get("day_change_pct"),
            "change_pct": st.get("change_pct"),
            "signal_since": st.get("signal_since"),
            "confidence": st.get("confidence"),
            "shares": (held or {}).get("shares"),
            "value": value,
            "from_signal": (tr or {}).get("from_signal"),
            # A transition inside the window is news ("yesterday"). Without
            # one, fall back to when the signal itself started, so the column
            # always says something rather than showing a dash.
            "turned": (_since((tr or {}).get("created_at"))
                       or (f"since {st['signal_since']}"
                           if st.get("signal_since") else "")),
            # Sortable twin of "turned", which is prose ("today", "2 days
            # ago", "since 2026-09-01") and cannot be ordered as text. Both
            # sources start YYYY-MM-DD, so this sorts correctly as a string.
            "turned_at": ((tr or {}).get("created_at")
                          or st.get("signal_since") or ""),
        }

        # --- exits: money at risk, so these lead ---------------------------
        # Every held position signalling Sell belongs here whether it turned
        # today or a month ago: the money is exposed either way, and a
        # position you have been ignoring is exactly the one worth surfacing.
        # Freshly-turned rows sort first and say so.
        if held and sig in SELL_FAMILY:
            unrealized = (value - held["cost"]) if value is not None else None
            if unrealized is not None and abs(unrealized) < 0.005:
                unrealized = 0.0          # else it prints as "-0.00"
            exits.append({**base, "cost": held["cost"],
                          "unrealized": unrealized,
                          "fresh": bool(tr and tr["to_signal"] in SELL_FAMILY)})

        # --- entries: watched, not held, and newly positive ----------------
        # Unlike exits these MUST be transitions. Listing every watch-list
        # name that merely happens to be positive turns a "what changed" card
        # back into a state dump — on a normal day that is most of the list.
        elif (sym in watched and not held and sig in BUY_FAMILY
              and tr and tr["to_signal"] in BUY_FAMILY):
            entries.append({**base, "fresh": True})

        # --- flips: about to change, whichever way -------------------------
        ratio = (flip_gaps or {}).get(sym)
        if ratio is not None and ratio <= FLIP_RATIO and sig:
            flips.append({**base, "gap_ratio": ratio,
                          "direction": ("out of" if sig in BUY_FAMILY
                                        else "back into" if sig in SELL_FAMILY
                                        else "off")})

        # --- earnings inside the week -------------------------------------
        b = (earnings_badges or {}).get(sym)
        if b and b.get("near") and (held or sym in watched):
            earn.append({**base, "earnings": b})

    # Biggest position first in each money-bearing group; freshly-turned rows
    # outrank stale ones, because those are the actual news.
    exits.sort(key=lambda r: (not r["fresh"], -(r["value"] or 0)))
    entries.sort(key=lambda r: (not r["fresh"], -(r["day_change_pct"] or 0)))
    flips.sort(key=lambda r: (r["value"] is None, r["gap_ratio"]))
    earn.sort(key=lambda r: (r["earnings"]["days"], -(r["value"] or 0)))

    at_risk = sum(r["value"] or 0 for r in exits)
    return {
        "exits": exits, "entries": entries, "flips": flips, "earnings": earn,
        "at_risk": at_risk,
        "at_risk_label": _fmt_money(at_risk) if at_risk else None,
        "total": len(exits) + len(entries) + len(flips) + len(earn),
        "lookback_days": LOOKBACK_DAYS,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
