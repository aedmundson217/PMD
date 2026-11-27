# Premium Market Dashboard — Enhancement Proposals

**Prepared:** 26 August 2026 · **Status:** for discussion — nothing implemented
**Scope:** `market_tracker/` (Flask app, port 5001) as it stands today

---

## Executive summary

The dashboard already carries more surface area than most commercial products in
its class: nine asset classes, six screeners in two modes, live options chains,
BLS and Treasury economic data, an in-house charting engine and seven themes —
all on free, keyless data sources.

**The recommendation of this document is that we stop adding breadth.**

Breadth is the dimension on which we can never win. TradingView covers hundreds
of exchanges. Finviz screens eight thousand tickers. Koyfin has twenty years of
fundamentals. A tenth asset class or an eighth theme moves no one.

What we have that none of them have is **ownership of the signal engine**.
`signal_engine.py` is a full Python port of the WTA indicator. We do not merely
display a signal — we can compute it on any bar of any history, and we know its
internal state. Every competitor shows a number and asks you to trust it. We can
show the number, its track record, and the exact price at which it will change.

Every proposal below is a way of monetising that one asset. Most of them consume
data the application already computes and then discards.

---

## Proposals at a glance

| # | Proposal | Differentiating? | Rough effort | Depends on |
|---|---|---|---|---|
| 1 | Signal track record per symbol | Yes — unique | Medium | none |
| 2 | Distance to flip | Yes — unique | Small | none |
| 3 | Risk arithmetic per row | Partly | Small | 2 |
| 4 | Self-grading alert log | Yes | Small | none |
| 5 | "What changed" digest card | Partly | Small | 1, 2 |
| 6 | Mobile / PWA | No — table stakes | Medium | none |
| 7 | Export and daily brief | No — table stakes | Small | none |
| 8 | Confirmation-confidence history | Yes | Small | schema change |
| 9 | Earnings-date awareness | No — table stakes | Small | none |

"Differentiating" means a competitor structurally cannot copy it without owning
their own indicator. "Table stakes" means every competitor already has it, and
its absence is noticed.

---

# Tier 1 — the differentiators

## 1. Signal track record per symbol

**What it is.** Beside every signal, the historical performance of *that signal on
that instrument*: how many times it has fired, how often it was profitable, the
average move, the average holding period, and where the current open signal sits
against that distribution.

> STRONG BUY · 14 prior signals on AAPL · 71% profitable · avg +6.4% over 19 days
> · current signal 4 days old, +1.2%

**Why it wins.** Every competitor presents a signal as an assertion. We would
present it as a claim with evidence attached. TradingView can technically produce
something similar, but only if the user writes a Pine strategy and reads a
separate backtest panel — a different workflow for a different kind of user.
Nothing in the watch-list category puts a hit rate next to the signal itself.

It also disciplines us. If a symbol's track record is poor, the number says so.
That honesty is consistent with how the rest of the app already behaves: the
"Unknown" VIX band, the dash on un-evaluable screener criteria, the no-signal
badge on short-history option contracts.

**What it takes.** `GET /api/history/<symbol>` already returns the WTA signal on
every bar of a roughly 500-bar daily series. The whole feature is a pure function
over an array we compute anyway:

1. Walk the bar-and-signal array and collect the transitions.
2. Pair each transition with the next to form a closed trade.
3. Aggregate: count, win rate, mean and median return, mean bars held, and the
   maximum favourable and adverse excursion within each trade.
4. Cache per symbol per bar-date; recompute on the daily refresh.

Then add a `Hit rate` column to the watch list and portfolio, and a statistics
strip beneath the signal gauge already on the Signals and Chart page.

**Points to settle before building.** What counts as a closed trade — every
transition, or only a move between signal families? Does a Strong Buy decaying to
Buy count as an exit? Do we report gross price change only, which we can defend,
and stay silent on slippage and costs, which we cannot model? The recommendation
is transitions between families, gross price change, plainly labelled as such.

