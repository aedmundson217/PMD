# Premium Market Dashboard — WTA Signals

A Market Trend Signal-style portfolio/watchlist platform (modeled on the 2018-era
MTS web app, modernized) driven by the **WTA indicator** trend engine instead of
MTS's proprietary signals, with free technical indicators as confirmation.

## What it does

- **Dashboard (`/`)** — the landing screen. Sticky top bar with the live market
  trend signal and an index ticker strip; left sidebar workspace nav; a card
  grid of Market Trend Signal (hero), index cards (SPY/QQQ/DIA/IWM), portfolio
  health, signal breadth, sector strength, top movers, recent alerts and a watch
  list preview; and a right rail of quick actions (add symbol, chart symbol,
  refresh, watch notes). Market panels load asynchronously from `/api/dashboard`
  so a slow Yahoo fetch never blocks first paint.
- **Free confirmation indicators** — every signal is scored against locally
  computed RSI(14), MACD(12/26/9), SMA 20/50/200, EMA(21), ATR(14),
  Bollinger(20,2), ADX/DI(14), Stochastic(14,3), 52-week range position, volume
  ratio and realized volatility (`indicators.py`). The **Confidence %** column
  is the share of indicator weight agreeing with the WTA signal; the Signals
  page shows the full ▲/▼ checklist behind it. No paid feed, no indicator API.
- **Risk read** — VIX band (Low → Extreme) adjusted by how many sectors carry a
  Buy-family signal. Says "Unknown" rather than guessing when VIX is unavailable.
- **Markets tab** (`/markets`) — a pill switcher across **nine asset classes**,
  every one of them on a free, keyless source. Each pill loads its own basket
  with the same WTA signal, free-indicator confirmation and a source badge:

  | Class | Basket | Data source | Badge |
  |---|---|---|---|
  | **Stocks** | 12 mega caps | Yahoo Finance daily bars | `DELAYED` |
  | **Funds** | SPY, QQQ, VTI, IWM, VXUS, VNQ, GLD, SCHD, ARKK + a mutual fund | Yahoo Finance | `DELAYED` |
  | **Futures** | ES, NQ, YM, RTY, CL, NG, GC, SI, HG, ZC, ZN, ZB | Yahoo Finance continuous contracts (`=F`) | `DELAYED` |
  | **Forex** | 7 major pairs + the dollar index | Yahoo Finance pairs (`=X`) | `DELAYED` |
  | **Crypto** | BTC, ETH, SOL, XRP, ADA, DOGE, LINK, LTC | **Coinbase Exchange public API** spot patched into today's bar; history from Yahoo, falling back to Coinbase daily candles for coins Yahoo doesn't list | `LIVE` |
  | **Indices** | S&P, Nasdaq, Dow, Russell, VIX, NYSE, FTSE, DAX, Nikkei, Hang Seng | Yahoo Finance (`^`) | `DELAYED` |
  | **Bonds** | 13-week / 5Y / 10Y / 30Y yields + 8 bond ETFs | Yahoo Finance | `DELAYED` |
  | **Economy** | Unemployment, CPI & core CPI YoY, payrolls, earnings, participation; yields, dollar, oil, gold; average rate on federal debt | **BLS public API** (one batched POST) · **US Treasury FiscalData** · Yahoo Finance | free, no key |
  | **Options** | Near-the-money calls + puts with bid/ask/volume/OI/IV, expiry picker | Yahoo Finance option chains | `DELAYED` |

  Honest labelling throughout: no keyless live FX feed exists, so FX is marked
  delayed rather than dressed up as live. FX carries no exchange volume, so the
  volume check drops out of the confirmation score for those rows instead of
  counting as a neutral vote. Crypto trades 24/7, so those rows stay live
  outside equity hours.

  *(FRED was the obvious first pick for Economy and its CSV endpoint is
  genuinely keyless, but it rejects Python's TLS fingerprint — curl succeeds
  where both `requests` and `urllib` get reset. BLS answers Python directly, so
  that is what ships.)*

- **Screeners tab** (`/screeners`, shortcut `C`, between Markets and Signals &
  Chart) — six fixed screens, switchable by screen and by asset class:

  | Screen | Base filter | + WTA condition |
  |---|---|---|
  | **Power Stocks** | Price ≥ $3 · Perf 3M ≥ 25% · Avg vol 30D > 100K · CCI 20 > 45 · SMA 20 ≥ SMA 200 | Strong Uptrend (Strong Buy only) |
  | **New Buys** | Price ≥ $3 · Perf 3M ≥ 15% · Avg vol 30D > 100K · CCI 20 crossed ↑ 45 on the last bar · SMA 20 ≥ SMA 200 · Rel vol > 1.2 | Buy signal (Strong Uptrend or Uptrend) |
  | **Williams %R Buys** | Price ≥ $3 · Avg vol 30D > 100K · Rel vol > 5 · W%R(14) crossing up through -80 · Day chg > 10% | Strong Uptrend (Strong Buy only) |
  | **Buys** | Price ≥ $3 · Avg vol 30D > 100K · CCI 20 ≥ 45 | Buy signal or Uptrend |
  | **Holds** | Price ≥ $3 · Avg vol 30D > 100K · CCI 20 ≤ 45 **and** ≥ -45 | Neutral only |
  | **Sells** | Price ≥ $3 · Avg vol 30D > 100K · CCI 20 ≤ -45 | Sell signal (Downtrend or Strong Downtrend) |

  **Two modes.** *WTA Screeners* apply the signal condition in the table above
  on top of the base filters. *Classic Screeners* run the identical base
  filters with the signal condition removed — the same screen judged on price,
  volume and momentum alone. Every row still reports its signal in a `WTA*`
  column, but in Classic it is information rather than a filter, so a Holds
  screen can return Strong Buys and Strong Sells. The mode is a `?mode=`
  parameter, so either view is linkable, and each is cached separately.

  **Figures never contradict their tick.** Criterion values are printed with
  just enough precision that the number lands on the same side of the
  threshold as the raw value — CVX at CCI 44.9530 prints as `44.95`, not `45`,
  beside a `≤ 45 and ≥ -45` header. Values away from a boundary keep the short
  form (`151`, `-44`). See `_num()` in `screeners.py`.

  **Crossings are transitions, not states, and they are same-bar.** A
  `crossed ↑` criterion requires the previous bar at or below the level and
  the latest bar above it — matching TradingView's `↗` operator. A value that
  has sat above the level for weeks does not qualify. Both crossing criteria
  share one `_crossed_up()` implementation.

  A wider window inflates the hit rate sharply: at a 5-session lookback New
  Buys matched 2.5% of the universe against TradingView's 0.20% on identical
  filters. Same-bar over the S&P 500 universe gives 0.19%.

  New Buys applies the crossing **alone** — there is no separate
  `CCI > 45` level test, because a same-bar cross up through 45 already
  implies the latest bar is above it. Adding the level test would only
  restate half the condition.

