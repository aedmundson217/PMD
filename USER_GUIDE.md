# Premium Market Dashboard — User Guide

Trend signals across nine asset classes, with the evidence behind them.
Everything runs on your own machine from free data.

---

## 1. What this is

The dashboard watches whatever you tell it to and gives each symbol one of
five ratings, recomputed from daily price bars every fifteen minutes. When a
rating changes it records an alert and emails you.

The rating comes from the **WTA engine** — an ATR trailing stop combined with
dual adaptive moving averages over a thermo score. It runs locally on your
machine; there is no signal service to subscribe to.

### The five signals

| WTA trend | Signal | Reading |
|---|---|---|
| Strong Up Trend | **Strong Buy** | Trend up and accelerating |
| Up Trend | **Buy** | Trend up |
| Neutral | **Hold** | No clear trend — consolidating |
| Down Trend | **Sell** | Trend down |
| Strong Down Trend | **Strong Sell** | Trend down and accelerating |

Every signal also carries a **Confidence %** — the share of nine independent
indicators (RSI, MACD, moving averages, ADX, Stochastic, Bollinger, 52-week
range, volume) that agree with it. 92% means the evidence strongly backs the
signal; 20% means the signal is fighting the indicators and deserves caution.

---

## 2. Starting the app

Double-click `run_tracker.bat`, or from this folder:

```
venv\Scripts\python.exe app.py
```

Then open <http://127.0.0.1:5001>.

The first load takes about fifteen seconds while prices download and signals
compute. After that everything is cached for fifteen minutes.

First time on a new machine, see `SETUP.md` for the one-off install.

---

## 3. The six tabs

The left sidebar is the workspace. Every tab has a keyboard shortcut, shown
on the right of its row.

| Tab | Key | What it's for |
|---|---|---|
| **Dashboard** | `D` | The whole market at a glance |
| **Markets** | `M` | Browse any of nine asset classes |
| **Screeners** | `C` | Six fixed screens for finding candidates |
| **Signals & Chart** | `S` | Deep dive on one symbol |
| **Watch List** | `W` | Everything you follow |
| **Portfolio** | `P` | What you actually own |
| **Alerts** | `A` | Every signal change, and what was emailed |
| **Settings** | `,` | Themes, chart style, data, email |

Press `?` anywhere for the shortcut list, `/` to jump to the search box, and
`R` to refresh all signals.

### Dashboard — the whole market at a glance

Open here. The **Market Trend Signal** hero gives the S&P's rating, how long
it has held, and the confirmation score behind it. Beside it sit the VIX and a
**Risk Level** (Low through Extreme) derived from the VIX and how many sectors
are bullish.

Below: index cards, your portfolio's health, signal breadth across everything
you track, sector rotation, forex, crypto, today's biggest movers among your
symbols, recent alerts and a watch list preview.

Every table on this page is ordered by **today's move, biggest gain first**.

The right rail has quick actions — add a symbol, chart a symbol, refresh — and
**Watch Notes** for jotting down why you're watching something.

### Markets — nine asset classes

One row of pills: Stocks, Funds, Futures, Forex, Crypto, Indices, Bonds,
Economy, Options. Each loads its own basket with the same columns, so you
learn the table once.

**Economy** is the odd one out — it shows economic statistics (unemployment,
CPI, payrolls, treasury yields, oil, gold) rather than tradeable instruments.
Arrows mark whether a series moved the healthy way; a level like a bond yield
shows direction only, because a rising yield is not good or bad on its own.

**Options** shows live chains: calls and puts nearest the money with bid, ask,
volume, open interest and implied volatility, plus an expiration picker.

### Screeners — finding candidates

Six fixed screens, each a set of price/volume/momentum filters plus a WTA
signal condition:

| Screen | Looks for |
|---|---|
| **Power Stocks** | Established leaders: strong 3-month momentum, hot CCI, 20-day above 200-day, Strong Buy |
| **New Buys** | Fresh strength: CCI crossed up through 45 on the latest bar |
| **Williams %R Buys** | Momentum bursts — deliberately strict, usually empty |
| **Buys** | Anything liquid with a hot CCI and a Buy-family signal |
| **Holds** | Consolidating names: CCI between -45 and 45 inclusive, sitting at Neutral |
| **Sells** | Confirmed weakness |

**Two modes**, chosen by the top pill row:

- **WTA Screeners** — the base filters *plus* the screen's signal condition.
- **Classic Screeners** — the identical base filters with the signal condition
  removed. Purely price, volume and momentum.

Classic is the wider net. Holds returns 6 names with WTA applied and 23 in
Classic, because the signal is no longer excluding anything — a Classic Holds
result can carry a Strong Buy or a Strong Sell. Each row still shows its
signal in the `WTA*` column so you can see it; it just doesn't filter.

Switch screens with the second pill row, asset class with the third.

Each row shows **✓ or ✗ for every criterion with the actual value**, so you can
see exactly why something passed or failed. A **–** means the criterion cannot
be evaluated for that instrument (forex has no exchange volume, mutual funds
have no intraday range) — and because matching is strict, that screens the row
out too. An unverifiable filter is not a passed filter.

Two extras worth knowing:

- **Near Misses** (collapsible) lists symbols with the right signal that failed
  only on the numbers — often more useful than the passes.
- **FILTERS ONLY** in the summary counts symbols that clear every number but
  not the signal rule — your "would match if the signal turned" list. Switch to
  **Classic Screeners** to see them, since Classic runs the same filters with
  the signal condition removed.

## Email alert rules

**Watch-list symbols have always alerted** — every tracked symbol raises an
alert on a signal change, and email is on by default. What was missing was any
way to see or control it, because the per-symbol switch only existed on the
Portfolio tab.

Now both lists have an **Alert** column with the same bell toggle, and the
Alerts tab has an **Email alert rules** panel that treats the two lists
separately:

- **Portfolio alerts** — symbols you hold. A symbol you both hold *and* watch
  is judged here, because that is where the money is.
- **Watch list alerts** — symbols you watch but do not hold.

Each has a master on/off and its own set of transitions. That matters once a
watch list gets long: you can say *"holdings — tell me about every change;
watch list — only when something turns into a Buy"*, so watch-list noise
cannot bury an alert that costs you money.

Three switches, in order of authority:

1. The **per-symbol** bell on the Watch List or Portfolio. Off means silent,
   whatever the rules say.
2. The **list master switch**. Silences one list without touching the other.
3. The **transition set** for that list.

Emails already say which list a symbol came from: *"Portfolio Alert for symbol
X"* if you hold it, *"Alert for symbol X"* if you only watch it. The in-app
Alerts list is never filtered by any of this — it records everything.

## The Earnings screen

The seventh screen on the Screeners tab: everything in your universe reporting
in the next **15 trading days**, soonest first.

| Reports | Earnings date | Timing |
|---|---|---|
| in 2 trading days | 2026-09-01 | After close |

