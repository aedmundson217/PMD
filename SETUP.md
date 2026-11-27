# Premium Market Dashboard — setup

Windows, Python 3.11+ (3.14 works). No API keys, no paid data feed, no account
anywhere — every data source this uses is free and public.

## 1. Create the virtual environment

From inside this folder:

```
python -m venv venv
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 2. (Optional) Email alerts

Create a file called `.env` in this folder if you want signal changes emailed
to you. Skip it entirely otherwise — alerts are still recorded in the app, you
just won't get mail.

```
EMAIL_ADDRESS=you@gmail.com
EMAIL_PASSWORD=your-16-char-google-app-password
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
ALERT_TO=you@gmail.com
REFRESH_MINUTES=15
```

`EMAIL_PASSWORD` must be a Google **App Password**, not your normal password:
myaccount.google.com → Security → App passwords.

## 3. Run it

```
venv\Scripts\python.exe app.py
```

or double-click `run_tracker.bat`, then open <http://127.0.0.1:5001>.

The first page load takes ~15 seconds while it downloads daily bars and
computes signals. After that everything is cached for 15 minutes.

## 4. Add your own symbols

The database starts empty and is created on first run. Go to **Watch List** and
add tickers — anything Yahoo Finance knows will work:

| Type | Example |
|---|---|
| Stock | `AAPL` |
| ETF / mutual fund | `SPY`, `FXAIX` |
| Futures | `ES=F` |
| Forex | `EURUSD=X` |
| Crypto | `BTC-USD` |
| Index | `^GSPC` |
| Treasury yield | `^TNX` |
| Option contract | `SPY260918C700` |

Holdings go on the **Portfolio** tab (symbol, shares, buy price, buy date), or
bulk-import them with **Import Holdings**.

### Importing holdings from a file

Comma, pipe, tab or semicolon delimited — the delimiter is detected. With a
header row the column order doesn't matter; without one the order is
`symbol, shares, buy price, buy date`.

```
Symbol,Shares,Buy Price,Buy Date
AAPL,15,$311.30,08/21/2026
BTC-USD,0.25,"$62,000.00",2026-07-01
```

or, pipe-delimited without a header:

```
MSFT|10|481.15|2026-08-05
NVDA|25|216.85|08/05/2026
```

Header names are flexible (`ticker`/`symbol`, `qty`/`shares`/`quantity`,
`cost basis`/`buy price`/`price`, `purchase date`/`date`). Dollar signs and
thousands separators are stripped. Dates accept ISO or US style; a missing
date defaults to today. Any row that can't be used is reported on screen with
its line number and the reason — nothing is skipped silently.

The **Watch List** tab imports the same way, with just a symbol column and an
optional name.

## Where the data comes from

| What | Source | Cost |
|---|---|---|
| Daily bars (all asset classes) | Yahoo Finance | free, no key |
| Live crypto spot | Coinbase Exchange public API | free, no key |
| Crypto history for coins Yahoo lacks | Coinbase daily candles | free, no key |
| Labor & inflation stats | US Bureau of Labor Statistics API | free, no key |
| Federal debt rate | US Treasury FiscalData | free, no key |
| Option chains | Yahoo Finance | free, delayed |
| Signals | computed locally by the WTA engine | — |

Real-time equity quotes are optional: if you run Interactive Brokers TWS or
IB Gateway on the same machine the app finds it automatically and switches
those rows to `IBKR RT`. Otherwise rows are honestly labelled `DELAYED`.

## Notes

- `portfolio.db` is created on first run and holds *your* watch list, holdings
  and alerts. It is personal data — don't pass it on.
- This is a local single-user app. It has no login, so don't expose port 5001
  to the internet.