### Per-list email alert rules

`record_transition` always records an in-app alert for any tracked symbol —
watch list or holdings, that never changed. Email is gated by three checks, in
this order:

```
email_alerts_enabled(symbol)     per-symbol bell, defaults ON
alerts_on(list)                  email_on_portfolio / email_on_watchlist
transition in email_filter(list) email_filter_portfolio / _watchlist
```

`list` is `"portfolio"` when the symbol is held and `"watchlist"` otherwise —
held wins, because that is where the money is. All four settings default to on
/ every transition, so an existing install behaves exactly as it did.

The legacy `alert_filter_emails` flag still applies the Alerts-tab view filter
on top when enabled; it is left in place so configured setups keep working.

The **Alert** column now renders on the watch list too, from a
`LEFT JOIN alert_prefs` plus an `EXISTS` against holdings so the tooltip can
say which list's rules apply. It is an optional column like Hit rate, so
`extra` in `index.html` accounts for both — every row branch was checked
against the header width after the change (16 columns, 203 rows, no
mismatches).

### Rebuilding the shipped artifacts

Three build scripts, run in this order when code or docs change:

```
build_data_elements.py      live schema    -> DATA_ELEMENTS.md
build_data_elements_pdf.py  -> DATA_ELEMENTS.pdf  (landscape)
build_user_guide_screens.py screenshots/   -> the "Screen by screen" section
build_user_guide_pdf.py     USER_GUIDE.md  -> USER_GUIDE.pdf
capture_screens.py          screenshots/   (app must be running)
build_walkthrough_pdf.py    -> Market_Dashboard_SCREEN_WALKTHROUGHv4.pdf
build_share_zip.py          -> Premium_Market_Dashboard_share.zip
venv-build/…/build_exe.py   -> dist/ + Premium_Market_Dashboard_Windows.zip
```

`build_exe.py` and `build_share_zip.py` both ship the walkthrough PDF, so a
deck rename has to be made in both manifests — miss one and the bundle quietly
carries the previous version.

`build_data_elements.py` reads tables and columns from `portfolio.db` at run
time rather than listing them, so the data dictionary cannot drift from the
schema; a column with no description is emitted as **UNDOCUMENTED** rather
than omitted. `build_user_guide_screens.py` writes between
`<!-- BEGIN SCREENS -->` markers, so re-running replaces that section and
leaves the hand-written ones alone.

`build_user_guide_pdf.py` resolves `<img>` paths through a `link_callback`
anchored to the project folder and then **asserts every referenced image is
actually embedded**. Run from another directory without it, xhtml2pdf silently
drops all 19 screenshots and still reports success.

`capture_screens.py` sets the theme **before every shot** rather than tracking
what it believes the theme to be. The app is shared, and another session
switching theme mid-run once produced a deck that was light up to Markets and
dark from there on, with nothing in the log to show for it. A local POST per
shot is cheap; a silently wrong deck is not.

### The Earnings screen

A seventh screen: everything in the universe reporting inside the next 15
trading days, soonest first, carrying the signal it takes into the print.
Scoped by the universe setting, so the S&P 500 gives ~20 recognisable names
rather than the ~360 the raw feed returns (94% of which are microcaps, ADRs
and closed-end funds).

`earnings_calendar.py` supplies it. `earnings.py` answers "when does THIS
symbol report?" one at a time from Yahoo, which is right for the ER badge and
useless for a screener — the S&P 500 would be 500 calls. This asks the
opposite question and gets ~360 symbols from Finnhub in **one** request,
cached six hours.

Two behaviours the screen needed that the machinery did not have:

- **`INFO`, a fourth criterion outcome.** `True`/`False` judge, `NA` says a
  filter does not apply to this asset class, and `INFO` says the column
  carries a *value, not a verdict* — an earnings date is not something a row
  passes or fails. `NA` still prints "n/a"; `INFO` prints nothing.
- **`near_misses` and `signal_is_filter` flags** on a screen definition. A
  near miss here would be "does not report in the window" — 521 rows of it —
  and the signal is not a filter, so its chip and footnote had nothing to say.
  Both default to the old behaviour, so the six original screens are untouched.

### The daily earnings report

`earnings_report.py`, off by default, enabled under Settings. One email each
morning listing everything at T-2, T-1 and T-0, scoped to the S&P 500 plus
tracked symbols — about three names a day.

The send hour is stored in **`America/New_York`**, not machine time, so 09:00
stays 09:00 in New York through daylight saving wherever the machine is. The
`earnings_report_last` stamp is a New York date, which makes the send
idempotent: restarting the app ten times before 9am still sends once, and
"nothing due" stamps the day too so it does not retry every 15 minutes.

It rides the existing background refresher, so it fires on the first tick at
or after the hour rather than to the second — and only while the app is
running. `earnings_watchlist_alerts.py` under Task Scheduler is the reliable
alternative, and the Settings card says so.

Building it exposed that `_send_mail()` only ever sent **plain text**; the
report is a table. It now takes a `subtype`, defaulting to `plain` so the
signal alerts are unchanged.

### The 5-minute options screener

`screener5m.py`. Shares nothing with `screeners.py` — not its filters, not its
prepared universe, not its cache — because it runs on a different timeframe.
Its own endpoint (`/api/screener5m`), its own pill, and the mode and class
pills are hidden on it because neither applies.

**The signal is on the underlying, and the screen says so.** Yahoo keeps no
intraday history for option contracts. Measured: 60 days of 5-minute bars for
`AAPL260918C315` returns the same 42 rows as 5 days — today's session only. A
session holds 78 five-minute bars, so a 200-period SMA needs 2.6 sessions that
will never exist, and the engine needs ~65 bars just to warm up. On a thin
contract 77% of bars had high == low. The underlying has 374 bars over five
days, so the signal and the average are computed there and the contracts are
what the screen *returns*.

That substitution is stated in the blurb rather than left implied. It is not
"the contract crossed its 200 SMA"; it is "the underlying did, and here are
the contracts on it".

**Cost.** One batched 5-minute download for the whole universe (~60s for 565),
then one option chain per qualifying underlying (~0.43s each), capped at 25.