**Natural extension.** The same aggregation across the whole tracked universe
gives an engine-level scorecard — one page answering "how has the WTA signal
actually performed, across everything we watch, over the last year". Assuming the
numbers hold up, that page is the strongest asset the product could have.

---

## 2. Distance to flip

**What it is.** The price at which the current signal will change, and how far
away it is.

> SELL · flips to BUY at 214.30 (1.8% above)

**Why it wins.** This is the most actionable single number the engine can
produce, and structurally no competitor can offer it. It requires knowing the
indicator's internal state, which means owning the indicator. Everyone else can
tell you what the signal *is*. We can tell you what it is *about to do*.

It also unlocks a genuinely new class of alert: **the pre-alert**. Every product
on the market notifies after a signal changes. We could notify when a symbol
comes within a configurable band of flipping — "AAPL is 0.8% from turning Buy".
That is the difference between a notification and a warning.

**What it takes.** `signal_engine.py` runs an ATR trailing-stop state machine; the
trailing stop level *is* the flip price, and it is already computed on every bar.
Today it is discarded once the trend classification is derived. The work is to
return it alongside the signal, store it in `signal_state`, render it as a column,
and add a proximity threshold to the alert evaluation that already runs on each
refresh cycle.

The one thing to verify carefully is that the level we surface is the true
next-bar decision boundary rather than an approximation — a number this precise
will be trusted precisely. It should be validated against the Pine indicator on a
sample of symbols before it ships.

---

## 3. Risk arithmetic on every row

**What it is.** Given an account size and a risk-per-trade percentage entered in
Settings, each row shows the arithmetic that follows from proposal 2: risk per
share (the distance from price to the flip level), the share count that puts a
fixed dollar amount at risk, and the current open signal expressed as a multiple
of that risk.

**Why it matters.** It moves the product from *information* toward *decision
support*, which is the gap between a free dashboard and something people will pay
for. It is also the natural payoff of proposal 2 — once the flip level is on
screen, the sizing arithmetic is subtraction and division.

ATR(14) is already computed in `indicators.py`, so an ATR-multiple stop can be
offered as an alternative basis for anyone who prefers not to size off the
signal's own level.

**Framing note for the group.** This is a calculator, not advice. It should
present arithmetic on inputs the user supplies and should not recommend a
position. The existing posture — the app is read-only market data and never places
an order — should be restated on that panel.

**What it takes.** Two settings fields, one small helper, three columns. Half a
day, contingent on proposal 2.

---

## 4. Self-grading alert log

**What it is.** Every row in the Alerts tab reports what happened after it fired.

> HOLD to BUY · 12 days ago · at 208.40 · +4.2% since

**Why it wins.** An alert log that scores its own history is rare, and it is the
fastest trust-builder available to us. It also produces an honest aggregate for
the top of the page — "alerts issued in the last 90 days: 47, of which 31 have
moved favourably" — which is the argument of proposal 1 made from the other
direction, with no engine work at all.

**What it takes.** No schema change. The `alerts` table already stores
`from_signal`, `to_signal`, `price` and `created_at`. The outcome is the current
price measured against the stored one, computed at render time from data the page
already loads. This is the cheapest item in the document and possibly the most
persuasive.

---

## 5. "What changed" digest card

**What it is.** The dashboard currently reports *state*. This card reports
*deltas*, and sits at the top of the page:

- Holdings whose signal turned negative since the last session
- Watch-list names that turned positive
- Open positions now inside the proximity band of flipping (proposal 2)
- New screener hits since yesterday

**Why it matters.** It answers the question a user actually opens the app with:
what do I need to look at this morning? Today they must scan several tabs and
assemble that answer themselves. Everything needed already lives in
`signal_state`, `holdings`, `watchlist` and `alerts` — this is aggregation and
layout, not new computation.

It is also the natural body of the daily email in proposal 7.

