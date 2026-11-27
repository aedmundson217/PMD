# Hit rate — what the column means

**A plain-English guide to the Hit rate column on the Watch List, and the
signal track record behind it.**

Premium Market Dashboard · 2026-08-28

---

## The short version

**Hit rate answers one question: when this symbol has shown the signal it is
showing now, how did that usually turn out?**

The cell holds two numbers:

```
   57%      share of those past signals that finished profitable
   n=7      how many completed ones that is measured over
```

So `57% / n=7` reads as: *this symbol has produced 7 completed runs of its
current signal in the history we hold, and 4 of them ended up.*

It turns a signal from an assertion into a claim with evidence attached. It is
a record of **what happened**, not a forecast of what will.

> **Before you rely on it, read "How reliable is this, really?" below.** On the
> current watch list the sample sizes are small enough that the high hit rates
> are statistically indistinguishable from chance. The column is useful
> context; it is not a validated edge.

---

## A worked example: PLTR

PLTR currently shows **STRONG BUY** with a hit rate of **80% (n=5)**.

Those five completed episodes are real, and here they are:

| Started | Ended | Bars (trading days) | Entry | Exit | Result |
|---|---|---|---|---|---|
| 2024-11-21 | 2025-01-10 | 33 | 61.36 | 67.26 | +9.62% |
| 2025-01-28 | 2025-02-20 | 17 | 80.23 | 106.27 | +32.46% |
| 2025-04-15 | 2025-08-18 | 86 | 98.40 | 174.03 | +76.86% |
| 2025-09-19 | 2025-11-05 | 34 | 182.39 | 187.90 | +3.02% |
| 2025-12-19 | 2025-12-31 | 8 | 193.38 | 177.75 | -8.08% |

Four of the five made money, so the hit rate is **80%**. The average result is
**+22.8%** over an average of **36 bars** — about seven calendar weeks.

A sixth run is **open right now** — started 2026-08-10, 14 bars in, currently
+6.11%. That one is deliberately excluded from the 80%, because it has not
finished yet. On the chart page it is shown separately, placed against the
five that have.

---

## "Bars" means trading days

Every number here is computed on **daily bars**, and a bar is one **trading
day** — not a calendar day. Weekends and market holidays are not bars.

On PLTR's five completed episodes, 178 bars spanned 257 calendar days, so in
practice **1 bar is about 1.4 calendar days**. Its 36-bar average hold is
therefore roughly **51 calendar days, about seven weeks**.

The chart page offers 5-minute through 4-hour timeframes, but **the track
record is daily-only**. That is deliberate: the daily signal is the one the
Watch List, Alerts and Screeners all use, so the record describes the same
signal those pages act on. Switch the chart to an intraday timeframe and the
strip says so rather than showing numbers from a different series.

## How an episode is measured

The engine labels **every historical bar** with a signal. A run of bars
carrying the same signal is one episode, and it is complete the moment the
signal changes.

- **Entry** is the closing price on the first bar of the run.
- **Exit** is the closing price on the bar the signal changed.
- **Direction is respected.** Buy-family runs are measured long; Sell-family
  runs are measured short, so a SELL run during a decline scores as a **win**.
- **HOLD runs are recorded but score nothing**, because Hold is not a position.

Nothing here is simulated or fitted. Every figure is a direct measurement of
bars the engine had already scored, using the same closing prices the tables
show.

---

## What it is not

**It is not a backtest.** Entries and exits are taken at the closing price of
the bar on which the signal changed. There is no slippage, no commission, no
bid-ask spread, and no next-open execution. Real trading would not have
achieved these numbers exactly.

**It is not a forecast.** An 80% hit rate does not mean the current signal has
an 80% chance of working. It means four of the last five finished up.

**It is not risk-adjusted.** A symbol can show a high hit rate built on many
small wins and one very large loss. The chart page shows the average win and
average loss separately so you can see that.

---

## Read the sample size before you read the percentage

This is the most important caveat, and the numbers from this watch list make
the case:

| Completed episodes | Symbols |
|---|---|
| 1 to 2 | **37** |
| 3 to 4 | 29 |
| 5 to 9 | 14 |
| 10 or more | **0** |

**No symbol in the list has ten completed episodes**, and nearly half have two
or fewer. Across the 80 symbols carrying a hit rate the median is 50%, and the
values run the whole way from 0% to 100% — which is exactly what tiny samples
do.

A symbol showing **100% (n=1)** has won once. That is not a track record; it is
an anecdote. On the Signals & Chart page, anything under three completed
episodes is flagged as too small to lean on.

The cause is simply history: signals are computed on **two years** of daily
bars, and a trend-following signal changes only a handful of times a year. A
near-dated option contract listed weeks ago has no meaningful history at all.

---

## How reliable is this, really?

Judged against professional standards for evaluating a strategy — the bar you
would apply before allocating capital — **this does not meet them, and it is
not close.** Four specific reasons, measured on the current watch list.

### 1. The samples are far too small

Professional evaluation of a trading rule normally wants **30 or more** closed
trades, and often 100+. This watch list has:

