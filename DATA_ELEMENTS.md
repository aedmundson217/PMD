# Data elements

**Every table, column and computed field in the Premium Market Dashboard, and what each one means.**

Premium Market Dashboard · generated from the live schema

---

## How to read this document

The tables and columns below are **read from the database at generation time**, not typed out by hand, so this document cannot drift from the schema. Only the descriptions are authored. A column added without a description appears as **UNDOCUMENTED**, which makes the gap visible rather than silent.

Regenerate with `build_data_elements.py`, then `build_data_elements_pdf.py`.

---

## 1. Database tables

12 tables: `alert_outcomes`, `alert_prefs`, `alerts`, `expiry_alerts`, `holdings`, `notes`, `option_iv`, `position_alerts`, `retired`, `settings`, `signal_state`, `watchlist`.

### `alert_outcomes`

What each alert was worth. One row per alert per horizon, written once when the horizon matures and never rewritten — an outcome is a fact about a past bar, so there is nothing to correct, only gaps to fill.

*76 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `alert_id` | INTEGER | **PK**, required | The alert this scores. Half of the primary key. |
| `horizon` | INTEGER | **PK**, required | Trading bars forward: 1, 5, 10 or 20. The other half of the key. |
| `ref_symbol` | TEXT | required | The series it was measured on — the underlying, for an option alert. |
| `entry_date` | TEXT | - | The first bar **on or after** the alert. Never a price that existed before it fired. |
| `entry_price` | REAL | - | That bar's close. |
| `exit_date` | TEXT | - | The bar `horizon` bars later. |
| `exit_price` | REAL | - | That bar's close. |
| `return_pct` | REAL | - | Raw percentage move between them. |
| `signed_return_pct` | REAL | - | The same move signed toward the alert, so a Sell that fell is positive. Null for a HOLD destination, which implies no direction. |
| `correct` | INTEGER | - | 1 when the move went the way the alert implied. Null for HOLD, so it can never pad a win rate. |
| `stamped_at` | TEXT | required | When the outcome was recorded. |

### `alert_prefs`

Per-symbol email switch. A symbol with no row here is treated as ON, so the table only holds explicit choices.

*231 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `symbol` | TEXT | **PK** | Symbol the preference belongs to. |
| `email_enabled` | INTEGER | required, default `1` | 1 = email allowed, 0 = silenced. Absent row means allowed. |

### `alerts`

The permanent log of signal transitions. Append-only; rows are never rewritten, only marked read. Every transition on any tracked symbol is recorded here whether or not it was emailed.

*95 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `id` | INTEGER | **PK** | Row key, ascending. Also the tie-break for ordering. |
| `symbol` | TEXT | required | The symbol that changed. |
| `from_signal` | TEXT | required | Signal before the change. |
| `to_signal` | TEXT | required | Signal after the change. The repeat-muting rule keys on this column. |
| `price` | REAL | - | Price at the moment of the transition. |
| `created_at` | TEXT | required | When it was recorded, local time. |
| `read` | INTEGER | required, default `0` | 0 = unread, drives the sidebar badge and row highlight. |

### `expiry_alerts`

One row per option contract per ladder rung that has fired. The primary key IS the dedupe: a contract can only ever earn each of its four warnings once.

*12 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `symbol` | TEXT | **PK**, required | The option contract, short form. |
| `rung` | INTEGER | **PK**, required | Which warning fired: 10, 5, 2 or 0 days. Half of the primary key. |
| `dte` | INTEGER | - | Calendar days that were actually left when it fired. Can be fewer than the rung — a contract crossing five days over a weekend is warned at four rather than skipped. |
| `moneyness` | TEXT | - | `ITM` / `ATM` / `OTM` against the underlying's price at the time, or empty where the underlying could not be priced. |
| `created_at` | TEXT | required | When it fired, local time. |

### `holdings`

One row per **lot** — the same symbol bought twice at different prices is two rows. `id` is the key, which is why bulk delete on the Portfolio works on row ids rather than symbols.

