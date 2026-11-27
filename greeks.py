"""
Black-Scholes greeks for the option contracts in the book.

Computed, not imported. Every input is already flowing through the app: the
strike and expiry come out of the contract symbol, the underlying price comes
from `signal_state` now that underlyings are tracked, and Yahoo's option chain
carries implied volatility per contract. The one thing missing is a risk-free
rate, and at these tenors it barely moves the answer.

The alternative — importing a greeks snapshot from a broker export — puts a
static delta next to a price that refreshes every fifteen minutes. Delta moves
with every tick of the underlying and theta is a per-day figure that itself
changes daily, so an imported set is right at the moment of export and quietly
wrong afterwards. That is the exact failure this app keeps designing out: a
number that looks current and is not.

Two of the five are worth showing for a book of long single-leg calls:

**Theta** answers what holding costs per day, which turns the "too short to
wait" flag from a true statement into an actionable one — waiting 27 days for
an exit signal has a price, and this is it.

**Delta** answers how much the contract actually tracks its underlying. The
option rows all show the underlying's signal with equal weight, but a
0.15-delta call barely responds to it and a 0.85-delta call closely does.
Delta is what makes that difference visible, and it is also the only honest
way to state directional exposure: dollars at cost is not the size of the bet.

Gamma and vega are computed because they cost nothing once d1 exists, but
nothing in the UI leans on them yet.

No database, no network: app.py supplies the inputs.
"""
from __future__ import annotations

import math

# Trading convention: theta is quoted per calendar day, and a year of decay is
# spread over 365 of them rather than 252. A contract loses value on a
# Saturday too — the clock to expiry does not pause for the weekend.
DAYS_PER_YEAR = 365.0

# Used when no live rate is available. Short-dated equity options are almost
# insensitive to it: moving r from 0% to 8% shifts a 30-day at-the-money delta
# by roughly a thousandth. It is here for completeness, not precision.
DEFAULT_RATE = 0.04

# Below this, the maths degenerates — √T and σ√T go to zero and delta becomes a
# step function. An expiring or zero-vol contract gets an intrinsic-value
# answer instead of a division by zero.
MIN_T = 1e-6
MIN_SIGMA = 1e-6


def _cdf(x: float) -> float:
    """Standard normal CDF, via erf so there is no scipy dependency."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def years_to_expiry(days: float | int | None) -> float | None:
    """Calendar days to years. None stays None; expired clamps to zero."""
    if days is None:
        return None
    return max(0.0, float(days) / DAYS_PER_YEAR)


def compute(spot: float, strike: float, t_years: float, sigma: float,
            is_call: bool, rate: float = DEFAULT_RATE,
            dividend: float = 0.0) -> dict | None:
    """
    Price and greeks for one contract, or None if the inputs cannot support an
    answer.

    `sigma` is a decimal (0.42, not 42). Delta is per 1.00 of underlying.
    Theta is **per calendar day**. Vega is per **one percentage point** of
    implied volatility, which is how it is always quoted — the raw derivative
    is per 1.00 of vol and is a hundred times larger.
    """
    if not spot or not strike or spot <= 0 or strike <= 0:
        return None
    if t_years is None or sigma is None:
        return None

    # An expired or zero-vol contract has no optionality left. Report the
    # intrinsic answer rather than dividing by zero or returning nothing.
    if t_years <= MIN_T or sigma <= MIN_SIGMA:
        itm = (spot > strike) if is_call else (spot < strike)
        intrinsic = max(0.0, (spot - strike) if is_call else (strike - spot))
        return {"price": intrinsic,
                "delta": (1.0 if is_call else -1.0) if itm else 0.0,
                "gamma": 0.0, "theta": 0.0, "vega": 0.0,
                "d1": None, "d2": None, "degenerate": True}

    q = dividend
    vol_t = sigma * math.sqrt(t_years)
    d1 = (math.log(spot / strike)
          + (rate - q + 0.5 * sigma * sigma) * t_years) / vol_t
    d2 = d1 - vol_t

    disc_r = math.exp(-rate * t_years)
    disc_q = math.exp(-q * t_years)
    nd1, nd2 = _cdf(d1), _cdf(d2)
    pdf1 = _pdf(d1)

    if is_call:
        price = spot * disc_q * nd1 - strike * disc_r * nd2
        delta = disc_q * nd1
        theta_yr = (-(spot * pdf1 * sigma * disc_q) / (2 * math.sqrt(t_years))
                    - rate * strike * disc_r * nd2
                    + q * spot * disc_q * nd1)
    else:
        price = strike * disc_r * _cdf(-d2) - spot * disc_q * _cdf(-d1)
        delta = disc_q * (nd1 - 1.0)
        theta_yr = (-(spot * pdf1 * sigma * disc_q) / (2 * math.sqrt(t_years))
                    + rate * strike * disc_r * _cdf(-d2)
                    - q * spot * disc_q * _cdf(-d1))

    gamma = disc_q * pdf1 / (spot * vol_t)
    vega = spot * disc_q * pdf1 * math.sqrt(t_years)

    return {
        "price": price,
        "delta": delta,
        "gamma": gamma,
        "theta": theta_yr / DAYS_PER_YEAR,   # per calendar day
        "vega": vega / 100.0,                # per 1 point of IV
        "d1": d1, "d2": d2, "degenerate": False,
    }


def position(g: dict | None, contracts: float, multiplier: float) -> dict | None:
    """
    Scale per-share greeks up to what the position actually carries.

    The multiplier is the same one the Portfolio values with, so a delta of
    0.62 on one contract is 62 shares of exposure and a theta of -0.041 is
    -$4.10 a day — the numbers a position is judged on, rather than the
    per-share ones that look reassuringly small.
    """
    if not g:
        return None
    n = (contracts or 0) * (multiplier or 1)
    return {
        "delta_shares": g["delta"] * n,
        "theta_day": g["theta"] * n,
        "gamma_shares": g["gamma"] * n,
        "vega_dollars": g["vega"] * n,
    }


def exposure(rows) -> dict:
    """
    Delta-adjusted exposure and daily decay across a set of positions.

    `rows` carry `delta_shares`, `theta_day` and the underlying's price.
    Dollars at cost is not the size of a directional bet — 71 contracts
    bought for $28,952 can carry far more or far less exposure than that —
    and this is the number that says which.
    """
    long_side = short_side = theta = 0.0
    counted = 0
    for r in rows:
        d, price = r.get("delta_shares"), r.get("underlying_price")
        if d is None or not price:
            continue
        counted += 1
        value = d * price
        if value >= 0:
            long_side += value
        else:
            short_side += value
        theta += r.get("theta_day") or 0.0
    return {"long": long_side, "short": short_side,
            "net": long_side + short_side,
            "theta_day": theta, "counted": counted}