Each row also carries its current signal, which is the point of the screen —
you can see DELL going into its print on a **Strong Buy** and AVGO on a
**Sell**. The Watch column lets you add either without leaving the page.

Scoped by the universe setting: the S&P 500 gives around twenty names. The raw
feed carries about 360, but 94% are microcaps and closed-end funds.

The signal is **not** a filter here, and there is no Near Misses panel — a near
miss would just mean "does not report in the window", which is everything else.

## The daily earnings report

**Settings → Daily earnings report.** Off by default. One email each morning
listing everything reporting today, tomorrow and in two trading days, scoped
to the S&P 500 plus everything you track — about three names on a normal day.

The time is **New York time**, so 09:00 stays 09:00 in New York through
daylight saving. The card shows you the current New York time so there is no
guessing. **Send one now** mails one immediately.

Two limits worth knowing. It is checked by the same background loop that
refreshes signals, so the mail lands within your refresh interval of the hour
you pick rather than exactly on it. And it only fires **while the dashboard is
running** — if the app is closed at 9am, no email. For a guaranteed send,
schedule `earnings_watchlist_alerts.py` in Task Scheduler instead.

## Turning alerts on or off in bulk

Above each table on the **Watch List** and **Portfolio** is a line reading e.g.
*"Email alerts — 203 on of 203 symbols shown"*, with a single button whose
label says what it will do: **Turn all alerts OFF** when everything is on,
**Turn all alerts ON** otherwise.

It applies to the rows currently shown, like the Remove All checkbox — so
filter to Crypto first and it toggles those eight only. On the Portfolio it
works per *symbol* rather than per lot, since the preference is per symbol.

This is the per-symbol switch, the most specific of the three. *Which* changes
email you is still set by the list rules on the Alerts tab.

## Portfolio vs watch-list alerts

The Alerts tab has a **Source** filter above the class pills — *All / Portfolio
/ Watch list* — and every row carries a Source badge. A symbol you both hold
and watch counts as **Portfolio**, matching the email rules.

The two filters combine, so *Portfolio + Options* shows exactly the option
holdings that changed.

### Muting oscillation

Near-dated options especially will bounce across a signal boundary and send
you the same alert repeatedly. **Mute repeats for _n_ minutes** on the rules
panel handles that.

It is **not** a cooldown. It mutes only a *return to a signal already emailed*
for that symbol inside the window. A move somewhere **new** always emails
immediately, however soon it happens — so a genuine reversal is never delayed.
That is why a longer window is safe here.

The default is 90 minutes, chosen by measurement rather than guesswork:
HPQ260918C30 flapped Hold/Strong Buy six times on 27 August, its repeats
47&ndash;78 minutes apart. At 30 and 45 minutes nothing was muted, 60 gave four
emails, and 90 gave two — one per direction. Set 0 to disable.

The in-app Alerts list always records everything; this only gates email.

## Deleting several at once

Both the **Watch List** and **Portfolio** have a checkbox beside each row's
&times;, and one in the table header that ticks every row shown.

Tick what you want gone, then press **Delete selected**. The button stays
greyed out until something is ticked, the count beside it reads *"3 of 203
selected"*, and chosen rows are tinted so you can see the damage before you do
it. A confirmation lists what is about to go.

The header box takes **every row currently shown** — so if you have filtered
to one asset class, it takes that class only. To clear everything, switch to
**All** first, then tick the header box.

Two differences worth knowing:

- On the **Watch List** a row is a symbol.
- On the **Portfolio** a row is a *lot*. The same symbol bought twice at
  different prices has two rows and two boxes, and deleting one leaves the
  other alone.

Removing a symbol also clears its cached signal — but only if nothing else
still refers to it. A symbol you hold *and* watch keeps its signal when you
delete it from one of them.

## What changed — what to do

The first card on the Dashboard. Everything else on the page tells you what
things *are*; this tells you what *moved*, and what it is worth.

- **Held — signal turned negative.** Positions currently on a Sell signal,
  with their value and unrealized gain. Recently turned ones sort first and
  say "today" or "yesterday"; older ones show the date the signal started.
- **Watched — turned positive.** Watch-list names that crossed into Buy in the
  last 5 sessions. Only actual changes appear here.
- **Close to a signal change.** Where the engine's two lines have nearly
  converged. The Gap figure is the distance between them as a share of that
  symbol's normal gap — they cross at zero.
- **Reporting this week.** Only when the earnings feature is on.

The header totals the money in positions signalling exit. If nothing needs a
decision, it says so.

## Optional features

Both are off until you turn them on in **Settings → Optional features**, and
both start their work in the background the moment you do.

### Signal track record

Scores every past signal this symbol produced and shows where the current one
sits against them — a strip under the gauge on Signals & Chart, and a **Hit
rate** column on the Watch List reading e.g. `60%` with `n=5` beneath it.

Read it as history, not a promise. It measures closed episodes at closing
prices with no costs or slippage, over the two years of bars held. Under three
episodes the strip warns you the sample is too small to lean on. A `—` means
no prior episodes of the *current* signal exist in that window.

### Earnings date badge

Flags symbols reporting within a week: `ER 2d` beside the ticker on the Watch
List, the full date on the chart page, and its own section in the digest. A
signal is computed on price history alone — it knows nothing about the report.

### Signals & Chart — one symbol in depth

Type any ticker; it does not have to be on your watch list.

The **signal gauge** under the chart buttons gives the verdict at a glance — a
five-zone dial with a needle on the current rating. The **candles are colored
by the signal itself**, so the indicator's whole history is readable at once,
and ▲/▼ mark every bar where it flipped.

**Six timeframes** — 5m, 15m, 30m, 1H, 4H and D. The range buttons relabel
themselves to match, so on a 5-minute chart they read 1D / 5D / 15D / Max
rather than 3M / 6M / 1Y / 2Y.

Switching timeframe recomputes the signal on those bars, so the candle colours
and the gauge follow whichever timeframe you're looking at. A line under the
chart says which. **The rest of the app stays daily** — watch list, alerts and
screeners are daily-signal products, and mixing the two would make an alert
mean something different from the row that produced it.

Intraday history is capped by the data source: 60 days below the hour, two
years at the hour and above. A 5-minute chart therefore has about 4,700 bars
of history, which is ample for the engine.

Three chart styles, switched instantly:

| Style | Best for |
|---|---|
| **Candles** *(default)* | Stocks, funds, futures, crypto |
| **Bars** | **Forex** — see the note below |
| **Line** | Long ranges, or a clean read of trend |

*Forex tip:* Yahoo's daily FX open and close are taken at almost the same point
of the 24-hour session, so the candle body is nearly zero — those are real
dojis, not a glitch. **Bars** shows open and close as ticks that stay visible,
which reads far better for currencies.