*124 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `id` | INTEGER | **PK** | Row key. Identifies the **lot**, not the symbol. |
| `symbol` | TEXT | required | Ticker, same canonical form as the watch list. |
| `name` | TEXT | - | Long name at the time of adding. |
| `shares` | REAL | required | Quantity held in this lot. **Options are counted literally** — there is no 100x contract multiplier, so enter contracts x 100 if you want true exposure. |
| `purchase_price` | REAL | required | Price paid per share for this lot. Cost basis is `shares x purchase_price`. |
| `purchase_date` | TEXT | - | Optional. Not used in any calculation; it is for your reference. |
| `added_at` | TEXT | required | When the row was created. |
| `asset_class` | TEXT | - | As per the watch list. |
| `class_verified` | INTEGER | required, default `0` | As per the watch list. |
| `multiplier` | REAL | - | Shares per contract: 100 for a standard US equity option, 1 for everything else. Stored rather than derived, so an adjusted contract on 10 or 50 shares keeps its own figure. Every value and P&L calculation multiplies by this. |

### `notes`

Free-text notes, optionally attached to a symbol.

*0 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `id` | INTEGER | **PK** | Row key. |
| `symbol` | TEXT | - | Optional symbol the note is about. |
| `body` | TEXT | required | The note text. |
| `created_at` | TEXT | required | When it was written. |

### `option_iv`

Implied volatility per contract, from the option chain. The slow input to the greeks, refreshed once a day; delta and theta are recomputed from the live underlying price on every refresh and are never stored.

*149 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `symbol` | TEXT | **PK** | The contract, short form. |
| `iv` | REAL | required | Implied volatility as a decimal (0.28, not 28). A contract nobody has quoted has no row, and therefore no greeks — never a default. |
| `expiry` | TEXT | - | Expiry the chain was fetched for. |
| `root` | TEXT | - | Underlying. One chain request serves every contract sharing a root and expiry. |
| `fetched_at` | TEXT | required | When the chain was read. Shown in the row tooltip so the age of the volatility is visible. |

### `position_alerts`

Alerts about positions rather than symbols: a held symbol leaving the buy family, and contracts that expire before their own exit signal could arrive.

*49 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `id` | INTEGER | **PK** | Row key. |
| `symbol` | TEXT | required | For an exit, the underlying that flipped. For a short-contract flag, the contract. |
| `kind` | TEXT | required | `exit` (left the buy family) or `short` (cannot survive to its own exit signal). |
| `detail` | TEXT | - | The transition, or the days-left-versus-days-needed arithmetic. |
| `positions` | INTEGER | - | How many holdings the alert speaks for. One flip can implicate twelve contracts. |
| `gain` | REAL | - | Unrealised P&L across those holdings when it fired. |
| `created_at` | TEXT | required | When it fired, local time. |
| `read` | INTEGER | required, default `0` | 0 = unread. |

### `retired`

Symbols removed from the watch list or portfolio. Removal no longer deletes the signal_state row — pruning the losers would make every measurement over what is left ratchet upward as an artefact of housekeeping.

*52 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `symbol` | TEXT | **PK** | The symbol removed. Filtered out of the Retired list if it is tracked again. |
| `retired_at` | TEXT | required | When it was removed, local time. |
| `reason` | TEXT | - | `removed` for a manual removal, `expired` for the expired-contract cleanup. |
| `last_price` | REAL | - | Price it carried when it went. |
| `last_signal` | TEXT | - | Signal it carried when it went. |

### `settings`

Key/value store for every user preference. See the settings key reference later in this document.

*19 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `key` | TEXT | **PK** | Preference name. See the settings reference. |
| `value` | TEXT | - | Always stored as text, parsed by the reader. |

### `signal_state`

The current computed state for every tracked symbol: one row per symbol, rewritten on each refresh. This is a cache, not history — nothing here is a record of the past except `signal_since`.