**Freshness is judged against the bar, not a countdown.** A plain 5-minute TTL
let a build finishing at 15:52 serve the 15:50 bar until 15:57 — two minutes
after 15:55 existed. Stacked on Yahoo's ~15-minute delay that made the screen
up to 25 minutes old while the chip said 15:55. `is_stale()` compares against
`bar_floor()` plus a 45-second lag, so a build is good for the bar it was made
in and expires once the next one has had time to publish.

While the market is **shut** the bars are final, so a build made after the
close never goes stale — the screen holds its last reading overnight rather
than re-downloading 565 symbols to learn nothing. A build made *during* the
session goes stale once, after the close, to pick up the final bars.

`screener5m_warmer()` keeps it current on its own 30-second tick during market
hours; `prepare()` decides whether a rebuild is actually due. It runs on its
own clock rather than the 15-minute refresher, which would leave a 5-minute
screen three bars behind before anyone opened it. Out of hours it does
nothing.

**An already-open tab still needs a reload.** `screeners.html` sets
`noReload`, so the page does not refresh itself. The warmer keeps the *server*
current, which makes that reload instant and up to date rather than a
60-second wait.

**The second leg is weak, and the screen admits it.** Being at or above the
average clears easily: 226 of 565 underlyings met both conditions on the first
run. So rows show `cross UP` or `above +x%`, crosses sort first, and the note
states the qualified count rather than presenting the top 25 as the answer.

**The delay is stated too.** Yahoo runs ~15 minutes behind, which on a
5-minute chart is three bars, so every response carries the bar time it was
computed from and the page shows it as a chip.

Rows are contracts, so the Watch toggle works on them like any other screen,
and each links to `/screener?symbol=…&tf=5m` — the chart opens on the
timeframe the row was found on. `tf` overrides the stored timeframe **for that
view only**: clicking a 5-minute row must not silently repoint every other
chart in the app.

`signal_since` needed its own handling. `analyze_symbol` reports it as a
**date**, which is all a daily chart needs and useless on a five-minute one —
every row would read "today". `signal_start()` walks back through the run to
recover the actual bar, so a signal that began at 11:50 says so.

Delta and theta are computed inline from the chain's IV, the strike and the
underlying price, all of which the screen already holds — no second fetch and
nothing stored. Theta is shown per contract (x100), matching the Portfolio.

### Sorting a cell that carries context

`data-sort-value` on a `<td>` overrides the text the sorter would otherwise
parse. Day % on the Portfolio shows the contract's move with the underlying's
beneath it, so the cell reads "+9.09% EQX +3.8%" — which parses as no number
at all, silently falls back to sorting as text, and puts +9.09% above +85.71%.
Any cell that mixes a number with context needs to say what it sorts by.

This is the second bug of its kind: the sorter also assumed every row had
exactly as many cells as the header, which pushed all 97 option rows to the
bottom once they started merging ST Trend and Signal into one cell. Both
fixes live in the shared sorter in `base.html`.

### The option contract multiplier

A US equity option contract is 100 shares and the quote is per share, so one
contract at 9.05 is a **905.00** position. The arithmetic was written out in
five places and only one of them — `positions_under()`, added with the exit
alerts — applied the multiplier. The Portfolio page, the Dashboard summary and
two places in `digest.py` did not, so the exit-alert email and the Portfolio
page quoted different P&L for the same position.

The totals were understated about fourfold, but the worse error was the
**percentage**: with no multiplier a 905.00 contract was weighted below a
200.00 stock lot, so the reported +3.60% mostly described the equities while
appearing to describe the whole book. Corrected it reads +25.10%.

`position_cost(row)` and `position_value(row, price)` are now the only place
this arithmetic lives, and all five call sites go through them.

The multiplier is **stored per holding** (`holdings.multiplier`), not derived
from the symbol. A split or special dividend leaves an *adjusted* contract on
10 or 50 shares, and index options have their own multipliers; hardcoding 100
would be right today and silently wrong the first time one appeared.
`option_multiplier` in settings is the default for **new** option holdings
only — changing it does not rewrite existing rows, because a stored
multiplier is a fact about a contract already owned.

`digest.py` gets it through SQL as `shares_eq`, with `COALESCE(multiplier, 1)`
so a row written before the column existed cannot NULL out the whole sum.

### Option greeks

`greeks.py` — Black-Scholes, no scipy (the normal CDF comes from `math.erf`).
Validated against the textbook case S=100 K=100 T=1 r=5% σ=20%: price 10.4506,
delta 0.6368, gamma 0.018762, vega 0.3752/pt, theta −0.01757/day, all exact,
with put-call parity holding to 1e-9.

**Computed, not imported.** Every input already flows through the app: strike
and expiry from the contract symbol, the underlying price from `signal_state`
(which only became possible once underlyings were tracked), and implied
volatility from Yahoo's option chain. An imported broker snapshot would be
right at the moment of export and quietly wrong afterwards, sitting next to
prices that refresh every fifteen minutes.

**Two clocks, deliberately.** IV is the slow input and spot is the fast one.
`refresh_option_ivs()` walks one chain per (underlying, expiry) once a day —
127 contracts collapse to 81 requests — and `option_greeks()` recomputes delta
and theta from the **live** underlying price on every refresh at no network
cost. `market_data.chain_ivs()` returns the whole chain rather than the
strikes near spot, because a position can sit anywhere on it.

A contract with no IV on file gets **no greeks**, not a default volatility:
every other number on the row is measured, and an invented one produces a
confident-looking delta.

What it buys, both tied to work already shipped:

- **Theta** turns `TOO SHORT TO WAIT` from a true statement into an actionable
  one. `11d left vs ~35d for a typical AAPL signal to run` becomes
  `…, decay ~-26.94/day`.
On the Watch List the same greeks appear **per contract** rather than per
position — nothing is held there, and a position theta of zero would read as
"this costs nothing to hold" rather than "you hold none of it".

- **Delta** makes the underlying-signal rows honest. They all show
  `AAPL ▸ Hold` with equal weight, but a 0.15-delta call barely responds to
  that signal and a 0.85-delta call closely does. It also gives real exposure:
  this book shows $28,952 invested and **+454,207 of delta-equivalent stock**,
  which is the size of the bet.

Gamma and vega are computed — they cost nothing once d1 exists — but nothing
in the UI leans on them.

### Alert outcomes — what each transition was worth