Below the chart, **Signal Confirmation** lists all nine indicators marked
bullish, bearish or neutral against the signal, and **Free Indicators** gives
the full numeric set.

### Watch List — everything you follow

You can keep more than one watch list — a switcher at the top of the page
lets you create, rename, delete and jump between them (for example a "Core"
list and a separate "Speculative" list). Every asset class can live on any
list. Each row shows last price, day change, signal, how long it has held,
the move since, and confidence.

Filter by asset class with the pills; the counters and the delayed-data banner
describe what's on screen, never counts you can't see. The class filter and
the list switcher work together — you're always looking at one asset-class
filter within one watch list.

The **Symbol** box suggests symbols for whichever class is selected — start
typing to filter. Suggestions are a shortcut, not a limit: any symbol Yahoo
Finance or Coinbase knows will work and gets filed under its own class.
Symbols you add from Screeners or Markets land on whichever watch list is
currently selected.

Signals, alerts and history stay shared across every list — the same symbol
followed on two lists is still tracked once. A list holds only *which*
symbols you're following, not a second copy of their data. Deleting a list
removes its membership only; the symbol keeps its signal history if it's
still followed elsewhere, and is simply no longer computed for you if it isn't.

### Portfolio — what you own

Just like the watch list, you can hold more than one portfolio — the same
switcher lets you create, rename, delete and jump between them (for example
to separate a taxable account from a retirement account). Every field below
applies within whichever portfolio is currently selected.

Holdings carry shares, buy price and buy date, so you get live value and
gain/loss in dollars and percent alongside the signal. Same class filter, with
each chip's tooltip showing that class's total value.

The **Alert** column is a per-symbol email switch: 🔔 ON emails you on every
signal change for that position, 🔕 OFF silences the email but still logs it.

This screen exists to surface a specific tension: a position can be up 20% *and*
on a Sell signal at the same time.

### Alerts — the history

Every signal change ever recorded, newest first, unread highlighted.

Two independent filters. The **asset class** pills work as everywhere else. The
**transition filter** decides which changes you see — Buy → Hold, Hold → Buy,
Buy → Sell and so on. Strong Buy counts as Buy, so one tick catches both.

By default the transition filter is **view-only**: everything is still emailed,
so a filter can never cause you to miss a change. Tick *"also apply to email
alerts"* to narrow the inbox to match.

---

<!-- BEGIN SCREENS -->

## 4. Screen by screen

Each screen below, with what every field on it means. Field descriptions come from **DATA_ELEMENTS.md**, the data dictionary, so the two documents cannot disagree. Backticked names are the actual database columns or settings keys, should you need to look one up there.

### Dashboard — market trend

The top of the Dashboard. One card for the market as a whole, then the four index cards.

<img src="screenshots/d1-dashboard-top.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Market Trend Signal** | The WTA signal computed on SPY, standing in for the market. Same five values as any other symbol. |
| **as of** | `signal_state.updated_at` — when this was last refreshed. |
| **S&P (SPY) / VIX** | Latest price and day change, from `signal_state.price` and `day_change_pct`. |
| **Risk level** | Derived from VIX plus the share of sectors bullish. Descriptive, not a recommendation. |
| **Confirmation** | `signal_state.confidence`, 0–100: the share of free-indicator weight agreeing with the signal. |
| **Index cards** | SPY, QQQ, DIA, IWM with price, day change, signal, 1M/3M returns, RSI and ADX. |

### Dashboard — what changed, what to do

Every other card shows **state**. This one shows **deltas**: what moved, sized by what it is worth to you.

<img src="screenshots/d5-digest.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Held — signal turned negative** | Holdings whose `signal` is Sell-family, with position value and unrealized gain. |
| **Watched — turned positive** | Watch-list symbols that **transitioned** into Buy inside the last 5 sessions, from the `alerts` table. |
| **Close to a signal change** | `signal_state.flip_ratio` at or below 0.35 — the engine's two lines have nearly converged. They cross at 0. |
| **Reporting this week** | Earnings inside 7 days, when that optional feature is on. |
| **Value / Unrealized** | `holdings.shares` x current price, and that minus `shares x purchase_price`. |
| **Turned** | How long ago the transition was, from `alerts.created_at`; otherwise the date in `signal_state.signal_since`. |

### Dashboard — movers, alerts, watch list

The lower Dashboard cards.

<img src="screenshots/d4-dashboard-lists.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Top Movers** | Your own tracked symbols ranked by `day_change_pct`, not a generic market list. |
| **Recent Alerts** | The last eight rows of the `alerts` table, unread ones highlighted via `alerts.read`. |
| **Source** | Portfolio or Watch list. Held wins over watched, matching the email rules. |
| **Change** | `alerts.from_signal` to `alerts.to_signal`. |
| **Price** | `alerts.price` — the price at the moment of the transition. |
| **Watch List preview** | Price, day change, signal, how long it has been in force, and confirmation score. |

### Markets

Nine asset classes behind one row of pills. Every class is priced from free data, and each panel says where its data came from.

<img src="screenshots/m1-markets-stocks.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Class pills** | `asset_class` — stock, fund, futures, forex, crypto, index, bond, economy, option. |
| **Last / Day %** | `signal_state.price` and `day_change_pct`. Tables sort by Day % descending by default. |
| **Signal** | The WTA signal for that symbol, computed on daily bars. |
| **Source badge** | `signal_state.price_source` — Yahoo delayed, Coinbase RT, IBKR RT. |
| **RSI / ADX** | Relative Strength Index 14 and Average Directional Index 14. |

### Screeners — WTA mode

Price, volume and momentum filters computed locally, **plus** the screen's signal condition.

<img src="screenshots/r5-screeners-wta.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **MODE** | WTA Screeners or Classic Screeners. |
| **SIGNAL RULE** | Which signals qualify for this screen. Stated rather than implied. |
| **MATCHES** | Rows passing every criterion **and** the signal rule. |
| **FILTERS ONLY** | Rows clearing every number but not the signal — visible under Classic. |
| **UNIVERSE** | Symbols screened: 60-name core or S&P 500, plus everything you track. |
| **Criterion columns** | One per entry in `screeners.CRITERIA`, each showing a tick, a cross, or a dash with the actual value. |
| **Dash** | Cannot be evaluated for this instrument. Matching is strict, so a dash screens the row out. |

### Screeners — Options 5m

Option contracts on underlyings that carry a **Buy or Strong Buy on the 5-minute chart** and sit at or above their **200-period 5-minute SMA**. None of the WTA or Classic filters apply — this screen runs its own intraday pass, which is why the mode and asset-class pills disappear on it. The signal and the moving average belong to the **underlying**, not the contract: Yahoo keeps no intraday history for option contracts, so a 200-period average on a contract would need 2.6 sessions of bars that do not exist. The contracts are what the screen returns.