*313 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `symbol` | TEXT | **PK** | Primary key. One row per tracked symbol. |
| `signal` | TEXT | - | Current signal: STRONG BUY / BUY / HOLD / SELL / STRONG SELL. **NULL means no signal could be computed** — usually too little history — not that the signal is neutral. |
| `trend` | TEXT | - | The engine's own trend wording that the signal maps from, e.g. `Strong Up Trend`. |
| `price` | REAL | - | Latest price the signal was computed on. A live quote if one was available, otherwise the last daily close. |
| `bar_date` | TEXT | - | Date of the bar the signal was computed on. |
| `signal_since` | TEXT | - | First date of the current unbroken run of this signal. Drives the *Signal Since* column and the alert sort order. |
| `price_at_signal` | REAL | - | Closing price on `signal_since`. |
| `change_pct` | REAL | - | Percent move from `price_at_signal` to `price` — how the current signal is doing so far. Shown as *% Since Signal*. |
| `error` | TEXT | - | Why this symbol has no signal, in plain words. NULL when the row is healthy. |
| `updated_at` | TEXT | - | When this row was last refreshed. |
| `st_trend` | TEXT | - | Short-term ATR trailing-stop state, `Up` or `Down`. Faster than the signal and shown as its own column. |
| `price_source` | TEXT | - | Where the price came from, e.g. `Yahoo delayed`, `Coinbase RT`, `IBKR RT`. Drives the Data badge and the delayed-data banner. |
| `quote_time` | TEXT | - | Timestamp of the real-time quote, when there was one. NULL means the row is delayed data. |
| `day_change_pct` | REAL | - | Today's percent move. The default sort for the Dashboard and Markets tables. |
| `prev_close` | REAL | - | Previous session's close, for the day change. |
| `rsi` | REAL | - | Relative Strength Index, 14 period. |
| `adx` | REAL | - | Average Directional Index, 14 period — trend strength, not direction. |
| `confidence` | REAL | - | 0-100. Share of the free indicators' weight that agrees with the signal. Shown as *Conf.* |
| `flip_ratio` | REAL | - | Distance between the engine's two adaptive lines as a fraction of this symbol's own 120-bar median gap. They cross at 0, so a low value means a signal change is near. Feeds the Dashboard's *Close to a signal change*. |
| `tr_n` | INTEGER | - | Track record: completed episodes of the **current** signal. NULL when there are none. |
| `tr_win_rate` | REAL | - | Track record: percent of those that finished profitable. The *Hit rate* column. |
| `tr_avg_return` | REAL | - | Track record: mean percent result of those episodes. |
| `tr_avg_bars` | REAL | - | Track record: mean hold length in **trading days**. |
| `tr_json` | TEXT | - | Full track record as JSON, including per-signal breakdowns and the open episode. Read by the chart page. |

### `watchlist`

One row per symbol you are following. The symbol is the primary key, so a symbol appears at most once.

*222 rows at the time this document was generated.*

| Column | Type | Key / rules | Meaning |
|---|---|---|---|
| `symbol` | TEXT | **PK** | Ticker in the app's canonical form. Option contracts are stored short (`EXEL260918C60`), never in the padded OCC form. |
| `added_at` | TEXT | required | When you added it. Local time, `YYYY-MM-DD HH:MM:SS`. Shown as the **Add Date** column, trimmed to the day, with the full timestamp in the tooltip; sortable, so clicking it groups the newest additions together. |
| `name` | TEXT | - | Long name from Yahoo, or Coinbase for crypto. |
| `asset_class` | TEXT | - | One of the nine classes. Detected from Yahoo's quoteType, falling back to the symbol's shape. |
| `class_verified` | INTEGER | required, default `0` | 0 = guessed from the symbol's shape, 1 = confirmed by Yahoo. Shape alone cannot tell SPY (ETF) from AAPL (equity), so unverified rows are resolved once in the background. |
| `synthetic` | INTEGER | required, default `0` | 1 = enrolled automatically because an option on this underlying is tracked. These refresh like any other symbol but are hidden from the Watch List and excluded from the screeners, and they are removed once their last contract goes. Adding the symbol by hand clears the flag. |

---

## 2. Controlled values

### Signals

Five values, in order. The engine's trend wording maps one-to-one onto them.

| Signal | Engine trend | Family |
|---|---|---|
| STRONG BUY | Strong Up Trend | Buy |
| BUY | Up Trend | Buy |
| HOLD | Neutral | Neutral |
| SELL | Down Trend | Sell |
| STRONG SELL | Strong Down Trend | Sell |

### Asset classes

| Key | Label | Can be held |
|---|---|---|
| `stock` | Stocks | yes |
| `fund` | Funds | yes |
| `futures` | Futures | yes |
| `forex` | Forex | yes |
| `crypto` | Crypto | yes |
| `index` | Indices | yes |
| `bond` | Bonds | yes |
| `economy` | Economy | no |
| `option` | Options | yes |

### Transition keys

Used by every alert filter. Strong Buy counts as Buy and Strong Sell as Sell, so the last two keys cover moves **inside** a family.

| Key | Meaning |
|---|---|
| `BUY>HOLD` | Buy → Hold |
| `HOLD>BUY` | Hold → Buy |
| `BUY>SELL` | Buy → Sell |
| `SELL>BUY` | Sell → Buy |
| `SELL>HOLD` | Sell → Hold |
| `HOLD>SELL` | Hold → Sell |
| `BUY>BUY` | Buy ↔ Strong Buy |
| `SELL>SELL` | Sell ↔ Strong Sell |