`alert_outcomes.py` scores every alert on its reference symbol's forward
return at +1, +5, +10 and +20 trading bars, signed toward the alert so a Sell
that fell counts as a win. Without this the transition checkboxes on the
Alerts tab are a preference; with it they can be turned off on measurement.

Three choices worth keeping:

**Entry is the close of the first bar on or after the alert.** Alerts fire
intraday against a bar that has not finished forming. This guarantees no
number in the table is a price that existed before the alert did.

**Option alerts are measured on the underlying**, for the same reason the app
no longer signals contracts at all.

**HOLD destinations are recorded but never scored.** "Right" needs a
direction and HOLD implies none, so `correct` is null and a HOLD row cannot
pad a win rate.

The threshold is counted in **independent symbol-days**, not rows. RGTI fired
`BUY->SELL` and `HOLD->SELL` on the same 31 Jul bar; both read -25.89% at +10
because they share an entry. Counting those as two observations would let one
flappy day look like a sample.

`stamp_alert_outcomes()` runs once a day — horizons mature on bar closes, so
nothing changes between refreshes — and writes each (alert, horizon) once.

### Position exit alerts

`position_alerts.py`. Fires on **Buy → Sell only**, for symbols you hold
directly or through contracts on them. HOLD is not an exit: a trend engine
passes through it constantly, and `BUY->HOLD` alone is a quarter of the alerts
in this book. One email per underlying listing every position it speaks for —
a symbol carrying twelve contracts sends one email, not twelve.

It also flags contracts that **cannot survive to their own exit signal**.
Measured on this book: a buy-family episode runs a median of ~19 trading bars
(~27 calendar days) and 67% of contracts held have fewer days than that. The
per-symbol figure comes from `tr_json.by_signal`, pooling BUY and STRONG BUY
n-weighted — **not** `tr_n`/`tr_avg_bars`, which describe whatever signal the
symbol carries right now and so say nothing about buy behaviour for a symbol
sitting on HOLD.

Without that second trigger, two thirds of the option book would carry an exit
rule that structurally cannot fire in time, and nothing would say so.

### Retiring symbols instead of deleting them

`cleanup_signal_state()` used to `DELETE` the row. Removing the losers from a
list makes anything computed over what remains ratchet upward — not because
performance improved but because the failures left the sample. `HIT_RATE.pdf`
already shows these samples are hard to distinguish from chance.

So the `signal_state` row stays and the symbol is recorded in `retired` with
the price and signal it carried. All six removal paths funnel through that one
function, so they all got the behaviour at once. `retired_symbols()` filters
out anything tracked again at read time rather than deleting the row, so
re-adding a symbol is reflected immediately however it was added.

`digest.py` iterates the whole of `signal_state`, so it is now scoped to
tracked symbols — otherwise retired rows would quietly reappear in the digest.

### Option signals come from the underlying

The WTA engine is a daily-bar trend engine and an option contract's series is
too short, thin and gappy to trend on. It declined outright on 56% of the
contracts here; the 44% it did answer were worse, because a pill computed from
a wide spread renders identically to a real one — `HPQ260918C30` flipped
Hold/Strong Buy six times in three hours that way.

So `refresh_symbol` now **refuses** to signal a contract (`NoContractSignal`),
and `/api/history` refuses too — charting a contract with signal arrows while
its Portfolio row says the signal comes from the underlying would be the app
contradicting itself on the same fact. Price and day change are still real and
still kept; only the judgement is withheld. A one-time startup pass clears
signals computed before the refusal, since nothing rewrites those rows now.