<img src="screenshots/r8-screeners-5m.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **WTA 5m** | The underlying's signal on the 5-minute chart. Buy family only — this screen looks for entries. |
| **vs 200 SMA** | `cross UP` is a fresh same-bar cross; `above +x%` has been above for a while. Crosses sort first. |
| **QUALIFIED** | Underlyings meeting both conditions. Usually far more than are shown — being above an average is a weak test, so the strongest 25 are fetched. |
| **BAR** | The 5-minute bar the signals were computed from. Yahoo runs ~15 minutes behind, which is three bars. |
| **Staying current** | The screen is rebuilt in the background as each bar closes, during market hours only. The Screeners page does not refresh itself, so reload to pick up a newer bar — it will be instant, not a 60-second wait. |
| **Strike / DTE / Bid / Ask / IV** | The contract itself: near-the-money calls on the nearest expiry at least 7 days out. |
| **% since signal** | The **underlying's** move since that 5-minute signal began — the contract has no intraday history to measure from. |
| **Since** | The exact 5-minute bar the signal started on, not just the day. |
| **Delta / Theta** | Computed from the chain's IV, the strike and the underlying price. Theta is per contract per day, as on the Portfolio. |
| **Clicking a row** | Opens the chart on the **5-minute** timeframe it was found on, without changing your stored default. |
| **Watch** | Adds the contract to the watch list, so it can be tracked after the screen has moved on. |

### Screeners — Earnings

Everything in the current universe reporting inside the next 15 trading days, soonest first. **Reports** counts trading days, not calendar days, with US market holidays excluded, so a Friday print reads as *in 1 trading day* on Thursday and never as *in 3 days* over a weekend. **Earnings date** is the confirmed or estimated date from the calendar feed; **Timing** is *Before open* or *After close*, and shows a dash where the feed does not say — which is most of the time. The signal is shown but is not a filter here: you want everything that reports, whatever its trend is doing, which is also why this screen has no Near Misses panel. The **Watch** column adds or removes the symbol from your watch list without leaving the page.

<img src="screenshots/r7-screeners-earnings.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **SIGNAL RULE** | `not applied — base filters only`. A calendar screen does not filter on the signal. |
| **MATCHES** | Names in this universe reporting inside the window. |
| **UNIVERSE** | Symbols screened: 60-name core or S&P 500, plus everything you track. |
| **SIGNAL** | The WTA signal the name carries into its print. Shown, never used to include or exclude. |
| **REPORTS** | Trading days until the print: `TODAY`, `in 1 trading day`, `in 2 trading days`, … |
| **EARNINGS DATE** | The date itself, confirmed or estimated, from the Finnhub calendar. |
| **TIMING** | `Before open` / `After close`, or a dash where the feed does not say — most entries. |
| **WATCH** | Last column, after the criteria. `+ ADD` / `✓ ON` toggles the symbol on the watch list in place. |
| **Near Misses** | Absent by design: a near miss would only mean *does not report in the window*. |

### Screeners — Classic mode

The identical filters with the signal condition removed entirely.

<img src="screenshots/r6-screeners-classic.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **WTA* column** | Still reports each symbol's signal, but it never excludes a row. The asterisk marks it as information, not a filter. |
| **Near misses** | Rows that failed on the numbers, with the failing criterion visible. |
| **Universe** | Set on the Settings tab: `screener_universe` is `core` or `sp500`. |

### Signals & Chart

Chart any ticker in any asset class — it does not have to be tracked.

<img src="screenshots/c1-chart-stock.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **SIGNAL** | `signal_state.signal`, with the gauge pointing at the same value. |
| **LAST** | `signal_state.price`. |
| **SIGNAL SINCE** | `signal_since` — first bar of the current unbroken run. |
| **% SINCE SIGNAL** | `change_pct` — move from `price_at_signal` to now. |
| **Timeframe buttons** | 5m, 15m, 30m, 1H, 4H, D. Everything outside the chart uses D. |
| **Chart style** | Candles, Bars or Line. Bars read best for forex, where open and close sit almost on top of each other. |
| **Bar colour** | The WTA signal on that bar, from the engine's per-bar history. |

### Signals & Chart — confirmation

The evidence behind the signal, computed locally from the same free bars.

<img src="screenshots/c2-chart-detail.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **CONFIDENCE** | `signal_state.confidence` — share of indicator weight agreeing with the signal. |
| **Indicator rows** | Price vs SMA 50/200, the 50/200 cross, MACD histogram, RSI, ADX, Stochastic, Bollinger position, 52-week range position. |
| **Arrow** | Whether that indicator agrees with the signal, disagrees, or is neutral. |
| **Green bar** | Bullish indicator weight as a share of the total. |

### Signals & Chart — track record

How this symbol's past signals of the current type actually resolved. Optional feature; see the separate **Hit rate** document for how far to trust it.

<img src="screenshots/c5-track-record.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **PRIOR SIGNALS** | `record.n` — completed episodes of the current signal, and the date history starts. |
| **PROFITABLE** | `record.win_rate` — the Hit rate, with the raw count behind it. |
| **AVERAGE RESULT** | `record.avg_return` over `record.avg_bars` **trading days**. |
| **TYPICAL SWING** | `avg_mfe` and `avg_mae` — average best and worst point reached inside a trade. |
| **CURRENT SIGNAL** | The open episode placed against the closed ones, as a percentile. |
| **EARNINGS** | Next report date, when that optional feature is on. Only reports inside 7 days are flagged. |

### Watch List — option contracts

Contracts you watch but do not hold carry the same delta and theta as held ones, with one difference: the figures are **per contract**, marked as such. There is no position to scale them to, and a position theta of zero would read as *this costs nothing to hold* rather than *you hold none of it*. Per-contract decay is also the number that matters before taking a position, which is what a watch list is for.

<img src="screenshots/l22-watchlist-greeks.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Δ** | Delta per 1.00 of the underlying — how much this contract tracks it. |
| **Θ/d per contract** | Daily decay for one contract, explicitly labelled. |
| **Why not a position figure** | Nothing is held, so there is nothing to scale to. |
| **Held instead?** | The Portfolio shows the same contract scaled to the position you actually own. |

### Watch List

Filterable by class, and by which watch list is selected — a switcher above
the table lets you create, rename, delete and switch between as many watch
lists as you want. New symbols (typed here, imported, or added from Screeners
or Markets) go onto whichever list is currently selected; the browser
remembers your last choice.

<img src="screenshots/l1-watchlist.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Symbol** | `watchlist.symbol`. Option contracts are shown short — `EXEL260918C60`, never the padded OCC form. |
| **Class** | `watchlist.asset_class`, detected from Yahoo's quoteType with a symbol-shape fallback. |
| **Last / Day %** | `signal_state.price` and `day_change_pct`. |
| **Data** | `price_source`, plus `quote_time` when a real-time quote was used. |
| **ST Trend** | `st_trend` — short-term ATR trailing-stop state, Up or Down. Faster than the signal. |
| **Signal** | `signal_state.signal`. NO SIGNAL means too little history, not neutral. |
| **Signal Since / Price @ Signal / % Since Signal** | `signal_since`, `price_at_signal`, `change_pct`. |
| **Conf.** | `confidence`, 0–100. |
| **Hit rate** | `tr_win_rate` with `tr_n` beneath it. A dash means no completed episodes of the current signal. |
| **Alert** | `alert_prefs.email_enabled` for this symbol. Absent row means ON. |

