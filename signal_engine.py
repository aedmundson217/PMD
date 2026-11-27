"""
WTA signal engine — Python port of the WTA Pine v6 indicator, v1.6
(source: WTA-TV-Indicator/programs/wta-tv-indicator_v1_6.txt).

Computes the same five trend states the TradingView indicator shows and maps
them to portfolio signals:

    Strong Up Trend    -> STRONG BUY
    Up Trend           -> BUY
    Neutral            -> HOLD
    Down Trend         -> SELL
    Strong Down Trend  -> STRONG SELL

Pipeline (identical to the Pine source):
  1. highLowScore  = 1000 * ((high-high[1])/high[1] + (low-low[1])/low[1])
  2. ATR trailing-stop state machine (modified ATR) -> isLong / isShort
  3. 52-bar high/low score over `thermo_lookback` bars (on high[1]/low[1])
  4. thermoScore   = EMA(highLowScore + fiftyTwoWeekScore, thermo_lookback)
  5. line1 = KAMA(thermoScore, 5, 15, er=10)   (short adaptive MA)
     line2 = KAMA(thermoScore, 10, 25, er=5)   (long adaptive MA)
  6. buy        = line1 > 0 and line2 <  0 and isLong
     strongBuy  = line1 > 0 and line2 >= 0 and isLong
     sell       = line1 < 0 and line2 >  0 and isShort
     strongSell = line1 < 0 and line2 <= 0 and isShort
     otherwise Neutral
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

# Signal constants, ordered strongest-sell to strongest-buy for convenience
STRONG_SELL = "STRONG SELL"
SELL = "SELL"
HOLD = "HOLD"
BUY = "BUY"
STRONG_BUY = "STRONG BUY"

TREND_TO_SIGNAL = {
    "Strong Up Trend": STRONG_BUY,
    "Up Trend": BUY,
    "Neutral": HOLD,
    "Down Trend": SELL,
    "Strong Down Trend": STRONG_SELL,
}


@dataclass
class SignalResult:
    symbol: str
    signal: str            # STRONG BUY / BUY / HOLD / SELL / STRONG SELL
    trend: str             # the underlying WTA trend text
    st_trend: str          # short-term ATR state: "Up" or "Down" (MTS "ST Trend")
    price: float           # latest close
    bar_date: date         # date of the bar the signal is computed on
    signal_since: date     # first bar date of the current signal run
    price_at_signal: float # close on the bar the current signal started
    change_since_signal_pct: float
    history: pd.DataFrame  # per-bar DataFrame with 'signal' column (for charts)


def _ema(series: pd.Series, length: int) -> pd.Series:
    """Pine ta.ema: alpha = 2/(length+1), recursive."""
    return series.ewm(span=length, adjust=False).mean()


def _kama(src: pd.Series, fast_len: int, slow_len: int, er_len: int) -> pd.Series:
    """Kaufman Adaptive MA, identical to the f_kama() port of TOS MovAvgAdaptive."""
    values = src.to_numpy(dtype=float)
    n = len(values)
    out = np.full(n, np.nan)

    fast_sc = 2.0 / (fast_len + 1)
    slow_sc = 2.0 / (slow_len + 1)

    abs_diff = np.abs(np.diff(values, prepend=np.nan))
    prev_result = np.nan
    for i in range(n):
        # Pine: change/volatility are na until er_len bars of history exist,
        # so the recursion only starts producing values from bar er_len on.
        if i < er_len or np.isnan(values[i]) or np.isnan(values[i - er_len]):
            continue
        window = abs_diff[i - er_len + 1: i + 1]
        if np.isnan(window).any():
            continue
        volatility = window.sum()
        change = abs(values[i] - values[i - er_len])
        er = (change / volatility) if volatility != 0 else 0.0
        sc = (er * (fast_sc - slow_sc) + slow_sc) ** 2
        prev = values[i] if np.isnan(prev_result) else prev_result
        result = prev + sc * (values[i] - prev)
        out[i] = result
        prev_result = result
    return pd.Series(out, index=src.index)


def compute_signals(
    df: pd.DataFrame,
    thermo_lookback: int = 50,
    atr_period: int = 5,
    atr_factor: float = 3.5,
    trail_type: str = "modified",
    first_trade: str = "long",
) -> pd.DataFrame:
    """
    df: DataFrame with columns High, Low, Close (daily bars, ascending index).
    Returns df with added columns: line1, line2, state, trend, signal.
    """
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    close = df["Close"].astype(float)

    # ---- 1. HighLowScore
    high_low_score = 1000 * ((high - high.shift(1)) / high.shift(1)
                             + (low - low.shift(1)) / low.shift(1))

    # ---- 2. ATR trailing stop (modified)
    hi_lo = np.minimum(high - low, 1.5 * (high - low).rolling(atr_period).mean())
    h_ref = np.where(low <= high.shift(1),
                     high - close.shift(1),
                     (high - close.shift(1)) - 0.5 * (low - high.shift(1)))
    l_ref = np.where(high >= low.shift(1),
                     close.shift(1) - low,
                     (close.shift(1) - low) - 0.5 * (low.shift(1) - high))
    true_range = pd.concat(
        [high - low,
         (high - close.shift(1)).abs(),
         (low - close.shift(1)).abs()], axis=1
    ).max(axis=1)

    if trail_type == "modified":
        raw = pd.concat([pd.Series(hi_lo, index=df.index),
                         pd.Series(h_ref, index=df.index),
                         pd.Series(l_ref, index=df.index)], axis=1).max(axis=1)
        atr = _ema(raw, 2 * atr_period - 1)
    else:
        atr = true_range.rolling(atr_period).mean()

    loss = atr_factor * atr

    n = len(df)
    state = np.zeros(n, dtype=int)   # 0 init, 1 long, -1 short
    trail = np.full(n, np.nan)
    loss_v = loss.to_numpy(dtype=float)
    close_v = close.to_numpy(dtype=float)

    prev_state, prev_trail = 0, np.nan
    for i in range(n):
        if math.isnan(loss_v[i]):
            s, t = 0, np.nan
        elif prev_state == 0:
            if first_trade == "long":
                s, t = 1, close_v[i] - loss_v[i]
            else:
                s, t = -1, close_v[i] + loss_v[i]
        elif prev_state == 1:
            if close_v[i] > prev_trail:
                s, t = 1, max(prev_trail, close_v[i] - loss_v[i])
            else:
                s, t = -1, close_v[i] + loss_v[i]
        else:
            if close_v[i] < prev_trail:
                s, t = -1, min(prev_trail, close_v[i] + loss_v[i])
            else:
                s, t = 1, close_v[i] - loss_v[i]
        state[i], trail[i] = s, t
        prev_state, prev_trail = s, t

    is_long = state == 1
    is_short = state == -1

    # ---- 3. 52-bar high/low score (on previous bar's high/low)
    ftw_high = high.shift(1).rolling(thermo_lookback).max()
    ftw_low = low.shift(1).rolling(thermo_lookback).min()
    ftw_score = 10 * ((high - ftw_high) / ftw_high + (low - ftw_low) / ftw_low)

    # ---- 4. ThermoScore
    thermo = _ema(high_low_score + ftw_score, thermo_lookback)

    # ---- 5. Dual adaptive MAs
    line1 = _kama(thermo, 5, 15, 10)
    line2 = _kama(thermo, 10, 25, 5)

    # ---- 6. Classification
    l1 = line1.to_numpy(dtype=float)
    l2 = line2.to_numpy(dtype=float)

    trend = np.full(n, "Neutral", dtype=object)
    buy = (l1 > 0) & (l2 < 0) & is_long
    strong_buy = (l1 > 0) & (l2 >= 0) & is_long
    sell = (l1 < 0) & (l2 > 0) & is_short
    strong_sell = (l1 < 0) & (l2 <= 0) & is_short
    trend[buy] = "Up Trend"
    trend[strong_buy] = "Strong Up Trend"
    trend[sell] = "Down Trend"
    trend[strong_sell] = "Strong Down Trend"

    out = df.copy()
    out["line1"] = line1
    out["line2"] = line2
    out["state"] = state
    out["trend"] = trend
    out["signal"] = [TREND_TO_SIGNAL[t] for t in trend]
    return out


def analyze_symbol(symbol: str, df: pd.DataFrame, **params) -> SignalResult:
    """Run the engine on daily bars and summarize the current signal run."""
    res = compute_signals(df, **params)
    res = res.dropna(subset=["line1", "line2"])
    if res.empty:
        raise ValueError(f"{symbol}: not enough history to compute signals")

    latest = res.iloc[-1]
    current_signal = latest["signal"]

    # Walk back to find when the current signal run started
    signals = res["signal"].to_numpy()
    start_idx = len(signals) - 1
    while start_idx > 0 and signals[start_idx - 1] == current_signal:
        start_idx -= 1
    start_row = res.iloc[start_idx]

    price = float(latest["Close"])
    price_at = float(start_row["Close"])
    change_pct = ((price - price_at) / price_at * 100.0) if price_at else 0.0

    def _to_date(ts):
        return ts.date() if hasattr(ts, "date") else ts

    return SignalResult(
        symbol=symbol,
        signal=current_signal,
        trend=latest["trend"],
        st_trend="Up" if int(latest["state"]) == 1 else "Down",
        price=price,
        bar_date=_to_date(res.index[-1]),
        signal_since=_to_date(res.index[start_idx]),
        price_at_signal=price_at,
        change_since_signal_pct=change_pct,
        history=res,
    )