`sync_option_underlyings()` enrols every tracked contract's underlying, marked
`synthetic`. They refresh like any other symbol but stay out of the Watch List
(a curated list) and out of the screeners (folding 46 of them in would quietly
change every screen's counts). They are removed when their last contract goes,
and adding one by hand clears the flag.

`attach_option_context()` then gives each option row the underlying's signal —
**as the underlying's**, rendered `AAPL ▸ Hold`, never copied into the row's
own signal field. "Buy AAPL" is not "buy the AAPL 315 call": a call is
direction plus time decay plus a strike.

Two consequences worth knowing. Alerts fire **once per underlying**, not once
per contract — twelve AAPL contracts would otherwise mean twelve emails for
one AAPL flip. And an underlying enrolled for a contract you *hold* is judged
by the **portfolio** email rules, not the watch-list ones, because that is
where the money is; the Alerts tab's Source chip agrees with that.

Because the underlyings are now priced, moneyness and distance-from-strike are
free for every option row, not just the ones near expiry.

### Option expiry alerts

`option_expiry.py` holds the whole rule set and touches neither the database
nor the network. A ladder at **10 / 5 / 2 / 0** calendar days, deduped on
`(symbol, rung)` — the table's primary key *is* the dedupe, so a contract can
only earn each warning once.

`rung()` returns the tightest rung a contract has **reached**, not an exact
day match. A contract that goes into a weekend at six days comes out at four,
and an exact-match ladder would skip its five-day warning — which is how four
`NOW260828` contracts expired in this book unnoticed. The email says what is
actually true today (`expires in 4 days`), never the rung's name.

Days are calendar days, matching how expiry is quoted, and deliberately unlike
`earnings_calendar.py`, which counts trading days. "Reports in 2 trading days"
answers *when must I be ready*; "expires in 2 days" answers *how long does
this contract exist*, and it exists over a weekend.

Moneyness is computed only for contracts inside five days, so it costs a
handful of quotes rather than one per contract. It falls back to the last
Yahoo close when no real-time feed answers: without a price the
out-of-the-money flag disappears silently, and that flag is the entire point
of the five-day rung.

An expired contract stops being priced and stops producing signal transitions
— `refresh_symbol` returns early — but is **never deleted**. How a contract
closed is P&L only the user knows, and the row is this app's only record that
it existed. `POST /remove-expired` with a `scope` clears them on request.

### Watch toggle on the Screeners

A `WATCH` column with `+ ADD` / `✓ ON`, last in the row so the criterion
columns stay adjacent to the numbers they qualify.
`POST /api/watchlist/toggle/<symbol>`
returns JSON rather than redirecting, because the Screeners page renders from
a fetch and a redirect would throw away the results you are looking at. The
first refresh runs on a background thread so the button does not hang on a
signal computation.

### Bulk alert toggle

`POST /alerts/toggle-all` takes `scope` (watchlist|portfolio), `on` and an
optional `cls`, and upserts `alert_prefs` for every symbol in that list,
honouring the class filter so a filtered view toggles only what it shows.
Holdings are de-duplicated to distinct symbols, because the preference is per
symbol not per lot.

The on/off tally is computed in the template from `email_enabled`, which both
row queries already carry, so no extra round trip. The button label is derived
from that tally rather than being a stateless "toggle".

### Alert source + repeat muting

`alerts_page` tags each alert `portfolio` / `watchlist` from an `EXISTS`
against holdings (held wins, as with the email rules) and exposes a `src`
filter that composes with the existing `cls` filter. Class counts are tallied
*after* the source filter, so a chip's number always matches what clicking it
shows — `class_tally(by_source)`, not the unfiltered set.

`is_repeat()` gates email on the **destination** signal rather than elapsed
time. A plain cooldown would swallow a real move: Hold→Strong Buy at 10:00 then
Strong Buy→Strong Sell at 10:05 must still alert. Keying on destination means
Strong Sell has not been announced in the window, so it goes out immediately;
only a return to somewhere just visited is muted. It is checked before the row
for the current transition is written, so it only ever sees earlier alerts, and
the in-app alert is always recorded.

Default window is 90 min, set from data: HPQ260918C30's repeats on 2026-08-27
were 47–78 min apart, so 30/45 muted nothing, 60 gave 4 emails, 90 gave 2.

### Bulk delete

The watch list and portfolio each carry a checkbox beside every row's remove
button, a select-all in the header, and a **Delete selected** button.

The per-row remove buttons are already `<form>` elements and forms cannot
nest, so the checkboxes carry an HTML5 `form="wlBulk"` / `form="pfBulk"`
attribute pointing at a form declared outside the table. The behaviour is one
shared `bulkSelect()` helper in `base.html`, wired with a few lines per page.

`POST /remove-selected` takes `symbols` and `POST /portfolio/remove-selected`
takes `ids`. The watch list posts **symbols, not row indexes**, so a list that
re-sorted or was filtered between render and submit still deletes exactly what
was ticked; the portfolio posts **row ids** because the same symbol can be
held in several lots and ticking one must not remove the others. Both ignore
entries that no longer exist rather than failing the whole batch, and both run
`cleanup_signal_state` afterwards so a cached signal survives while anything
still references it.

Selection styling is `tbody tr.sel td`, which has to out-specify
`tbody tr:nth-child(even) td` — an inline background on the `<tr>` loses to
the stripe, which is why ticked rows on alternate stripes showed no tint at
first.

### What changed — what to do

The Dashboard's other cards show **state**: what everything is right now. The
card at the top shows **deltas** — what moved, sized by what it is worth to
you, ordered so the item that costs the most if ignored sits first.

| Group | Rule |
|---|---|
| **Held — signal turned negative** | Every holding on a Sell-family signal, whether it turned today or a month ago. The money is exposed either way, and a position you have been ignoring is exactly the one worth surfacing. |
| **Watched — turned positive** | Watch-list names, not held, that **transitioned** into a Buy family inside the last 5 sessions. These must be transitions: listing every watch-list name that merely happens to be positive turns a "what changed" card back into a state dump. |
| **Close to a signal change** | Positions whose next flip is near, using the engine's own two adaptive lines. |
| **Reporting this week** | Held or watched names with earnings inside 7 days, when that feature is on. |

The header sizes the exposure: *"$236 in positions signalling exit"*. When
nothing needs a decision the card says so plainly rather than padding itself.

`flip_ratio` is the distance between the engine's `line1` and `line2` as a
share of that symbol's own 120-bar median gap. The signal changes when they
cross, so a ratio of 0.02 means the lines have all but converged. It is
computed during every refresh and stored on `signal_state`; the digest is pure
aggregation with no network calls, so it renders with the rest of the page.

Lives in `digest.py`. Always on — it costs nothing beyond a few queries.

### Optional features

Two features are **off by default** and switch on from Settings. Each costs
real work per symbol, and a dashboard that quietly got slower is worse than
one missing a badge. Turning either on starts the work it needs in the
background, so numbers appear without you triggering a refresh yourself.
Turning one off leaves the stored values alone, so switching back costs
nothing until the next refresh.

  #### Signal track record (`feature_track_record`)

  The engine already labels every historical bar with a signal, so the run of
  bars between one change and the next is a complete episode with a known
  entry, exit, high and low. Walking that array turns a signal from an opinion
  into a claim with evidence:

  ```
  STRONG BUY · 7 prior signals since 2024-11-19 · 43% profitable
             · avg +1.5% over 32 bars · current -2.8%, better than 57% of them
  ```

  Shown as a strip under the signal gauge on **Signals & Chart**, and as a
  **Hit rate** column on the **Watch List**.

  Directionality is respected: Buy-family episodes are measured long,
  Sell-family short, so a SELL run during a decline scores as a win. HOLD runs
  are recorded but carry no return, since the signal is not a position.

  **This is a description of what happened, not a backtest.** Entries and exits
  are taken at the closing price of the bar on which the signal changed, with
  no slippage, costs or next-open execution. Below three closed episodes the
  strip says so rather than presenting a percentage it cannot support. Daily
  bars only — the intraday timeframes say why instead of showing nothing.

  Computed inside `refresh_symbol` from the frame already in memory, so the
  marginal cost is one pass over ~500 rows. `track_record.py` is a pure
  function over the history frame with no I/O.

  #### Earnings date badge (`feature_earnings`)

  A row showing BUY two days before earnings deserves a chip saying so: the
  signal is computed on price history that knows nothing about the event about
  to reprice the stock.

  Only reports inside **7 days** are chipped. A date two months out is not a
  caveat on today's signal, and twenty such chips bury the two that matter.
  The Watch List shows `ER 2d` next to the ticker with a legend above the
  table; the chart page shows the full date; the digest gets its own section.

  Yahoo via yfinance, free and keyless, one call per symbol cached on disk for
  a day. Stocks and funds only — nothing else reports. Page renders read
  cache-only and never block on the network; the fetch happens in a background
  warm when you enable the feature. `earnings.py`.

### Option contract symbols

Yahoo identifies a contract by its OCC symbol, in which the strike is scaled by
1000 and zero-padded to eight digits. That is machine formatting, not something
a person should type or read, so the app uses the short form throughout:

| | |
|---|---|
| What you type and see | `EXEL260918C60` |
| What Yahoo is asked for | `EXEL260918C00060000` |

Both forms are accepted anywhere a symbol is entered — pasting a broker's OCC
string works and is shortened for you, and both resolve to the **same row**, so
adding a contract twice in two notations does not duplicate it. Fractional
strikes keep their decimal: `SPY251219P4.5`.

`option_symbol.py` owns the conversion and is the only place the padded form
exists. `to_occ()` is called at the Yahoo boundary — `fetch_daily_bars`,
`market_data._download`, `lookup_meta`, the class probe — and `to_short()` on
anything coming back, including the contract symbols in an option chain. Both
pass non-options through unchanged, so they are safe to call on every symbol.

Every route taking a symbol in the path, and every form, file import and API
entry point, runs `norm_symbol()` first. The stored symbol is therefore always
the short form, which means templates need no conversion at all — the padded
string simply never reaches them.

Detection is stricter than a shape match: the six expiry digits must be a real
calendar date, so `SPY261332C60` (month 13) is not read as a contract, and
plain tickers containing digits are unaffected.

**Near-dated contracts usually have no WTA signal.** The engine needs ~65 bars
to warm up and a contract listed weeks ago has far fewer. Those rows show a
real price and day change with a `NO SIGNAL` badge, which is honest rather than
a fabricated reading.

  **The universe is a setting.** Screeners run over one of two symbol sets,
  chosen on the Settings tab and stored as `screener_universe`:

  | Universe | Symbols | First build | Screens after |
  |---|---|---|---|
  | `core` (default) | 60 large caps + tracked | ~10 s | instant |
  | `sp500` | S&P 500 + tracked (523) | ~90 s | instant |

  Whatever you watch or hold is unioned in either way, so a tracked symbol is
  never invisible to a screen. Only the Stocks class has an alternate
  universe; the other classes use their basket regardless.

  Constituents come from a free CSV (`universe.py`), cached to
  `sp500_cache.json` for a week, with Wikipedia as fallback and a stale cache
  as last resort — the app never blocks on that network call.

  **Per-symbol work is shared across screens.** Bars, indicators and the WTA
  signal are ~99% of a screen's cost and are identical for all six screens in
  both modes, so `prepare()` computes them once per (class, universe) and
  every screen reads from the result. Without this, clicking through 6 screens
  x 2 modes at S&P 500 size would repeat a 90-second pass twelve times.

  The build runs on a **background thread** and the API never blocks on it:
  a request arriving mid-build returns `{"building": true}` with a phase and
  progress counters, and the page polls. Switching the setting starts the
  build immediately, so it is usually warm by the time you open the tab.

  Measured at 523 symbols: ~45 s for one batched Yahoo request, ~40 s of
  indicator and signal maths, then 0.3–1.3 s per screen.

  **Matching is strict**: a row passes only when *every* criterion is verified
  true. A criterion that cannot be evaluated for an instrument shows "–" and
  screens the row out — an unverifiable filter is not a passed filter, so
  volume-less instruments (FX pairs, cash indices, treasury yields) never
  match the volume screens.

  Thresholds and comparison operators were transcribed chip-by-chip from the
  original TradingView watchlist filters (price/perf/CCI/SMA are inclusive,
  volume is strict)
  and live in `CONFIG` at the top of `screeners.py` — tweak values there, not
  the criteria code. Stocks screen over a ~60-name liquid universe (plus
  anything you track); other classes screen over their Markets basket plus
  tracked symbols. Each row shows ✓/✗ per criterion with the actual value, a
  collapsible **near-misses** section shows what screened out and why, and the
  WTA trend/signal mapping is 1:1 so trend conditions collapse to signal
  families.

  **Filters-only rows live in Classic mode.** Symbols that clear *every*
  price/volume/momentum filter but whose WTA signal is outside the screen's
  rule are exactly the extra rows **Classic Screeners** returns. A `FILTERS
  ONLY` chip counts them in WTA mode and points at Classic, so you can see
  there is something to show before switching.

  An earlier build had a separate *Include non WTA results* toggle that
  revealed those rows in a second table. It was removed once Classic mode
  landed — two controls for one idea, and the mode is the better of them
  because it re-runs the whole screen rather than appending a side table.

  **Not stocks-only.** The screens run on funds, futures, forex, crypto,
  indices and bonds too. Each criterion knows when it can't be evaluated (no
  exchange volume for FX/indices/yields, close-only pricing for mutual funds,
  no meaningful $ floor outside stocks/funds) and shows "–" — and under strict
  matching that screens the row out, with the near-misses table showing which
  check stopped it. Options (too little history for a signal) and Economy
  (not a price series) are excluded.
