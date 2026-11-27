"""
Signal track record — what this symbol's past signals actually did.

The WTA engine already labels every historical bar with a signal, so the run
of bars between one signal change and the next is a complete, closed episode
with a known entry, exit, high and low. Walking that array turns a signal from
an opinion into a claim with evidence attached:

    STRONG BUY  ·  14 prior signals  ·  71% profitable  ·  avg +6.4% over 19 days

Nothing here is simulated or fitted. Every number is a direct measurement of
bars the engine has already scored, using the same close prices the tables
show. It is a description of what happened, **not** a backtest of a tradeable
strategy: entries and exits are taken at the closing price of the bar on which
the signal changed, with no slippage, costs, or next-open execution.

Directionality: BUY-family episodes are measured long, SELL-family short, so a
SELL run during a decline scores as a win. HOLD runs are recorded but carry no
return, since the signal is not a position.
"""
from __future__ import annotations

BUY_FAMILY = {"BUY", "STRONG BUY"}
SELL_FAMILY = {"SELL", "STRONG SELL"}

# Below this many closed episodes the percentages are noise, and presenting
# them with the same confidence as a 20-episode record would be misleading.
MIN_EPISODES = 3


def _direction(signal: str) -> int:
    if signal in BUY_FAMILY:
        return 1
    if signal in SELL_FAMILY:
        return -1
    return 0


def episodes(history) -> list[dict]:
    """
    Every run of consecutive identical signals, oldest first.

    The final run is the one in progress: it is returned with `open=True` and
    its exit measured at the latest bar, so the caller can show where the
    current trade sits against the closed ones without mixing it into them.
    """
    if history is None or "signal" not in getattr(history, "columns", []):
        return []

    sig = history["signal"].tolist()
    if not sig:
        return []
    close = history["Close"].tolist()
    high = history["High"].tolist()
    low = history["Low"].tolist()
    idx = list(history.index)

    def stamp(i):
        v = idx[i]
        return v.date().isoformat() if hasattr(v, "date") else str(v)

    out, start = [], 0
    for i in range(1, len(sig) + 1):
        if i < len(sig) and sig[i] == sig[start]:
            continue
        end = i - 1                      # last bar of this run
        signal = sig[start]
        d = _direction(signal)
        entry, exit_ = close[start], close[end]
        run_high = max(high[start:end + 1])
        run_low = min(low[start:end + 1])

        if entry and d:
            ret = d * (exit_ - entry) / entry * 100.0
            # Favourable and adverse excursion, in the trade's own direction.
            best, worst = (run_high, run_low) if d > 0 else (run_low, run_high)
            mfe = d * (best - entry) / entry * 100.0
            mae = d * (worst - entry) / entry * 100.0
        else:
            ret = mfe = mae = None

        out.append({
            "signal": signal, "direction": d,
            "start": stamp(start), "end": stamp(end),
            "bars": end - start + 1,
            "entry": entry, "exit": exit_,
            "return_pct": ret, "mfe_pct": mfe, "mae_pct": mae,
            "open": i >= len(sig),
        })
        start = i
    return out


def _stats(eps: list[dict]) -> dict | None:
    """Aggregate a set of closed, directional episodes."""
    scored = [e for e in eps if e["return_pct"] is not None]
    if not scored:
        return None
    rets = sorted(e["return_pct"] for e in scored)
    n = len(rets)
    wins = [r for r in rets if r > 0]
    mid = n // 2
    median = rets[mid] if n % 2 else (rets[mid - 1] + rets[mid]) / 2
    return {
        "n": n,
        "win_rate": 100.0 * len(wins) / n,
        "avg_return": sum(rets) / n,
        "median_return": median,
        "best": rets[-1],
        "worst": rets[0],
        "avg_bars": sum(e["bars"] for e in scored) / n,
        "avg_mfe": sum(e["mfe_pct"] for e in scored) / n,
        "avg_mae": sum(e["mae_pct"] for e in scored) / n,
        "avg_win": sum(wins) / len(wins) if wins else None,
        "avg_loss": (sum(r for r in rets if r <= 0) / (n - len(wins))
                     if n - len(wins) else None),
    }


def _percentile(values: list[float], v: float) -> float:
    """Share of `values` at or below `v`, as a percentage."""
    if not values:
        return 0.0
    return 100.0 * sum(1 for x in values if x <= v) / len(values)


def analyze(history) -> dict:
    """
    Track record for one symbol.

    Returns per-signal statistics over closed episodes, the record for the
    signal currently in force, and where the open episode sits inside that
    distribution. Empty dict when there is nothing measurable.
    """
    eps = episodes(history)
    if not eps:
        return {}

    closed = [e for e in eps if not e["open"]]
    current = eps[-1] if eps[-1]["open"] else None

    by_signal = {}
    for sig in {e["signal"] for e in closed}:
        st = _stats([e for e in closed if e["signal"] == sig])
        if st:
            by_signal[sig] = st

    out = {
        "episodes_total": len(closed),
        "by_signal": by_signal,
        "span": {"from": eps[0]["start"], "to": eps[-1]["end"]},
    }

    if current is None:
        return out

    sig = current["signal"]
    rec = by_signal.get(sig)
    out["current"] = {
        "signal": sig,
        "bars": current["bars"],
        "return_pct": current["return_pct"],
        "mfe_pct": current["mfe_pct"],
        "mae_pct": current["mae_pct"],
        "since": current["start"],
    }
    out["record"] = rec
    # Reliable only once there are enough closed episodes to mean anything.
    out["reliable"] = bool(rec and rec["n"] >= MIN_EPISODES)

    if rec and current["return_pct"] is not None:
        peers = [e["return_pct"] for e in closed
                 if e["signal"] == sig and e["return_pct"] is not None]
        ages = [e["bars"] for e in closed if e["signal"] == sig]
        out["current"]["return_percentile"] = _percentile(peers,
                                                          current["return_pct"])
        out["current"]["age_percentile"] = _percentile(ages, current["bars"])
    return out


def headline(rec: dict | None, signal: str | None) -> str:
    """One-line summary for a badge, or '' when there is nothing to claim."""
    if not rec or not signal:
        return ""
    n, wr = rec["n"], rec["win_rate"]
    return (f"{n} prior {signal} signal{'s' if n != 1 else ''} · "
            f"{wr:.0f}% profitable · avg {rec['avg_return']:+.1f}% "
            f"over {rec['avg_bars']:.0f} bars")
