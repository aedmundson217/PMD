# Screeners vs TradingView

**Why our Screeners tab returns different counts and different names than the
equivalent TradingView stock screens — what we found, what we fixed, and what
is still open.**

Premium Market Dashboard · investigation dated 2026-08-25

---

## Executive summary

We compared our six Classic Screeners against the six TradingView watchlist
filters they were transcribed from (MuscleStocks, NewBuys, Williams %R Buys,
Buy, Hold, Sell). The counts did not match and almost none of the names
overlapped.

**The dominant cause was universe size, not filter logic.** We were screening
81 symbols; TradingView was screening roughly 3,947. No filter change can make
81 symbols yield 1,483 matches.

Alongside that we found and fixed three genuine defects, and corrected one misreading of our own. After the fixes, our
hit-rate per screen sits within a few percentage points of TradingView's on
every screen, and within 0.01 points on the tightest one. The remaining
difference in *absolute counts and specific names* is still universe, and is
now a deliberate, documented trade rather than an unknown.

### What changed

| Finding | Status |
|---|---|
| Holds CCI band — logic correct, but boundary values printed misleadingly | Fixed |
| New Buys — was applying a level test alongside the crossing | Fixed |
| Buys average-volume window — read as 300 sessions, corrected back to 30 | Reverted; no result changed |
| Crossing tests used a 5-session window; TradingView's is same-bar | Fixed |
| Screeners repeated the same expensive work 12 times | Fixed |
| Universe far smaller than TradingView's | Configurable; S&P 500 added |
| Microcap / OTC segment still unreachable | **Open** |

---

## 1. The dominant cause: universe size

At the time of the comparison:

| Screener | Symbols screened |
|---|---|
| Our Classic Screeners | **81** — 60 fixed large caps plus 21 tracked symbols |
| TradingView | **~3,947** |

That is roughly a 49x difference, and it caps everything. 1,483 Buys cannot
come out of an 81-symbol universe; the ceiling is 81.

### How we know TradingView's number

We did not have to guess it. Buy, Hold and Sell partition the CCI axis over the
same price/volume base, so they should sum to the whole screened set:

```
Buy 1,483  +  Hold 1,059  +  Sell 1,405  =  3,947
```

That arithmetic also confirms our own three CCI screens partition correctly:
our Buys, Holds and Sells rates summed to 98.8%, the shortfall being rows with
unevaluable data, which our strict matcher screens out by design.

### Why the *names* differed too

TradingView's result pages are sorted by day change descending, so page one is
dominated by microcaps, biotech and OTC lines — rYoJbaba, AbCellera, TEN
Holdings, Cumberland, Kura, Agenus, and preferred/OTC listings such as
`BNS Pfd 3` and `NONOF`. Our fixed universe contained none of those. Our own
matches (AAPL, MSFT, NVDA and similar) were almost certainly inside
TradingView's 402 Power Stocks, just far down a list sorted by day change,
where a large cap up 1% does not appear near the top.

---

## 2. Holds — the logic was right, the display was not

**The question raised:** the Holds CCI logic looked wrong.

**The specification:** `CCI 20 <= 45 AND CCI 20 >= -45`.

**The finding:** that is exactly what the code did. We tested it at every
boundary value and it agreed with the source filter on all ten cases, both ends
inclusive. No row changed — 23 matches before, 23 after.

Two presentation problems made it look broken.

### The header did not state the condition

It read `CCI 20 in [-45, 45]` — interval notation, which does not visibly state
the two conditions or make clear that both ends are inclusive. It now reads:

```
CCI 20 <= 45 and >= -45
```

### Boundary values printed as the boundary

CVX printed `45` with a tick, under a `<= 45` header. Its raw CCI was
**44.9530**. Criterion values were rounded to zero decimals, so a value sitting
just inside the threshold printed as exactly the threshold, with nothing in the
row to indicate otherwise.

This was not specific to CCI. Every numeric criterion had the same latent
defect:

| Raw value | Printed as | Verdict shown | Reads as |
|---|---|---|---|
| CCI 44.9530 | `45` | pass | contradiction |
| Perf 3M 24.96% | `+25.0%` | fail | contradiction |
| Rel vol 1.1999 | `1.20x` | fail | contradiction |
| Price 2.998 | `3.00` | fail | contradiction |
| Avg vol 99,960 | `100K` | fail | contradiction |

**Fix.** The formatter now takes the thresholds a value is tested against and
raises precision until the printed number falls on the same side of every
threshold as the raw value. Boundary cases gain digits; everything else keeps
the short form. CVX now reads `44.95`; `151` and `-44` are unchanged. All five
cases above now print `+24.96%`, `1.1999x`, `2.998` and `99.96K`, so the tick
or cross always matches the figure beside it.

### One item left as-is

The source filters overlap at the endpoints by construction: Buy is
`CCI >= 45` and Hold is `CCI <= 45`, so a symbol at exactly 45.00 qualifies for
both, and likewise at -45.00 between Hold and Sell. No symbol hit it on the day
we checked — the two result sets had zero overlap. Since this is what the
source filters specify, we left it alone. Making Holds strict
(`-45 < CCI < 45`) would make the three screens partition cleanly, if that is
preferred.