- **Crypto coverage is Yahoo ∪ Coinbase.** Coinbase lists ~400 USD spot pairs
  and Yahoo carries most but not all — the newer listings tend to be missing.
  `fetch_daily_bars()` falls back to Coinbase's own daily candles (~350 bars,
  well past the engine's ~65-bar warm-up), so those coins get full signals and
  confirmation scores rather than an error row. Coinbase is also preferred for
  the coin's *name*: Yahoo's info endpoint answers for tickers it has no prices
  for and sometimes describes a different token entirely — it calls TAO
  "Together As One" when Coinbase correctly says "Bittensor".
- **Every class works everywhere**, not just on the Markets page. Put
  `BTC-USD`, `EURUSD=X`, `ES=F`, `^TNX`, `^GSPC`, `FXAIX` or an option
  symbol like `SPY260803C748` on the watch list, in the portfolio or in
  the chart page and it behaves like any other symbol. Crypto is priced from
  Coinbase and badged `COINBASE RT`.
- **One asset-class filter, on every screen.** Watch List, Portfolio, Alerts
  and Signals & Chart all carry the same pill row with live counts, so you can
  work one class at a time or see everything together. Filters are plain
  `?cls=` query parameters, so any view is linkable.

  - **Watch List** — one list holding all eight tradeable classes; the signal
    tally and delayed-data banner describe the filtered rows, never counts you
    can't see. A **Class** column doubles as a filter link.
  - **Portfolio** — same filter, plus per-class counts and values in each
    chip's tooltip. Totals reflect what's on screen. Adding a holding lands you
    on its class.
  - **Alerts** — filterable by class *and* by transition, independently. Class
    counts are taken after the transition filter, so a chip's number always
    matches what clicking it shows. Alerts outlive the watch-list row that
    produced them, so a removed symbol still resolves to a sensible class.
  - **Signals & Chart** — the pills filter the tracked-symbol picker *and*
    offer that class's market basket as quick-switch chips, so picking
    "Futures" charts `ES=F` even if you track no futures. Options build their
    chips from a live near-the-money chain.