### Watch List — all alerts on or off

The per-symbol email switch, applied to a whole list at once.

<img src="screenshots/l11-alerts-toggle.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **N on of M shown** | Counted from `alert_prefs.email_enabled` across the rows currently displayed. |
| **Turn all alerts ON/OFF** | The label is derived from that tally, so it always states what it will do. |
| **Scope** | Applies to the rows shown. Filter to one class first and it toggles only that class. |
| **Portfolio** | Works per **symbol**, not per lot, because the preference is stored per symbol. |

### Watch List — bulk delete

Checkboxes beside each row's remove button, and one in the header.

<img src="screenshots/l7-watchlist-bulk.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Remove All** | The header checkbox. Ticks every row **currently shown** — filtered views take that class only. |
| **Delete selected** | Disabled until something is ticked. Confirms with a list of what will go. |
| **Row tint** | Selected rows are tinted so the scope is visible before you commit. |
| **Portfolio behaviour** | A row is a **lot** (`holdings.id`), so deleting one lot leaves other lots of the same symbol alone. |

### Settings — option contract multiplier

A US equity option contract is 100 shares and the quote is per share, so one contract at 9.05 is a **905.00** position, not 9.05. Every value and P&L figure in the app — Portfolio, Dashboard, the digest and the exit-alert emails — multiplies by this number, from one shared calculation, so they cannot drift apart. Getting it wrong understates the totals, but the worse error is the percentage: an unmultiplied contract is weighted below a small stock lot, so the headline return ends up describing the equities while appearing to describe everything.

<img src="screenshots/l19-settings-multiplier.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Shares per contract** | The default applied to **new** option holdings (`option_multiplier`). |
| **Save default** | Changes the default only. Holdings you already have keep their stored value — a stored multiplier is a fact about a specific contract. |
| **Set for this contract** | Overrides one symbol, for adjusted contracts. |
| **Adjusted contracts** | A split or special dividend can leave a contract on 10 or 50 shares; index options have their own multipliers. |
| **Overrides table** | Lists any contract whose multiplier differs from the default. Absent when there are none. |
| **On the Portfolio row** | Shares shows `1 ×100`. Buy Price and Last stay per share as quoted; Value and Gain/Loss are the whole position. |

### Portfolio — option positions

Option rows carry three things a stock row does not. **Shares reads `1 ×100`** — a contract is 100 shares and the quote is per share, so Buy Price and Last stay per share as quoted while Value and Gain/Loss are the whole position. **Delta and theta** sit under the symbol: delta is how much the contract moves per 1.00 of its underlying, theta is what the position loses to time each calendar day. And the two summary chips state what the option book actually is — **delta exposure**, the equivalent amount of stock it behaves like, and **daily decay**, what it costs to hold. Dollars invested is what you paid; delta exposure is the size of the bet, and the two are rarely close.

<img src="screenshots/l21-portfolio-greeks.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Shares `1 ×100`** | Contracts and the multiplier. Buy Price and Last are per share; Value and Gain/Loss are the position. |
| **Day %** | Today's move. On an option row it is the **contract's** move, with the **underlying's** shown beneath it — a thin contract can print +100% on a single tick while the stock has barely moved, so the second line is the check. |
| **Since Buy %** | Gain or loss since you bought. Renamed from a bare `%` when Day % arrived — two adjacent percentages meaning different things is a trap. |
| **Δ** | Delta per 1.00 of the underlying. A 0.15-delta call barely responds to the signal its row shows; a 0.85-delta one closely does. |
| **Θ/d** | Theta for the whole position, per calendar day. |
| **OPTIONS DELTA EXPOSURE** | Equivalent stock across every contract that has greeks. Named for options because it covers only them — the stock side of the book is already its own dollar figure. |
| **OPTIONS DAILY DECAY** | What the option book loses each day if nothing moves. |
| **NOT PRICED** | Contracts with no implied volatility on file. Left without greeks rather than given a default — an invented volatility yields a confident-looking delta. |
| **Tooltip** | Names the IV used and the date it was taken, so the age of the input is visible. |

### Portfolio

Positions valued live, carrying the same signals as the watch list. Filterable
by class, and by which portfolio is selected — the same switcher pattern as
the Watch List lets you create, rename, delete and switch between as many
portfolios as you want (for example a taxable account and a retirement
account tracked separately). New holdings go into whichever portfolio is
currently selected.

<img src="screenshots/l3-portfolio.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Shares** | `holdings.shares`. **Options are counted literally** — no 100x multiplier — so enter contracts x 100 for true exposure. |
| **Buy Price** | `holdings.purchase_price`. Cost basis is shares x buy price. |
| **Buy Date** | `holdings.purchase_date`. Reference only; not used in any calculation. |
| **Value** | shares x current price. |
| **Gain/Loss and %** | Value minus cost basis, absolute and percent. |
| **Alert** | Per-symbol email switch, as on the watch list. |
| **Totals** | Total investment, current value, and aggregate gain/loss across the filtered rows. |

### Portfolio — options

Option rows show three things the engine cannot give them. **The underlying's signal**, written `AAPL ▸ Hold` — the contract itself has none, because an option's price series is too short and thin for a trend engine, and the app says whose signal it is rather than passing a stock signal off as a contract signal. **Moneyness and distance from the strike**, `OTM -3.1%`, which is arithmetic against the underlying's price rather than a forecast. And the days left on the contract. Every option row carries the calendar days left on its contract, from 21 days down. The badge greys at distance, turns solid inside five days, and goes red inside two. A contract past its date shows **EXPIRED** and is no longer priced or signalled — a dead contract cannot flip, so letting it produce Hold→Buy alerts would be pure noise. It is never removed for you: how it closed — worthless, assigned, or sold early — is P&L only you know, and this row is the app's only record that it existed. **Remove expired** appears only when there is something to clear, and touches nothing else.

<img src="screenshots/l13-portfolio-expiry.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **`ROOT ▸ Signal`** | The **underlying's** signal, never the contract's. Alerts fire once per underlying, not once per contract. |
| **`ITM` / `ATM` / `OTM`** | Where the underlying sits against the strike. `ATM` is a 1% band. `OTM` is shown in red. |
| **Percentage beside it** | How far the underlying is from the strike, signed toward profit — so a call and a put both read positive when through the strike. |
| **Symbol badge** | Calendar days to expiry, shown from 21 days in. Calendar days, as expiry is quoted. |
| **EXPIRED** | Past its date. Excluded from pricing and from signal alerts. |
| **Remove expired (n)** | Deletes only contracts past expiry, from this list. Absent when there are none. |
| **Signal / ST Trend** | Often `NO SIGNAL — not enough history`: an option's bar series is too short and thin for the engine. |