---

## 3. New Buys — crossing, not level

**The question raised:** should New Buys use `CCI 20 > 45`?

**Answer: no.** It is the crossing operator. Three independent lines of
evidence agree.

### Evidence 1 — all eight of TradingView's matches crossed on the latest bar

| Symbol | CCI now | CCI previous bar |
|---|---|---|
| AVTX | 58.3 | 8.1 |
| BHVN | 54.8 | -52.1 |
| BNS | 150.9 | -109.8 |
| CLPT | 158.4 | 41.1 |
| NONOF | 83.6 | 25.0 |
| RLAY | 102.3 | -19.7 |
| TMCI | 109.0 | -62.0 |
| VOR | 98.4 | 12.4 |

Every one has the previous bar below 45 and the latest above — a textbook
same-bar crossing, eight times out of eight.

In our S&P 500 universe, only **8.7%** of names above CCI 45 (17 of 196) had
crossed on the latest bar. If TradingView's rule were merely `> 45`, the
probability that all eight of its matches also happened to cross on that exact
bar is `0.087^8`, or about **3 in a billion**.

### Evidence 2 — only one reading produces the right count

| Reading | Matches in our S&P 500 universe | Extrapolated to 3,947 | TradingView actual |
|---|---|---|---|
| crossed up through 45 | 0 of 502 | ~0 to 8 | **8** |
| `> 45` | 9 of 502 | **~71** | **8** |

The level reading over-predicts by roughly nine times. The crossing reading is
consistent — observing 0 of 502 is entirely normal for a true rate of 0.20%.

### Evidence 3 — the filter chip itself

Five chips in the same New Buys filter bar use a plain greater-than:
`Price > 3 USD`, `Perf, 3M > 15%`, `Avg vol, 30D > 100 K`,
`SMA, 20 > SMA, 200`, `Rel vol > 1.2`. The CCI chip is drawn differently, with
an arrow rather than `>`. That is TradingView's crossing operator.

### What was fixed

An earlier revision applied *both* the crossing and a `CCI > 45` level test.
The level test was removed. A same-bar cross up through 45 already implies the
latest bar is above 45, so the level test only restated half the condition.
New Buys now reads:

```
Price >= $3  |  Perf 3M >= 15%  |  Avg vol 30D > 100K
CCI 20 crossed up 45  |  SMA 20 >= SMA 200  |  Rel vol > 1.2
```

---

## 4. Crossings are same-bar, not a five-session window

Our `_crossed_up()` originally looked back five sessions. TradingView's arrow
operator means the most recent bar only.

The five-session window inflated the hit rate badly. New Buys matched **2.5%**
of the universe against TradingView's **0.20%** — more than twelve times too
many. Narrowing to same-bar was the single largest correction to that screen.

`_crossed_up()` now requires the previous bar at or below the level and the
latest bar above it. It was verified against nine hand-built series: crosses on
the last bar, crossed one and four bars ago, sat above the whole window, sat
below, touched exactly 45 then rose, rose to exactly 45 without exceeding it,
fell through, and a single-bar series. All nine correct.

Both crossing criteria — CCI and Williams %R — share the one implementation, so
Williams %R Buys changed with it.

---

## 5. Average volume — all six screens use 30 sessions

**All six screens use `Avg vol, 30D > 100K`.** This is recorded here only
because the Buy screen's filter chip can be misread.

During this investigation the Buy chip was read as `Avg vol, 300` — a
300-session window — and a separate criterion was briefly added for it. That
reading was wrong and has been reverted. Buys uses the same 30-session window
as every other screen.

**Impact: none.** The Buys match count was 209 with the 300-session window and
209 with the 30-session window. Every symbol in the universe clears 100K on
either window, so nothing moved either when the change went in or when it came
back out. The `avgvol300` criterion and the `volume_avg300` indicator were
removed rather than left in place unused.

If anyone reviewing the source filters reads that chip the same way, this is
the answer: it is 30D.

---

## 6. Strict versus inclusive comparisons

TradingView's chips read `Perf, 3M > 25%` and `SMA, 20 > SMA, 200`. We use
`>=` on both, following an earlier internal decision. This is a knowing
divergence with negligible impact — it only changes a row sitting on the
threshold to the exact decimal — but it is recorded here so it is not
rediscovered as a bug later.

---

## 7. Performance — an earlier estimate was wrong

An initial estimate put a 500-symbol screen at about 53 seconds, based on an
assumption of per-symbol fetching. The code actually batches its download, so
that figure was wrong. Measured properly at 502 symbols:

| Stage | Time |
|---|---|
| Bulk Yahoo download | 45 s |
| Indicator snapshots | 16 s (30.9 ms/symbol) |
| WTA signal engine | 17 s (33.0 ms/symbol) |
| **One cold pass** | **~72 s** |

The bigger problem was structural. The screener cache was keyed per
*(screen, class, mode)*, so all twelve combinations — six screens in two modes
— each repeated the full pass. Clicking through the tab would have cost
**roughly 15 minutes** of duplicated work.