### Chart timeframes

| Key | Yahoo interval | History pulled |
|---|---|---|
| `5m` | 5m | 60d |
| `15m` | 15m | 60d |
| `30m` | 30m | 60d |
| `1h` | 1h | 730d |
| `4h` | 4h | 730d |
| `1d` | 1d | 2y |

Everything outside the chart — watch list, alerts, screeners, track record — uses `1d` only.

---

## 3. Computed fields

### Indicator snapshot

`indicators.snapshot()` returns these fields for one symbol, all computed locally from free daily bars. A handful are persisted to `signal_state`; the rest are recomputed on demand for the chart and screeners.

| Field | Meaning |
|---|---|
| `close` | Latest price the snapshot was computed on |
| `prev_close` | Previous session's close |
| `day_change` | Absolute move today |
| `day_change_pct` | Percent move today |
| `rsi` | Relative Strength Index, 14 |
| `macd` | MACD line, 12/26 |
| `macd_signal` | MACD signal line, 9 |
| `macd_hist` | MACD histogram — line minus signal |
| `sma20 / sma50 / sma200` | Simple moving averages |
| `ema21` | Exponential moving average, 21 |
| `atr` | Average True Range, 14 — typical daily range |
| `atr_pct` | ATR as a percent of price |
| `bb_upper / bb_mid / bb_lower` | Bollinger Bands, 20 period, 2 sigma |
| `bb_pos` | Where price sits inside the bands, 0-100 |
| `adx` | Trend strength, 14. Direction-free |
| `plus_di / minus_di` | Directional indicators behind ADX |
| `stoch_k / stoch_d` | Stochastic oscillator, 14/3 |
| `high_52w / low_52w` | 52-week extremes |
| `range_pos_52w` | Position in the 52-week range, 0-100 |
| `cci` | Commodity Channel Index, 20. Drives four screeners |
| `williams_r` | Williams %R, 14. Drives the Williams screen |
| `volume` | Latest session volume |
| `volume_avg20 / volume_avg30` | Average volume over 20 / 30 sessions |
| `volume_ratio` | Today's volume divided by the 20-day average |
| `realized_vol` | Annualised volatility of 20 daily returns |
| `change_1w … change_1y` | Trailing returns over 1w, 1m, 3m, 6m, 1y |

### Signal result

What the WTA engine returns for one symbol.

| Field | Meaning |
|---|---|
| `symbol` | The symbol analysed |
| `signal` | One of the five signal values |
| `trend` | The engine's trend wording |
| `st_trend` | Short-term ATR trailing-stop state, Up or Down |
| `price` | Latest close used |
| `bar_date` | Date of that bar |
| `signal_since` | First bar of the current signal run |
| `price_at_signal` | Close on that bar |
| `change_since_signal_pct` | Move since the signal began |
| `history` | Per-bar frame carrying `line1`, `line2`, `state`, `trend` and `signal` — the source for both the chart and the track record |

### Track record

Produced by `track_record.analyze()`. See the separate **Hit rate** document for how to read these and how far to trust them.

| Field | Meaning |
|---|---|
| `episodes_total` | Completed episodes across all signals |
| `by_signal` | Statistics broken out per signal value |
| `span` | First and last date covered |
| `record` | Statistics for the signal currently in force |
| `record.n` | Completed episodes of that signal |
| `record.win_rate` | Percent that finished profitable — the Hit rate |
| `record.avg_return / median_return` | Mean and median percent result |
| `record.avg_bars` | Mean hold length in trading days |
| `record.avg_mfe / avg_mae` | Average best and worst excursion inside a trade |
| `record.avg_win / avg_loss` | Mean winner and mean loser, separately |
| `current` | The open episode: bars so far, return, excursions |
| `current.return_percentile` | Where the open trade sits against the closed ones |
| `reliable` | False when there are fewer than 3 completed episodes |

### Screener criteria

Each screen is a list of these. A row passes only when **every** criterion verifies true; a criterion that cannot be evaluated shows a dash and disqualifies the row.