### Alerts — option expiry

The expiry ladder fires at 10, 5 and 2 days before expiry and again on expiry morning, once per contract per rung. Unlike a signal change there is nothing here to filter or mute: expiry is arithmetic on a date fixed when the contract was written, so it fires exactly when it should and never falsely. **Days left** can be smaller than the rung — a contract that crosses five days over a weekend is still warned, at four, rather than skipped for missing the day exactly.

<img src="screenshots/l14-alerts-expiry.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Fired** | When the warning went out. |
| **Warning** | Which rung: the 10-, 5-, 2-day or expiry-morning notice. |
| **Days left** | Calendar days actually remaining when it fired. |
| **Moneyness** | `ITM` / `ATM` / `OTM` against the underlying at the time. **OTM** inside five days is shown in red — that is the shape of a total loss, not a drawdown. |
| **Dedupe** | One row per contract per rung, enforced by the table's primary key. |

### Alerts

The permanent log of every signal transition on any tracked symbol.

<img src="screenshots/l4-alerts.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Time** | `alerts.created_at`. |
| **Symbol** | `alerts.symbol`. |
| **Source** | Portfolio or Watch list — held wins over watched. |
| **Class** | Asset class of the symbol. |
| **Signal Change** | `from_signal` to `to_signal`. |
| **Price** | `alerts.price` at the moment of the change. |
| **Unread highlight** | `alerts.read` = 0. Drives the sidebar badge. |
| **Alert Filter** | A **view** filter over transition keys. It does not suppress email unless you tick the box saying so. |

### Alerts — portfolio vs watch list

Two independent filters: source, then asset class.

<img src="screenshots/l9-alerts-source.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Source pills** | All / Portfolio / Watch list, with counts. A symbol you both hold and watch counts as Portfolio. |
| **Class pills** | Counted **after** the source filter, so each number matches what clicking it shows. |
| **Source badge** | On every row, linking through to that filtered view. |

### Alerts — position alerts

Alerts about the things you own, rather than about symbols. **EXIT SIGNAL** fires when a symbol you hold leaves the buy family — Buy to Sell only. Hold is not an exit: a trend engine passes through it constantly on its way somewhere, and Buy to Hold alone is a quarter of the alerts in this book. One email per underlying, listing every position it speaks for with unrealised P&L and days left, so a symbol carrying twelve contracts sends one email rather than twelve. **TOO SHORT TO WAIT** flags a contract that expires before an exit signal could plausibly reach it. A buy signal on these underlyings runs a median of about 19 trading bars — roughly 27 calendar days — and most contracts held have fewer days than that, so waiting for the exit above means waiting past expiry.

<img src="screenshots/l17-alerts-position.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **EXIT SIGNAL** | A held symbol moved Buy to Sell. Real-time, portfolio only. |
| **TOO SHORT TO WAIT** | Days left are fewer than a typical signal on that underlying takes to run. Fired once per contract. |
| **Detail** | The transition, or the days-left-versus-days-needed arithmetic. |
| **Positions** | How many holdings the alert speaks for. |
| **Unrealised** | P&L across those holdings when it fired. |
| **Days-needed figure** | That symbol's own measured buy-family episodes where there is enough history; the population median where there is not, and the row says which. |

### Alerts — what each transition has been worth

Without this table the transition checkboxes are a preference: you tick the ones you believe in. This measures them. Every alert is scored on its reference symbol's forward return — the underlying, for an option alert — at +1, +5, +10 and +20 trading bars. Entry is the close of the first bar **on or after** the alert, so no number here is a price that existed before it fired. Returns are signed toward the alert, so a Sell that fell counts as a win.

<img src="screenshots/l16-alerts-payoffs.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Transition** | Buy/Hold/Sell family move, matching the checkboxes above. |
| **Horizon** | Trading bars forward, not calendar days. |
| **Samples** | **Independent symbol-days**, and total rows where they differ. Two alerts on one symbol on one day share an entry bar, so they are one observation. |
| **Median / Mean** | Signed return. Positive means the alert pointed the right way. |
| **Right** | Share that moved the way the alert implied. |
| **TOO FEW** | Under 20 independent symbol-days. The numbers are shown but are not yet evidence — small samples clear a high bar by chance. |
| **Hold destinations** | Recorded but never scored: being right needs a direction, and Hold implies none. |

### Alerts — email rules

Which signal changes reach your inbox, set separately per list.

<img src="screenshots/l8-alerts-rules.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Portfolio alerts** | Master switch `email_on_portfolio`. |
| **Watch list alerts** | Master switch `email_on_watchlist`. |
| **Transition checkboxes** | `email_filter_portfolio` and `email_filter_watchlist` — comma-separated transition keys. |
| **Mute repeats for N minutes** | `alert_window_min`. Mutes only a **return to a signal already emailed** for that symbol. A move somewhere new always emails immediately. |
| **Order of authority** | Per-symbol bell, then the list master switch, then the transition set. |

### Settings

Appearance, data behaviour and delivery.

<img src="screenshots/l5-settings.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Theme** | `settings.theme` — one of seven. |
| **Layout** | `settings.layout` — dashboard or focus. |
| **Chart style** | `settings.chart_type` — candlestick, bar or line. |
| **Signal refresh** | REFRESH_MINUTES from the environment, default 15. |
| **Market panel cache** | MARKET_CACHE_MINUTES, default 15. |
| **Tracked symbols** | Watch list union holdings. |
| **Email alerts** | Whether SMTP credentials are configured, and the recipient. |

### Settings — option expiry alerts

On by default, unlike the other optional work — this one costs almost nothing and covers a loss mode the signal alerts cannot see. The line under the switch tells you how many contracts are tracked and how many have already expired. **Send one now** fires today's rungs immediately, ignoring the dedupe, so you can see exactly what the email looks like.

<img src="screenshots/l15-settings-expiry.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Warn me before a contract expires** | On/off for the whole ladder (`expiry_alerts_on`). |
| **Send one now** | Re-sends today's rungs ignoring the once-per-rung dedupe. |
| **n contracts tracked** | Options across the watch list and portfolio. |
| **n already expired** | Shown in red when any are past their date, with the cleanup on the list pages. |
| **Ladder** | 10, 5 and 2 days, then expiry morning. Calendar days. |
| **OTM flag** | Contracts out of the money inside 5 days are called out in the email. |

### Settings — daily earnings report