### The fix: share the expensive stage

Bars, indicators and the WTA signal account for about 99% of a screen's cost
and are *identical* for all six screens in both modes. Only the criteria
differ, and evaluating criteria is trivially cheap.

They are now computed once per (class, universe) by a shared `prepare()` stage
that every screen reads from. The build runs on a background thread and **the
API never blocks**: a request arriving mid-build returns immediately with a
phase and progress counters, and the page polls and shows a progress bar.

Measured end to end at 523 symbols:

| Measurement | Result |
|---|---|
| First request during a build | **0.13 s** — returns progress, does not hang |
| Full build | **86 s** — 47 s download, 39 s compute |
| Every screen afterwards | **0.27 to 1.3 s** |
| Cache lifetime | 15 minutes |

So the cost is one build with a visible progress bar, then instant screens.

---

## 8. The universe is now a setting

Under **Settings → Screener universe**:

| Universe | Symbols | First build | Screens after |
|---|---|---|---|
| **Core 60** (default) | 60 large caps + tracked | ~10 s | instant |
| **S&P 500** | 523 (500 constituents + tracked) | ~90 s | instant |

Tracked symbols are unioned in under either setting, so anything on the watch
list or in the portfolio is never invisible to a screen. Only the Stocks class
has an alternate universe; other asset classes use their basket regardless.

Switching the setting starts the build immediately in the background, so it is
usually warm before the Screeners tab is opened. The Screeners page shows the
active universe with a link to change it.

Constituents come from a free CSV, cached locally for a week, with Wikipedia as
a fallback and a stale cache as a last resort — the app never blocks on that
network call.

---

## 9. Where we ended up

Hit-rate is the meaningful comparison, since the absolute counts scale with
universe size. TradingView's rate is its count over its ~3,947 screened
symbols.

| Screen | Ours | TradingView | Our rate | TV rate | Delta |
|---|---|---|---|---|---|
| Power Stocks | 49 | 402 | 9.37% | 10.18% | -0.82 |
| **New Buys** | 1 | 8 | **0.19%** | **0.20%** | **-0.01** |
| Buys | 209 | 1,483 | 39.96% | 37.57% | +2.39 |
| Holds | 119 | 1,059 | 22.75% | 26.83% | -4.08 |
| Sells | 193 | 1,405 | 36.90% | 35.60% | +1.31 |

Every screen is now within a few points, and New Buys — the tightest and most
sensitive screen — is within 0.01 points. For comparison, before these fixes
New Buys ran at 2.5% against TradingView's 0.20%.

**The filters now demonstrably agree. The remaining gap is universe.**

---

## 10. What is still open

Only one name overlaps between our New Buys and TradingView's: **BNS** — and it
appears in ours only because it is a tracked symbol, not because it is in the
S&P 500.

**None of TradingView's eight New Buys are S&P 500 constituents.** AVTX, BHVN,
CLPT, NONOF, RLAY, TMCI and VOR are microcaps, biotechs and an OTC line. It is
arithmetically impossible for our screener to return them under any filter
logic, because they are not in the set of symbols we look at.

Reaching that segment requires a full US listing — roughly 6,000 to 8,000
symbols, available free from NASDAQ Trader's symbol files. Scaling from the
measured 523-symbol build, that is on the order of **15 to 20 minutes**, which
is too slow to build on demand. It would need a nightly pre-compute writing to
disk, with the screeners reading the prepared file.

That is the one remaining item between our screener and TradingView's results.

---

## Appendix — current filter definitions

| Screen | Criteria |
|---|---|
| **Power Stocks** | Price >= $3 · Perf 3M >= 25% · Avg vol 30D > 100K · CCI 20 > 45 · SMA 20 >= SMA 200 |
| **New Buys** | Price >= $3 · Perf 3M >= 15% · Avg vol 30D > 100K · CCI 20 crossed up 45 · SMA 20 >= SMA 200 · Rel vol > 1.2 |
| **Williams %R Buys** | Price >= $3 · Avg vol 30D > 100K · Rel vol > 5 · W%R 14 crossed up -80 · Day change > 10% |
| **Buys** | Price >= $3 · Avg vol 30D > 100K · CCI 20 >= 45 |
| **Holds** | Price >= $3 · Avg vol 30D > 100K · CCI 20 <= 45 and >= -45 |
| **Sells** | Price >= $3 · Avg vol 30D > 100K · CCI 20 <= -45 |

**WTA mode** adds each screen's signal condition on top. **Classic mode** runs
the identical filters with the signal condition removed; the signal is still
reported per row, but never excludes one.

**Matching is strict.** A row passes only when every criterion verifies true. A
criterion that cannot be evaluated for an instrument — no exchange volume,
close-only pricing, no meaningful dollar floor — shows as a dash and
disqualifies the row. An unverifiable filter is not a passed filter.

### Verification note

CCI was independently checked against the standard formula and matches to six
decimal places. Apparent discrepancies against a TradingView chart are
data-snapshot timing, not a difference in the maths.
