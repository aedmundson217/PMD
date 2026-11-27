"""
What each alert was actually worth.

The `alerts` table records that a transition happened. It records nothing
about whether it was worth acting on, so the transition checkboxes on the
Alerts tab are a preference: you tick the ones you believe in. This module
turns that into a measurement.

For every alert it takes the reference symbol's forward return at +1, +5, +10
and +20 trading bars, and scores it in the direction the alert implied — up is
right for a buy-family destination, down is right for a sell-family one. After
enough alerts the page can rank transitions by measured payoff instead of
belief.

Three deliberate choices:

**Entry is the close of the first bar on or after the alert.** An alert fires
intraday, against a bar that has not finished forming. Using that bar's close
as the entry means every number here is a price that existed after the alert,
never one that existed before it. It is not the price you would have got — it
is the earliest one nobody could have front-run.

**Option alerts are measured on the underlying.** A contract's own series is
too thin to measure anything on, which is why the app stopped signalling them
at all. The underlying is what the signal was about.

**HOLD destinations get a return but no verdict.** "Right" needs a direction,
and HOLD does not imply one. The return is recorded; `correct` is left null,
so a HOLD row can never quietly pad a win rate.

Nothing here touches the database or the network: app.py supplies the bars.
"""
from __future__ import annotations

from datetime import date, datetime

# Trading bars, not calendar days — the same clock the engine runs on.
HORIZONS = (1, 5, 10, 20)

# Below this, a transition's measured payoff is not worth ranking on. The Hit
# rate work already showed how readily 16 of 60 symbols clear 80% by chance;
# the same arithmetic applies here, so the UI must say "too few" rather than
# print a number that invites a decision.
MIN_SAMPLES = 20


def direction_of(to_signal: str) -> int:
    """+1 buy-family, -1 sell-family, 0 for HOLD — no implied direction."""
    s = (to_signal or "").upper()
    if "BUY" in s:
        return 1
    if "SELL" in s:
        return -1
    return 0


def alert_date(created_at: str) -> date | None:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(created_at[:19], fmt).date()
        except (ValueError, TypeError):
            continue
    return None


def _bar_dates(history) -> list[date]:
    out = []
    for ts in history.index:
        out.append(ts.date() if hasattr(ts, "date") else ts)
    return out


def entry_index(history, when: date) -> int | None:
    """
    Index of the first bar on or after the alert — the entry bar.

    Returns None when the alert postdates every bar, which happens for an
    alert fired today before the close.
    """
    for i, d in enumerate(_bar_dates(history)):
        if d >= when:
            return i
    return None


def measure(history, created_at: str, to_signal: str) -> list[dict]:
    """
    One row per horizon that has fully matured. Immature horizons are simply
    absent, so a later run fills them in without rewriting anything.
    """
    when = alert_date(created_at)
    if history is None or when is None or not len(history):
        return []
    i = entry_index(history, when)
    if i is None:
        return []

    closes = history["Close"].tolist()
    dates = _bar_dates(history)
    entry = closes[i]
    if not entry:
        return []
    d = direction_of(to_signal)

    out = []
    for h in HORIZONS:
        j = i + h
        if j >= len(closes):
            break                      # not yet matured; try again tomorrow
        after = closes[j]
        ret = (after - entry) / entry * 100.0
        out.append({
            "horizon": h,
            "entry_date": dates[i].isoformat(),
            "entry_price": float(entry),
            "exit_date": dates[j].isoformat(),
            "exit_price": float(after),
            "return_pct": float(ret),
            # Scored in the direction the alert implied. None for HOLD, which
            # implies none — recorded, never counted.
            "correct": None if d == 0 else int(d * ret > 0),
            "signed_return_pct": None if d == 0 else float(d * ret),
        })
    return out


def summarise(rows: list[dict]) -> list[dict]:
    """
    Payoff per transition per horizon, best first.

    `rows` are joined alert+outcome records carrying `transition`, `horizon`,
    `signed_return_pct` and `correct`. Rows with no direction (HOLD) are
    excluded from the scoring entirely rather than counted as neither.
    """
    buckets: dict[tuple, list[dict]] = {}
    for r in rows:
        if r.get("signed_return_pct") is None:
            continue
        buckets.setdefault((r["transition"], r["horizon"]), []).append(r)

    out = []
    for (tx, h), rs in buckets.items():
        vals = sorted(x["signed_return_pct"] for x in rs)
        n = len(vals)
        wins = sum(1 for x in rs if x["correct"])
        # Two alerts on one symbol on one day share an entry bar, so they
        # share an outcome exactly — RGTI fired BUY->SELL and HOLD->SELL on
        # the same 31 Jul bar and both read -25.89% at +10. Counting those as
        # two observations would let one flappy day look like a sample. The
        # displayed n stays honest about how many rows there are; the
        # threshold is judged on independent symbol-days.
        days = len({(x.get("ref_symbol"), x.get("entry_date")) for x in rs})
        out.append({
            "transition": tx,
            "horizon": h,
            "n": n,
            "n_days": days,
            "median": vals[n // 2],
            "mean": sum(vals) / n,
            "win_rate": wins / n * 100.0,
            "best": vals[-1],
            "worst": vals[0],
            # Enough to rank on, or only enough to display.
            "enough": days >= MIN_SAMPLES,
        })
    out.sort(key=lambda r: (r["horizon"], -r["median"]))
    return out