One email each morning listing everything reporting today, tomorrow and in two trading days, scoped to the S&P 500 plus every symbol you watch or hold. **Email once each morning** turns it on; the time beside it is **New York time**, so 09:00 stays 09:00 in New York through daylight saving whatever this machine is set to — the card shows the current New York time so there is nothing to work out. **Send one now** mails immediately and stamps the day, and **Last sent** records it. Two limits worth knowing: the report is checked by the same background loop that refreshes signals, so it lands within one refresh interval of the time you pick rather than on the second, and it only fires while the dashboard is running. For a guaranteed send, schedule `earnings_watchlist_alerts.py` in Task Scheduler instead.

<img src="screenshots/l12-settings-earnings.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Email once each morning** | On/off. Off by default, like every other optional piece of work. |
| **at** | Send time, stored and shown in **New York time** (`earnings_report_time`). |
| **it is HH:MM there now** | The current New York time, so the field above needs no conversion. |
| **Save** | Stores the switch and the time without sending anything. |
| **Send one now** | Sends immediately and stamps today, so the scheduled send will not repeat it. |
| **Last sent** | The last New York date a report went out (`earnings_report_last`). |
| **Scope** | S&P 500 constituents plus every symbol you watch or hold. |
| **Contents** | One row per name at T-0, T-1 or T-2, with its earnings date and BMO/AMC timing. |

### Settings — option contract multiplier

A US equity option contract is 100 shares and the quote is per share, so one contract at 9.05 is a **905.00** position. Every value and P&L figure in the app — Portfolio, Dashboard, digest, exit-alert emails — multiplies by this, from one shared calculation, so they cannot drift apart. Getting it wrong understates the totals, but the worse error is the percentage: an unmultiplied contract is weighted below a small stock lot, so the headline return describes the equities while appearing to describe everything.

<img src="screenshots/l19-settings-multiplier.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Shares per contract** | The default for **new** option holdings (`option_multiplier`). |
| **Save default** | Changes the default only. Existing holdings keep their stored value — that is a fact about a specific contract. |
| **Set for this contract** | Overrides one symbol, for adjusted contracts. |
| **Adjusted contracts** | A split or special dividend can leave a contract on 10 or 50 shares; index options differ. |
| **Overrides table** | Any contract whose multiplier differs from the default. Absent when there are none. |

### Settings — option greeks

Delta and theta are **computed, not imported**. Strike and expiry come from the contract symbol, the underlying price from the tracked underlying, and implied volatility from the option chain — every input already flows through the app. An imported broker snapshot would be right at the moment of export and quietly wrong afterwards, sitting beside prices that refresh every fifteen minutes. The two inputs run on different clocks on purpose: IV moves slowly and is fetched once a day, one request per underlying and expiry; the underlying price moves constantly, so delta and theta are recomputed from it on every refresh at no network cost.

<img src="screenshots/l20-settings-greeks.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Risk-free rate** | Used by the model (`risk_free_rate`). It matters far less than it looks — 0% to 8% shifts a 30-day at-the-money delta by about a thousandth. |
| **Refetch volatility** | Re-reads every chain now instead of waiting for the daily run. |
| **n contracts priced** | How many have implied volatility on file, and when it was read. |
| **Option greeks switch** | Under Optional features. Off by default, like the other opt-in work. |
| **No IV, no greeks** | A contract nobody has quoted is left blank rather than given a default volatility. |

### Settings — retired symbols

Removing a symbol no longer erases it. Deleting the losers out of a list makes every measurement computed over what is left ratchet upward — not because anything performed better, but because the failures are no longer in the sample. A few rounds of tidying and the dashboard would show a healthy hit rate on a book that lost money. So a removed symbol keeps its signal history and is recorded here with the price and signal it carried when it went. Cleaning the display is fine; cleaning the evidence is not.

<img src="screenshots/l18-settings-retired.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Symbol** | What was removed. Disappears from this list if you track it again. |
| **Retired** | When it was removed. |
| **Reason** | `removed` for a manual removal, `expired` for the expired-contract cleanup. |
| **Last price / Last signal** | What it carried when it went. |
| **Episodes** | Closed signal episodes recorded before removal — the evidence being preserved. |

### Settings — optional features

Both are off by default. Each costs real work per symbol.

<img src="screenshots/l10-settings-features.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Signal track record** | `feature_track_record`. Adds the Hit rate column and the chart strip. Computed from bars already in memory, roughly 5 ms per symbol. |
| **Earnings date badge** | `feature_earnings`. One cached Yahoo calendar call per symbol, stocks and funds only. |
| **Turning on** | Starts the work it needs in the background, so numbers appear without you triggering a refresh. |
| **Turning off** | Leaves stored values alone, so switching back costs nothing until the next refresh. |

### Settings — screener universe

Which symbols the Screeners tab runs over.

<img src="screenshots/l6-settings-universe.png" style="width:16.4cm">

| Field | Meaning |
|---|---|
| **Core 60** | 60 large-cap US names plus everything you track. Refreshes in seconds. |
| **S&P 500** | 523 symbols. First build takes about 90 seconds; every screen after that is instant. |
| **Setting** | `screener_universe` — `core` or `sp500`. |
| **Tracked symbols** | Always unioned in, so a symbol you hold or watch is never invisible to a screen. |

<!-- END SCREENS -->

## 5. What you can track

Anything Yahoo Finance or Coinbase knows, in any of these classes:

| Class | Example | Format |
|---|---|---|
| Stocks | `AAPL`, `SHOP.TO`, `7203.T` | plain ticker; non-US needs the exchange suffix |
| Funds | `SPY`, `FXAIX` | ETF ticker, or a 5-letter mutual fund ending in X |
| Futures | `ES=F` | suffix `=F` |
| Forex | `EURUSD=X` | suffix `=X` — majors, crosses and exotics all work |
| Crypto | `BTC-USD` | suffix `-USD` |
| Indices | `^GSPC` | prefix `^` |
| Bonds | `^TNX` or `TLT` | treasury yield, or a bond ETF |
| Options | `EXEL260918C60` | Ticker + YYMMDD + C or P + strike — EXEL $60 call expiring 2026-09-18 |

The class is detected for you — you never pick it from a menu.

**Two things to watch for.** A ticker that looks obvious may not be what you
mean: `BTC` is Grayscale's Bitcoin *ETF*, while Bitcoin itself is `BTC-USD`.
**Option contracts are written the short way.** `EXEL260918C60` is the EXEL
$60 call expiring 18 Sep 2026 — ticker, then the expiry as YYMMDD, then `C` or
`P`, then the strike as you would say it. Fractional strikes keep their
decimal: `SPY251219P4.5`.

If you copy a contract from your broker it will probably look like
`EXEL260918C00060000`, with the strike padded out to eight digits. Paste it in
anyway — it is accepted and shortened for you, and it resolves to the same row,
so you cannot end up with the same contract listed twice under two spellings.
The padded form is never shown on screen.