| Key | Column header | Threshold source |
|---|---|---|
| `price` | Price ≥ $3 | `CONFIG` |
| `avgvol` | Avg vol 30D > 100K | `CONFIG` |
| `perf3m` | Perf 3M ≥ 25% | `CONFIG` |
| `perf3m15` | Perf 3M ≥ 15% | `CONFIG` |
| `ccihot` | CCI 20 ≥ 45 | `CONFIG` |
| `ccigt` | CCI 20 > 45 | `CONFIG` |
| `cciband` | CCI 20 ≤ 45 and ≥ -45 | `CONFIG` |
| `ccicold` | CCI 20 ≤ -45 | `CONFIG` |
| `smacross` | SMA 20 ≥ SMA 200 | `CONFIG` |
| `relvol12` | Rel vol > 1.2 | `CONFIG` |
| `relvol5` | Rel vol > 5 | `CONFIG` |
| `ccicross` | CCI 20 crossed ↑ 45 | `CONFIG` |
| `wrcross` | W%R 14 crossed ↑ -80 | `CONFIG` |
| `chg10` | Day change > 10% | `CONFIG` |
| `ernsoon` | Reports | `CONFIG` |
| `erndate` | Earnings date | `CONFIG` |
| `ernwhen` | Timing | `CONFIG` |

Thresholds live in `screeners.CONFIG`:

| Setting | Value |
|---|---|
| `price_min` | 3.0 |
| `avg_vol_min` | 100000 |
| `perf_3m_min` | 25.0 |
| `perf_3m_newbuys` | 15.0 |
| `cci_hot` | 45.0 |
| `cci_band` | 45.0 |
| `rel_vol_newbuys` | 1.2 |
| `rel_vol_williams` | 5.0 |
| `chg_williams` | 10.0 |
| `wr_level` | -80.0 |

### Option contract symbol

`option_symbol.parse()` splits a contract into these parts. The app stores and displays the **short** form; the padded OCC form exists only when talking to Yahoo.

| Field | Meaning | Example |
|---|---|---|
| `root` | Underlying ticker | `EXEL` |
| `ymd` | Expiry as YYMMDD | `260918` |
| `expiry` | Expiry as an ISO date | `2026-09-18` |
| `cp` | Call or put | `C` |
| `right` | Readable form | `Call` |
| `strike` | Strike price as a number | `60.0` |

---

## 4. Settings keys

Everything in the `settings` table. All values are stored as text.

| Key | Controls | Values |
|---|---|---|
| `theme` | Active colour theme | one of 7 theme keys |
| `layout` | Sidebar layout | `dashboard` or `focus` |
| `chart_type` | Chart style on Signals & Chart | `candlestick`, `bar`, `line` |
| `timeframe` | Remembered chart timeframe | `5m` `15m` `30m` `1h` `4h` `1d` |
| `screener_universe` | Symbols the Screeners run over | `core` or `sp500` |
| `feature_track_record` | Hit rate / track record on or off | `0` or `1` |
| `feature_earnings` | Earnings badge on or off | `0` or `1` |
| `email_on_portfolio` | Master email switch, held symbols | `0` or `1` |
| `email_on_watchlist` | Master email switch, watched-only symbols | `0` or `1` |
| `email_filter_portfolio` | Transitions that may email for holdings | comma-separated keys |
| `email_filter_watchlist` | Transitions that may email for the watch list | comma-separated keys |
| `alert_window_min` | Minutes over which a repeat of an already-emailed signal is muted | integer, 0 disables |
| `expiry_alerts_on` | Option expiry ladder emails | `0` or `1`, default on |
| `position_alerts_on` | Position exit alerts and the short-contract sweep | `0` or `1`, default on |
| `option_multiplier` | Shares per contract for **new** option holdings; existing rows keep what they have | number, default `100` |
| `feature_greeks` | Delta and theta on option rows, plus delta exposure | `0` or `1` |
| `risk_free_rate` | Rate used by the greeks, as a percentage | number, default `4` |
| `option_multiplier` | Shares per contract applied to **new** option holdings; existing rows keep what they have | number, default `100` |
| `alert_outcomes_last` | Last date alert outcomes were stamped — makes the nightly job idempotent | `YYYY-MM-DD` |
| `earnings_report_on` | Daily earnings report email | `0` or `1` |
| `earnings_report_time` | Send time for that report, New York time | `HH:MM` |
| `earnings_report_last` | Last date it was sent, New York date — makes the send idempotent | `YYYY-MM-DD` |
| `alert_filter` | Alerts tab **view** filter | comma-separated keys |
| `alert_filter_emails` | Whether the view filter also gates email | `0` or `1` |