- **Asset classes are detected, not typed in.** Yahoo's own `quoteType` is the
  authority, falling back to the symbol's shape. Existing rows are backfilled
  on startup from shape alone and then refined against `quoteType` on a
  background thread — that pass is what tells SPY (fund) apart from AAPL
  (stock), which no amount of symbol-shape guessing can do. A `class_verified`
  flag means each symbol is looked up at most once.
- **Incremental watchlist** — add/remove symbols one at a time from the UI.
- **Signal per symbol**, computed from daily Yahoo Finance bars with a 1:1
  Python port of the WTA Pine indicator v1.6 (ATR trailing-stop state machine +
  dual Kaufman adaptive MAs over the thermo score):

  | WTA trend | Signal |
  |---|---|
  | Strong Up Trend | STRONG BUY |
  | Up Trend | BUY |
  | Neutral | HOLD |
  | Down Trend | SELL |
  | Strong Down Trend | STRONG SELL |

- **Transition alerts** — every refresh compares the new signal to the stored
  one; any change (BUY→HOLD, HOLD→BUY, …) is logged to the Alerts tab (with
  unread badge) and **emailed** via the `tradingalertmessages@gmail.com` sender
  (configured in `.env`). Holdings get the subject "Portfolio Alert for symbol
  X", watch-list-only symbols get "Alert for symbol X" — same convention as
  the original MTS emails.
- **Portfolio tab** — holdings with shares/purchase price/date, live value,
  gain/loss $ and %, totals strip, plus the same ST Trend + Signal columns.
- **CSV import** — upload a pipe-delimited file on the Watch List tab.
  One symbol per line: `RGTI` or `RGTI|Rigetti Computing`. A `SYMBOL|NAME`
  header row is skipped; missing names are looked up from Yahoo.
- **Signals & Chart** (`/screener`) — MTS-style Stock Analysis page: a built-in
  candlestick chart with **bars colored by WTA signal** (strong buy / buy /
  hold / sell / strong sell) and ▲/▼ markers on every bar where the signal
  changed. Chart **any ticker**, tracked or not — type it in and the signal is
  computed live — then **Add to Watch List** straight from the chart. Also has
  a dropdown of tracked symbols, 3M/6M/1Y/2Y ranges, and a hover tooltip with
  OHLC + signal. Drawn in plain canvas from our own engine output — **no
  TradingView, no CDN, no external library**, works offline.

  A **signal gauge** sits beside the header chips, under the chart-style and
  range buttons: a five-zone dial (Strong Sell → Sell → Hold → Buy → Strong
  Buy) with a needle pointing at the current WTA signal. It is seeded from the
  stored signal and re-pointed by the live chart response, animates between
  zones, and parks faded on "NO SIGNAL" for short-history instruments like
  option contracts. Drawn as inline SVG with theme variables — no library.

  **Six timeframes** — 5m, 15m, 30m, 1H, 4H, D — switched without a reload and
  remembered in the `settings` table. The signal is recomputed on the selected
  timeframe's bars, so candle colours and the gauge track it; a note under the
  chart states which timeframe is in force, because the watch list, alerts and
  screeners deliberately stay daily. Range buttons relabel per timeframe
  (1D/5D/15D/Max intraday, 3M/6M/1Y/2Y daily). Yahoo caps intraday history at
  60 days below the hour and 730 days at the hour; for coins Yahoo doesn't
  list, Coinbase candles serve the same timeframes, with 30m and 4H resampled
  from the finest granularity it offers.

  **Three chart styles**, switched instantly without a reload and remembered in
  the `settings` table:

  | Style | Draws | Best for |
  |---|---|---|
  | **Candles** *(default)* | Body open→close, wick to high/low | Stocks, funds, futures, crypto — anything with a meaningful daily body |
  | **Bars** | OHLC bar: high-low stem, open tick left, close tick right | **Forex** — see below |
  | **Line** | Closing price, segment-colored by signal | Long ranges, or a clean read of trend |

  Forex needs the explanation: Yahoo's daily FX open and close are snapshots
  taken at nearly the same point of the 24-hour session, so the real body is
  tiny — a measured median of **2.1%** of the day's high-low range on
  `EURUSD=X`, against ~48% for AAPL, ES=F and BTC-USD. Those candles are
  correct: they're dojis. They just look like bars because there is almost no
  body to draw. **Bars** shows the open and close as ticks that stay visible at
  any body size, which is why it reads better for FX. Below the chart:
  the **Signal Confirmation** checklist and the full **Free Indicators** table.

  Seven of the nine classes chart with a full WTA signal (stocks, funds,
  futures, forex, crypto, indices, bonds — all ~500 daily bars). The two
  exceptions are handled honestly rather than hidden:

  | Class | What you get | Why |
  |---|---|---|
  | Options | Real price bars, drawn uncolored, with a banner saying there is no signal | Contracts list only weeks or months before expiry — a near-dated one has ~7 bars, a LEAP ~78, against the ~65 the WTA engine needs to warm up |
  | Economy | No chart | Statistical releases, not a price series — they live on Markets → Economy |

  Short-history symbols are stored with their real price and day change and a
  `NO SIGNAL` badge, rather than being thrown away as an error.
- **Alert filter** — on the Alerts tab, tick which transitions you care about
  (Buy → Hold, Hold → Buy, Buy → Sell, Sell → Buy, Sell → Hold, Hold → Sell,
  plus the two within-family moves). Strong Buy counts as Buy and Strong Sell
  as Sell. Optionally applies to emails too; by default it only filters the
  view so nothing is silently lost.
- **Seven themes**, switchable from the top-bar picker or Settings (the choice
  persists in the `settings` table):

  | Theme | Look |
  |---|---|
  | **Financial Professional** *(default)* | Navy sidebar, slate surfaces, gold accents, Inter + IBM Plex Mono — Bloomberg terminal meets modern SaaS |
  | **Modern Tech** | Charcoal with teal/cyan accents, Poppins, 10px radii — sleek and futuristic |
  | **Classic** | The original member-area look — black headers, tan tabs, glossy 3D orbs, Verdana |
  | **Dark Trader** | Near-black console, JetBrains/Cascadia Mono throughout, neon green/red/amber signals with glow, cyan accents, dense rows |
  | **Minimal White** | White, soft gray, muted blue, Helvetica Neue, no shadows — maximum clarity |
  | **Slate** | Professional light/dark — Inter, blue accent, filled signal pills, auto dark mode |
  | **Aurora Glass** | Vibrant glassmorphism — gradient page wash, frosted translucent cards, gradient buttons, glowing pills, auto dark mode |

- **Two layouts** — *Dashboard* (full sidebar) and *Focus* (icon-only sidebar,
  more room for data). Also persisted.