---

# Tier 2 — table stakes and polish

## 6. Mobile and progressive web app

The app is desktop-only. Every commercial competitor is usable on a phone, and
none of Tier 1 matters to a user who cannot reach the dashboard away from the
machine it runs on.

The work is responsive breakpoints on the table-heavy views, a web app manifest
and an icon set. The app is server-rendered Flask with no framework in the way,
so this is CSS and markup rather than an architectural change. It does raise a
deployment question worth discussing: the app currently binds to
`127.0.0.1:5001` with no authentication, which is appropriate for a local tool
and not appropriate for anything reachable from a phone off the local network.

**This is the largest genuine gap in the product.** It sits in Tier 2 only
because it is not differentiating — it is the price of admission.

## 7. Export and a daily brief

CSV or Excel export on every table, and a scheduled morning summary rather than
only transition-triggered emails. The mailer already exists, the PDF build
pipeline already exists (`build_user_guide_pdf.py` and its siblings), and
proposal 5 supplies the content. Mostly wiring.

Exports matter out of proportion to their difficulty, because they are how a tool
travels — a colleague who receives the spreadsheet has seen the product.

## 8. Confirmation-confidence history

We compute a confirmation percentage — the share of indicator weight agreeing
with the WTA signal — but only for the present moment. Storing it daily gives two
things: a sparkline showing whether conviction is building or thinning, and an
explicit divergence flag when the signal and its confirmation disagree.

> BUY · confirmation 38%, falling

A signal whose supporting indicators are draining away is a materially different
situation from one at 85 percent, and today the two render identically. This needs
one new table and a write on each refresh cycle.

## 9. Earnings-date awareness

`yfinance` exposes the earnings calendar. A row showing a fresh Buy two days
before a release deserves a badge saying so. Small, and it heads off the category
of surprise that users blame the tool for.

Related small items in the same spirit: a price sparkline column, an SPY overlay
on the chart for relative performance, and a command-palette style symbol jump.

---

## Suggested sequencing

**First.** Proposals 1 and 2 together. They share the same walk over the
bar-and-signal array, they are the two items no competitor can copy, and together
they are the product's entire pitch:

> *the only dashboard that tells you how its signal has performed, and when it is
> about to change.*

**Second.** Proposals 4 and 5. Both cheap, both build on the first pair, and both
improve the first ten seconds a user spends in the app.

**Third.** Proposal 3, then 8.

**In parallel, whenever there is appetite.** Proposals 6, 7 and 9, which touch no
engine code and can proceed independently of everything above.

---

## What this document recommends against

- **A tenth asset class.** Nine is already past the point of diminishing returns.
- **An eighth theme.** Seven is an unusual amount of choice as it is.
- **More screeners.** Six screens across two modes and two universes is a wide
  surface; the transcription work behind it was exacting, and a seventh screen
  adds little.
- **A paid live data feed as a headline feature.** The current honest labelling —
  DELAYED where it is delayed, LIVE only where it genuinely is — is a credibility
  asset. Buying a feed trades that for a recurring cost and a new dependency.

The consistent theme: our advantage is depth on a signal we own, not coverage of
things others already cover better.

---

## Open questions for the group

1. **Who is this for** — ourselves, a small circle, or an actual product? The
   answer decides whether proposal 6 and its authentication question are urgent
   or irrelevant.
2. **Are we prepared to publish the scorecard in proposal 1 whatever it shows?**
   Building the measurement and then suppressing the result would be worse than
   never building it.
3. **Every transition, or only family-level changes?** This materially changes the
   reported numbers in proposal 1 and should be decided before, not after.
4. **Is proposal 3 inside the boundary we want to sit on**, given that it edges
   from information toward decision support?
5. **What is the bar for "better than similar products"** — better for us, or
   better for a stranger who has never seen it? Tier 1 serves the first. Tier 2 is
   what the second one notices.