The Class column after adding is your check. And **near-dated option contracts
carry no signal** — they have only days of price history, far short of the ~65
bars the engine needs. Long-dated LEAPs do get signals. Non-US stocks are
priced in their local currency and are not converted.

---

## 6. Importing from a file

Both the Watch List and the Portfolio accept **comma, pipe, tab or
semicolon** delimited files. The delimiter is detected — there is nothing to
choose.

**Watch List** needs a symbol column and optionally a name:

```
Symbol,Name
AAPL,Apple Inc.
BTC-USD,Bitcoin
```

**Portfolio** needs symbol, shares, buy price and buy date. With a header row
the column order does not matter:

```
Ticker,Purchase Date,Quantity,Cost Basis
AAPL,08/21/2026,15,"$311.30"
BTC-USD,2026-07-01,0.25,"$62,000.00"
```

Without a header, the order is `symbol, shares, buy price, buy date`:

```
MSFT|10|481.15|2026-08-05
```

Header names are flexible (`ticker`/`symbol`, `qty`/`shares`/`quantity`,
`cost basis`/`buy price`/`price`, `purchase date`/`date`). Dollar signs and
thousands separators are stripped, dates accept ISO or US style, and a missing
date defaults to today.

**Nothing is skipped silently.** Any row that cannot be used is reported on
screen with its line number and the reason — *"line 4 (JUNKROW): missing or
unreadable shares"*. That matters most for holdings, where a dropped row is a
missing position.

*Options note:* the Portfolio treats "shares" literally with no contract
multiplier. To value an option position correctly, enter **shares = contracts
× 100**.

---

## 7. Email alerts

Configured in the `.env` file beside the app:

```
EMAIL_ADDRESS=you@gmail.com
EMAIL_PASSWORD=your-16-char-google-app-password
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
ALERT_TO=you@gmail.com
```

`EMAIL_PASSWORD` must be a Google **App Password** (myaccount.google.com →
Security → App passwords), not your normal password. Without a `.env` the app
runs fine — alerts are still recorded, you just don't get mail.

Subject lines follow the original convention: **"Portfolio Alert for symbol X"**
if you hold it, **"Alert for symbol X"** if it's watch-list only.

---

## 8. Where prices come from

All of it is free and needs no account:

| What | Source |
|---|---|
| Daily bars — every asset class | Yahoo Finance |
| Live crypto spot | Coinbase Exchange public API |
| Crypto history for coins Yahoo lacks | Coinbase daily candles |
| Labor and inflation statistics | US Bureau of Labor Statistics |
| Federal debt rate | US Treasury FiscalData |
| Option chains | Yahoo Finance (delayed) |
| Signals and all indicators | computed locally |

**Every price says where it came from.** A green `IBKR RT` / `COINBASE RT`
badge means a live quote priced that row; an amber `DELAYED` badge means it
came from end-of-day data up to about fifteen minutes behind. A banner appears
whenever any row is delayed, and alert emails state the source.

If you run Interactive Brokers TWS or IB Gateway on the same machine, the app
finds it automatically and equity rows switch to real-time. Crypto is live from
Coinbase around the clock. There is no free live forex feed, so FX is always
labelled delayed rather than dressed up as live.

Nothing is ever invented. If a source is unreachable, the row says so.

---

## 9. Refresh behavior

Signals recompute every fifteen minutes in the background, and the market
panels are cached for the same interval. Both are configurable in `.env`
(`REFRESH_MINUTES`, `MARKET_CACHE_MINUTES`).

**Refresh All Signals** forces an immediate recompute. Pages reload themselves
every five minutes, except the chart page — so a chart you're studying doesn't
vanish underneath you.

Signals use **daily bars**. During market hours the last bar is today's live
bar, so a signal can flicker intraday and settle at the close — the same
behavior the indicator has on a daily chart.

---

## 10. Themes

Seven, switchable from the top-bar picker or Settings. Your choice is
remembered.

| Theme | Look |
|---|---|
| **Financial Professional** *(default)* | Navy, slate and gold |
| **Modern Tech** | Charcoal with teal and cyan |
| **Classic** | The original member-area look: black headers, tan tabs, glossy orbs |
| **Dark Trader** | Near-black console, monospace, neon signals |
| **Minimal White** | White, soft gray, muted blue |
| **Slate** | Professional light/dark, auto |
| **Aurora Glass** | Vibrant glassmorphism, auto |

There are also two layouts — **Dashboard** (full sidebar) and **Focus**
(icon-only, more room for data).

---

## 11. Data access for other tools

| Endpoint | Returns |
|---|---|
| `/api/dashboard` | Indices, sectors, forex, crypto, VIX, risk read |
| `/api/markets/<class>` | One asset class's basket |
| `/api/screeners/<screen>?cls=` | One screen, with per-criterion results |
| `/api/indicators/<symbol>` | Every indicator plus the confirmation checklist |
| `/api/history/<symbol>?bars=N` | Daily OHLC with the signal on every bar |
| `/api/symbols/<class>` | Suggested symbols for a class |
| `/api/portfolio`, `/api/holdings` | Your tables as JSON |

---

## 12. Troubleshooting

**The page won't load.** The app probably isn't running — start
`run_tracker.bat`. If it refuses to start, the port may still be held by a
previous run:

```
powershell -Command "Get-NetTCPConnection -LocalPort 5001 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }"
```

**A symbol shows ERROR.** Yahoo has no data under that exact ticker. Check the
spelling and the suffix — non-US stocks need theirs (`SHOP.TO`), and the symbol
box suggests valid ones for the selected class.

**A row says NO SIGNAL but has a price.** The instrument has real prices but too
little history for the engine — normal for near-dated option contracts and
newly listed symbols.

**Everything says DELAYED.** No real-time source answered. Normal unless TWS or
IB Gateway is running. Crypto should still show `COINBASE RT`.

**A screen is empty.** Often correct — Williams %R Buys is deliberately strict
and is empty most days. Open **Near Misses** to see who came closest and on
which criterion.

**No emails.** Check `.env` has an App Password rather than your account
password, and confirm the per-symbol bell on the Portfolio tab is ON.

---

## 13. Where everything lives

| File | What |
|---|---|
| `app.py` | The web app: pages, routes, database |
| `signal_engine.py` | The WTA engine |
| `indicators.py` | RSI, MACD, CCI, Williams %R and the rest |
| `screeners.py` | The six screens and their thresholds |
| `market_data.py` | Market panels, crypto spot, economy, option chains |
| `asset_classes.py` | The nine classes and symbol classification |
| `csv_import.py` | File import parsing |
| `quotes.py` | Real-time quote layer |
| `portfolio.db` | **Your data** — watch list, holdings, alerts, notes |
| `.env` | Email settings and intervals |

`portfolio.db` is the only file holding anything of yours. Back that up; the
rest is code.

Screen thresholds live in the `CONFIG` block at the top of `screeners.py` if
you want to tune them.