- **Keyboard shortcuts** — `D` dashboard, `S` signals/chart, `W` watch list,
  `P` portfolio, `A` alerts, `,` settings, `/` focus search, `R` refresh all,
  `T` theme picker, `?` shortcut help.
- **Settings tab** — theme + layout pickers with swatches, refresh/cache
  intervals, email-alert credentials and a test send, and the free data
  stack in full.
- **Auto-refresh** — background thread re-computes all signals and the market
  panels every `REFRESH_MINUTES` (default 15); the page reloads itself every 5
  minutes (suppressed on the chart page so a chart you're studying doesn't
  vanish).
- Tables show: last price, day %, signal, trend, signal-since date, price at
  signal, % change since signal and confirmation confidence.

## Run it

```
market_tracker\venv\Scripts\python.exe market_tracker\app.py
```

or double-click `run_tracker.bat`. Then open http://127.0.0.1:5001

Set `PORT` to run a second instance alongside the usual one (e.g. `PORT=5002`
for testing), and `MARKET_CACHE_MINUTES` to change how long the market panels
are cached (default 15).

## Email alerts

Configured in `market_tracker\.env` (already set up): sender
`tradingalertmessages@gmail.com` (the same Gmail account
`send_daily_wta_report.py` uses), recipient `ALERT_TO`. Delete the `.env` to
fall back to in-app alerts only.

## Files

| File | Purpose |
|---|---|
| `app.py` | Flask app: routes, SQLite persistence, alert + email logic |
| `signal_engine.py` | Python port of the WTA Pine indicator (v1.6) |
| `indicators.py` | Free indicator library + signal-confirmation scoring |
| `asset_classes.py` | The nine classes, symbol classification, per-class baskets, screener universe, BLS series |
| `screeners.py` | The six fixed screens: criteria registry, thresholds (`CONFIG`), per-class evaluation |
| `market_data.py` | Batched market fetch, per-class panels, Coinbase spot, BLS/Treasury economy, option chains, caching |
| `quotes.py` | IBKR (`ibapi`) + Schwab real-time quote layer |
| `templates/base.html` | Shell: top bar, ticker strip, sidebar, all seven themes |
| `templates/dashboard.html` | Dashboard (`/`) — cards + quick-action rail |
| `templates/markets.html` | Markets (`/markets`) — asset-class pill switcher |
| `templates/_macros.html` | Shared row fragments: source badge, no-signal cell |
| `templates/index.html` | Watch List (`/watchlist`) |
| `templates/portfolio.html` | Portfolio (holdings) |
| `templates/screener.html` | Signals & Chart — candlesticks + indicator panels |
| `templates/alerts.html` | Alerts (history + transition filter) |
| `templates/settings.html` | Settings — themes, layout, data, email |
| `portfolio.db` | SQLite: watchlist, holdings, signals, alerts, notes, settings |
| `requirements.txt` | flask, pandas, numpy, yfinance, python-dotenv, ibapi |
| `USER_GUIDE.md` / `.pdf` | End-user guide (PDF rebuilt with `build_user_guide_pdf.py`) |
| `SCREEN_WALKTHROUGH.pdf` | Presentation deck: every screen + talking points |
| `capture_screens.py` | Screenshots every tab/theme into `screenshots\` (app must be running) |
| `build_walkthrough_pdf.py` | Builds the walkthrough deck from those screenshots |

## Data sources and freshness

Price data priority per refresh:

0. **Coinbase real-time** — for crypto pairs only (`BTC-USD`-style symbols), via
   the keyless `api.exchange.coinbase.com/products/<id>/ticker` endpoint. Tried
   first for those symbols, and IBKR's port scan is skipped when crypto is all
   that's left to quote.
1. **IBKR real-time** — via the **official `ibapi` package** (same version the
   ibkr_mcp_server venv runs; ib_insync was deliberately avoided since it is
   unmaintained). Tries TWS/Gateway on 127.0.0.1 ports 7496/7497/4001/4002
   (client ID 40, snapshot quotes only — never orders). Used automatically
   whenever TWS or IB Gateway is running.
2. **Schwab real-time** — uses the existing `schwab_api_client.py`; requires
   `SCHWAB_CLIENT_ID`/`SCHWAB_CLIENT_SECRET` and a completed OAuth
   (`schwab_tokens.json`). Skipped if not configured.
3. **Yahoo (delayed)** — always the source of daily history; also the price
   fallback. Yahoo quotes can be **up to ~15 minutes delayed**.

Every row shows a **Data** badge: green `IBKR RT`/`SCHWAB RT` when a real-time
quote priced it, amber `DELAYED` when Yahoo did. A banner appears whenever any
symbol is on delayed data, and alert emails state the price source. When a
real-time quote is available, today's daily bar is updated with it *before*
the signal is computed, so the signal itself is real-time too.

**No mock/simulated data anywhere**: if a real-time source is down, its
symbols are simply absent from the quote result and the row is labeled
delayed — nothing is ever synthesized.

## Per-symbol email alert toggle

The Portfolio tab has an **Alert** column (after Signal): 🔔 ON / 🔕 OFF per
symbol. OFF suppresses the email only — the in-app alert is still logged.

## Notes

- Signals use **daily bars** (the same timeframe MTS used). The last bar is
  today's live bar during market hours, so a signal can flicker intraday and
  settle at the close — same behavior as the indicator on a daily chart.
- 100% independent of TradingView — the WTA indicator logic is fully
  ported to Python in `signal_engine.py`.
- This app is read-only market data; it never places an order.

### JSON API

| Endpoint | Returns |
|---|---|
| `GET /api/dashboard` | Indices, sectors, forex, crypto, VIX, risk read, per-class sources and the benchmark signal (cached) |
| `GET /api/screeners/<screen>?cls=` | One screen over one class — `power`, `newbuys`, `williams`, `buys`, `holds`, `sells`; rows carry per-criterion ✓/✗/n-a with values |
| `GET /api/markets/<class>` | Basket for one asset class — `stock`, `fund`, `futures`, `forex`, `crypto`, `index`, `bond`, `economy`, `option` (the last takes `?symbol=` and `?expiry=`) |
| `GET /api/indicators/<symbol>` | Every free indicator + the confirmation checklist and score |
| `GET /api/history/<symbol>?bars=N` | Daily OHLC with the WTA signal on every bar; `has_signal: false` plus a reason for short-history symbols |
| `GET /api/portfolio` | The watch list table |
| `GET /api/holdings` | The holdings table |
