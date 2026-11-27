"""
Free technical indicators for the Premium Market Dashboard.

Everything here is computed locally from the same daily OHLCV bars the WTA
engine already uses (Yahoo Finance, free). No paid data feed, no external
indicator API, no synthesized values — if a window has too little history the
value comes back as None and the UI shows a dash.

Indicators: RSI(14), MACD(12/26/9), SMA(20/50/200), EMA(21), ATR(14),
Bollinger(20,2), ADX/DI(14), Stochastic(14,3), 52-week range position,
volume vs 20-day average, and realized volatility.

The dashboard uses these two ways:
  * `snapshot()`   — latest value of every indicator for one symbol.
  * `confirmations()` / `confidence()` — turn those values into a plain-English
    list of what agrees or disagrees with the WTA signal, and a 0-100 score.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# ---------------------------------------------------------------- primitives


def _wilder(series: pd.Series, length: int) -> pd.Series:
    """Wilder's smoothing — the RMA used by RSI/ATR/ADX."""
    return series.ewm(alpha=1.0 / length, adjust=False).mean()


def rsi(close: pd.Series, length: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = _wilder(gain, length)
    avg_loss = _wilder(loss, length)
    rs = avg_gain / avg_loss.replace(0, np.nan)
    out = 100 - (100 / (1 + rs))
    # avg_loss == 0 means an unbroken run of up bars -> RSI 100
    return out.where(avg_loss != 0, 100.0)


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    line = close.ewm(span=fast, adjust=False).mean() - \
        close.ewm(span=slow, adjust=False).mean()
    sig = line.ewm(span=signal, adjust=False).mean()
    return line, sig, line - sig


def true_range(df: pd.DataFrame) -> pd.Series:
    high, low, close = df["High"], df["Low"], df["Close"]
    prev = close.shift(1)
    return pd.concat([high - low, (high - prev).abs(), (low - prev).abs()],
                     axis=1).max(axis=1)


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    return _wilder(true_range(df), length)


def bollinger(close: pd.Series, length: int = 20, mult: float = 2.0):
    mid = close.rolling(length).mean()
    sd = close.rolling(length).std(ddof=0)
    return mid + mult * sd, mid, mid - mult * sd


def adx(df: pd.DataFrame, length: int = 14):
    """Wilder ADX with +DI / -DI. Same definition as the bots' ADX filter."""
    high, low = df["High"], df["Low"]
    up = high.diff()
    down = -low.diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)

    rma_tr = _wilder(true_range(df), length).replace(0, np.nan)
    plus_di = 100 * _wilder(plus_dm, length) / rma_tr
    minus_di = 100 * _wilder(minus_dm, length) / rma_tr
    denom = (plus_di + minus_di).replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / denom
    return _wilder(dx, length), plus_di, minus_di


def cci(df: pd.DataFrame, length: int = 20) -> pd.Series:
    """Commodity Channel Index over the typical price."""
    tp = (df["High"] + df["Low"] + df["Close"]) / 3.0
    sma = tp.rolling(length).mean()
    mad = tp.rolling(length).apply(lambda w: np.abs(w - w.mean()).mean(), raw=True)
    return (tp - sma) / (0.015 * mad.replace(0, np.nan))