```
   n:  minimum 1     median 3     maximum 7
```

A percentage computed on three observations carries almost no information. The
95% confidence interval makes that concrete:

| Displayed | Wins / n | The true rate could be anywhere in |
|---|---|---|
| 100% | 1 / 1 | 21% to 100% |
| 80% | 4 / 5 | **38% to 96%** |
| 57% | 4 / 7 | **25% to 84%** |
| 67% | 6 / 9 | 35% to 88% |
| 75% | 15 / 20 | 53% to 89% |
| 60% | 60 / 100 | 50% to 69% |

The two bolded rows are typical of this list. An "80%" symbol is consistent
with a true rate anywhere from a coin flip to near-certainty. That is not a
measurement you can act on.

### 2. The good-looking numbers are what chance produces anyway

With five episodes and a signal no better than a coin flip, the chance of
showing 80% or higher is **18.8%**. Across 80 symbols you would expect
**15 of them** to look that good by luck alone.

**This list actually has 16.**

That is the single most important number in this document. The high hit rates
here are statistically indistinguishable from noise. Picking the best-looking
symbols out of 141 and treating those numbers as skill is textbook data
mining.

### 3. "Profitable" is a very low bar in this market

A win is any gain above zero. There is no benchmark comparison. Over the same
two-year window **SPY returned +38%** — so a randomly chosen long position
would have shown a high hit rate too, without any signal involved.

Hit rate does not tell you whether the signal beat buying and holding, and on
this evidence it cannot.

### 4. It is a description, not a test

There is no out-of-sample period, no walk-forward validation, no transaction
costs, no slippage or spread — which matters most for the option contracts,
where spreads are widest — and no risk adjustment. No Sharpe ratio, no maximum
drawdown, no position sizing.

**One point in its favour:** there is no look-ahead bias. Each bar's signal is
computed only from data available up to that bar, and episodes are read in
order, so the numbers are at least causally honest.

### So what is it good for?

Use it as **context, not as a decision rule**:

- Sanity-checking a signal you are already interested in.
- Spotting a symbol whose signals have historically been whipsawy, via a low
  hit rate combined with short average holds.
- Reading the **typical swing** figures, which say more than the percentage:
  PLTR's +40.8% best against -6.6% worst tells you these trades tended to give
  a lot back before the signal turned.

Do not size positions from it, do not rank symbols by it, and do not present it
to anyone as a validated performance record. It would need hundreds of closed
episodes, a benchmark, costs, and out-of-sample testing before it deserved that
description.

---

## Why some rows show a dash

A dash means **no completed episodes of the signal this symbol is showing now**
within the two years of bars held.

Currently **61 of 141** signalled symbols show one. That is not an error — most
are option contracts too young to have any history, or symbols whose current
signal is one they have not been in before within the window.

Note that the column is specific to the **current** signal. A symbol showing
`43% / n=7` on STRONG BUY will re-read as its SELL record the moment it flips
to SELL — the number can change even though nothing about the past changed.

---

## It works for sell signals too

Short episodes are scored in their own direction, so falling prices count as
wins:

| Symbol | Signal | Hit rate | Average result |
|---|---|---|---|
| DJT260918C10 | STRONG SELL | 75% (n=4) | +9.34% over 13 bars |
| AVGO260918C400 | SELL | 100% (n=1) | +9.66% over 7 bars |
| VNET | STRONG SELL | 0% (n=1) | -2.84% over 21 bars |

The last two are single-episode records — useful illustrations of exactly the
sample-size point above.

---

## The fuller picture on Signals & Chart

The Watch List column is a summary. Open a symbol on **Signals & Chart** and
the strip under the signal gauge shows the rest:

| Card | Meaning |
|---|---|
| **Prior signals** | How many completed, and the date the history starts |
| **Profitable** | The hit rate, with the raw count behind it |
| **Average result** | Mean return and mean hold length, in trading days |
| **Typical swing** | Average best point reached, and average worst — how much heat a trade normally took before it ended |
| **Current signal** | Where the open trade sits against the closed ones, as a percentile |

For PLTR the typical swing is **+40.8% best / -6.6% worst**. That gap is
informative on its own: these trades tended to give back a lot from their peak
before the signal turned.

---

## Turning it on

Hit rate is an **optional feature**, off by default, enabled under
**Settings → Optional features → Signal track record**.

It costs nothing extra in data: the calculation runs over price bars already in
memory during each refresh, roughly 5 ms per symbol, with no additional network
calls. Switching it on starts a refresh in the background so the numbers appear
without you having to trigger one.

---

## Quick reference

| You see | It means |
|---|---|
| `80%` `n=5` | 5 completed runs of the current signal, 4 finished up |
| `100%` `n=1` | One completed run, it won. Treat as an anecdote |
| `0%` `n=1` | One completed run, it lost. Equally weak evidence |
| `—` | No completed runs of this signal in the last two years |

**Rule of thumb:** read `n` first. Under 3, ignore the percentage. Between 3
and 9, treat it as a hint and nothing more. There is currently nothing in this
watch list strong enough to treat as more than that — the largest sample is 7.