def williams_r(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """Williams %R — 0 (at the high) to -100 (at the low)."""
    hh = df["High"].rolling(length).max()
    ll = df["Low"].rolling(length).min()
    rng = (hh - ll).replace(0, np.nan)
    return -100 * (hh - df["Close"]) / rng


def stochastic(df: pd.DataFrame, length: int = 14, smooth: int = 3):
    lowest = df["Low"].rolling(length).min()
    highest = df["High"].rolling(length).max()
    rng = (highest - lowest).replace(0, np.nan)
    k = 100 * (df["Close"] - lowest) / rng
    return k, k.rolling(smooth).mean()


# ---------------------------------------------------------------- snapshot


def _f(value) -> float | None:
    """Latest value as a plain float, or None when it isn't a real number."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if (np.isnan(v) or np.isinf(v)) else v


def _pct_change_over(close: pd.Series, bars: int) -> float | None:
    if len(close) <= bars:
        return None
    old = _f(close.iloc[-1 - bars])
    new = _f(close.iloc[-1])
    if not old or new is None:
        return None
    return (new - old) / old * 100.0


def snapshot(df: pd.DataFrame) -> dict:
    """
    Latest value of every free indicator for one symbol.

    `df` needs Open/High/Low/Close and (optionally) Volume, ascending by date.
    Missing history yields None rather than a guess.
    """
    close = df["Close"].astype(float)
    out: dict = {}

    out["close"] = _f(close.iloc[-1]) if len(close) else None
    out["prev_close"] = _f(close.iloc[-2]) if len(close) > 1 else None
    if out["close"] is not None and out["prev_close"]:
        out["day_change"] = out["close"] - out["prev_close"]
        out["day_change_pct"] = out["day_change"] / out["prev_close"] * 100.0
    else:
        out["day_change"] = out["day_change_pct"] = None

    out["rsi"] = _f(rsi(close).iloc[-1])

    line, sig, hist = macd(close)
    out["macd"] = _f(line.iloc[-1])
    out["macd_signal"] = _f(sig.iloc[-1])
    out["macd_hist"] = _f(hist.iloc[-1])

    for length in (20, 50, 200):
        s = close.rolling(length).mean()
        out[f"sma{length}"] = _f(s.iloc[-1])
    out["ema21"] = _f(close.ewm(span=21, adjust=False).mean().iloc[-1])

    out["atr"] = _f(atr(df).iloc[-1])
    if out["atr"] and out["close"]:
        out["atr_pct"] = out["atr"] / out["close"] * 100.0
    else:
        out["atr_pct"] = None

    upper, mid, lower = bollinger(close)
    out["bb_upper"], out["bb_mid"], out["bb_lower"] = \
        _f(upper.iloc[-1]), _f(mid.iloc[-1]), _f(lower.iloc[-1])
    if None not in (out["bb_upper"], out["bb_lower"], out["close"]) \
            and out["bb_upper"] != out["bb_lower"]:
        out["bb_pos"] = (out["close"] - out["bb_lower"]) / \
            (out["bb_upper"] - out["bb_lower"]) * 100.0
    else:
        out["bb_pos"] = None

    adx_s, plus_di, minus_di = adx(df)
    out["adx"] = _f(adx_s.iloc[-1])
    out["plus_di"] = _f(plus_di.iloc[-1])
    out["minus_di"] = _f(minus_di.iloc[-1])

    k, d = stochastic(df)
    out["stoch_k"], out["stoch_d"] = _f(k.iloc[-1]), _f(d.iloc[-1])

    # 52-week range and where price sits inside it
    window = close.tail(252)
    hi52, lo52 = _f(window.max()), _f(window.min())
    out["high_52w"], out["low_52w"] = hi52, lo52
    if None not in (hi52, lo52, out["close"]) and hi52 != lo52:
        out["range_pos_52w"] = (out["close"] - lo52) / (hi52 - lo52) * 100.0
    else:
        out["range_pos_52w"] = None

    out["cci"] = _f(cci(df).iloc[-1])
    out["williams_r"] = _f(williams_r(df).iloc[-1])

    if "Volume" in df.columns:
        vol = df["Volume"].astype(float)
        out["volume"] = _f(vol.iloc[-1])
        avg = _f(vol.rolling(20).mean().iloc[-1])
        out["volume_avg20"] = avg
        out["volume_avg30"] = _f(vol.rolling(30).mean().iloc[-1])
        out["volume_ratio"] = (out["volume"] / avg) if (avg and out["volume"]) else None
    else:
        out["volume"] = out["volume_avg20"] = None
        out["volume_avg30"] = out["volume_ratio"] = None

    # Annualized realized volatility from 20 daily returns
    rets = close.pct_change().tail(20)
    sd = _f(rets.std(ddof=0))
    out["realized_vol"] = sd * np.sqrt(252) * 100.0 if sd is not None else None

    out["change_1w"] = _pct_change_over(close, 5)
    out["change_1m"] = _pct_change_over(close, 21)
    out["change_3m"] = _pct_change_over(close, 63)
    out["change_6m"] = _pct_change_over(close, 126)
    out["change_1y"] = _pct_change_over(close, 252)
    return out


# ---------------------------------------------------------------- confirmation


def confirmations(ind: dict) -> list[dict]:
    """
    Turn the raw indicator snapshot into a readable checklist.

    Each entry is {label, value, state} where state is bull / bear / neutral.
    Indicators without enough history are skipped entirely rather than being
    counted as neutral, so a young symbol doesn't get a diluted score.
    """
    items: list[dict] = []

    def add(label, value, state, weight=1):
        items.append({"label": label, "value": value, "state": state,
                      "weight": weight})

    close = ind.get("close")

    if close and ind.get("sma50"):
        add("Price vs 50-day SMA", f"{ind['sma50']:.2f}",
            "bull" if close > ind["sma50"] else "bear", 2)
    if close and ind.get("sma200"):
        add("Price vs 200-day SMA", f"{ind['sma200']:.2f}",
            "bull" if close > ind["sma200"] else "bear", 2)
    if ind.get("sma50") and ind.get("sma200"):
        golden = ind["sma50"] > ind["sma200"]
        add("50/200 SMA cross", "Golden" if golden else "Death",
            "bull" if golden else "bear", 2)
    if ind.get("macd_hist") is not None:
        add("MACD histogram", f"{ind['macd_hist']:+.3f}",
            "bull" if ind["macd_hist"] > 0 else "bear", 2)
    if ind.get("rsi") is not None:
        r = ind["rsi"]
        state = "bull" if r >= 55 else "bear" if r <= 45 else "neutral"
        add("RSI (14)", f"{r:.1f}", state, 1)
    if ind.get("adx") is not None:
        a = ind["adx"]
        di_bull = (ind.get("plus_di") or 0) > (ind.get("minus_di") or 0)
        if a < 20:
            add("ADX (14)", f"{a:.1f} — no trend", "neutral", 1)
        else:
            add("ADX (14)", f"{a:.1f} — {'+DI' if di_bull else '-DI'} leads",
                "bull" if di_bull else "bear", 1)
    if ind.get("stoch_k") is not None:
        k = ind["stoch_k"]
        state = "bear" if k >= 80 else "bull" if k <= 20 else "neutral"
        label_v = f"{k:.0f}" + (" overbought" if k >= 80 else
                                " oversold" if k <= 20 else "")
        add("Stochastic %K", label_v, state, 1)
    if ind.get("range_pos_52w") is not None:
        p = ind["range_pos_52w"]
        state = "bull" if p >= 60 else "bear" if p <= 30 else "neutral"
        add("52-week range position", f"{p:.0f}%", state, 1)
    if ind.get("volume_ratio") is not None:
        v = ind["volume_ratio"]
        # Volume confirms whatever the day did; it is not directional alone.
        day_up = (ind.get("day_change_pct") or 0) >= 0
        state = ("bull" if day_up else "bear") if v >= 1.2 else "neutral"
        add("Volume vs 20-day avg", f"{v:.2f}x", state, 1)

    return items


def confidence(signal: str, items: list[dict]) -> dict:
    """
    How strongly the free indicators back the WTA signal.

    bull_score is the share of indicator weight that is bullish (0-100).
    The confidence is that score read in the direction of the signal — for
    HOLD, agreement means the indicators are genuinely mixed.
    """
    total = sum(i["weight"] for i in items if i["state"] in ("bull", "bear"))
    if not total:
        return {"bull_score": None, "confidence": None, "verdict": "no data",
                "bull": 0, "bear": 0, "neutral": len(items)}

    bull_w = sum(i["weight"] for i in items if i["state"] == "bull")
    bull_score = bull_w / total * 100.0

    sig = (signal or "").upper()
    if "BUY" in sig:
        conf = bull_score
    elif "SELL" in sig:
        conf = 100 - bull_score
    else:
        conf = 100 - abs(bull_score - 50) * 2

    verdict = ("strong confirmation" if conf >= 75 else
               "confirmed" if conf >= 60 else
               "mixed" if conf >= 40 else
               "conflicting")
    return {
        "bull_score": round(bull_score, 1),
        "confidence": round(conf, 1),
        "verdict": verdict,
        "bull": sum(1 for i in items if i["state"] == "bull"),
        "bear": sum(1 for i in items if i["state"] == "bear"),
        "neutral": sum(1 for i in items if i["state"] == "neutral"),
    }
