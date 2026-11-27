# Premium Market Dashboard — install guide

A local, single-user web app. It runs entirely on your own machine, uses only
free public data sources, and needs **no API keys, no logins, and no paid
feed**. Nothing is sent anywhere except your own requests to Yahoo Finance,
Coinbase, the US Bureau of Labor Statistics and US Treasury FiscalData.

You need three things: Python 3.11 or newer, the files from
`Premium_Market_Dashboard_share.zip`, and about 5 minutes.

## At a glance

| Step | Windows 10 / 11 | macOS (Intel & Apple Silicon) |
|---|---|---|
| **Install Python** | python.org installer — **tick "Add python.exe to PATH"** | python.org installer + run `Install Certificates.command`, or `brew install python@3.13` |
| **Unpack** | Extract All… to a folder under your user profile | Double-click the zip, move the folder out of Downloads |
| **Extra step** | none | clear Gatekeeper quarantine (one command — page 3) |
| **Launch** | double-click `setup_and_run.bat` | double-click `run_tracker.command` |
| **Opens at** | `http://127.0.0.1:5001` | `http://127.0.0.1:5001` |
| **First run** | ~90 s to build the environment, then up to 3 min for the first dashboard load | same |
| **Stop it** | close the console window, or `Ctrl-C` | `Ctrl-C` in Terminal |

The first run of either launcher builds its own private Python environment
inside the app folder. It touches nothing else on the machine, and deleting the
folder uninstalls it completely.

---

## Windows 10 / 11

### 1. Install Python

Only if you don't already have it. Check first — open PowerShell and run:

```
python --version
```

If that prints `Python 3.11` or higher, skip to step 2.

Otherwise download the installer from
<https://www.python.org/downloads/windows/> (3.12 or 3.13 recommended) and,
**on the first screen of the installer, tick "Add python.exe to PATH"** before
clicking Install. Missing that checkbox is the single most common failure.

### 2. Unpack the app

Right-click `Premium_Market_Dashboard_share.zip` → **Extract All…** and put it
somewhere under your user folder, e.g. `C:\Users\<you>\Premium_Market_Dashboard`.

Do **not** leave it inside the `Downloads` zip preview window — Windows will
run it read-only and the database won't be created.

### 3. Run it

Double-click **`setup_and_run.bat`**.

The first run creates a private virtual environment and downloads the
dependencies (~90 seconds, ~250 MB). Every run after that starts in a second.
Your browser opens automatically at <http://127.0.0.1:5001>.

If Windows SmartScreen shows "Windows protected your PC", click
**More info → Run anyway** — the batch file is unsigned, which is expected.

If Windows Firewall prompts, you can safely click **Cancel/Deny**. The app only
listens on `127.0.0.1` (your own machine) and never needs an inbound rule.

### 4. First load takes a few minutes

The dashboard page blocks until the market cache is built the very first time.
Give it up to **3 minutes** on the first launch. Every load after that is
instant, and the cache refreshes in the background every 15 minutes.

### 5. Stopping it

Close the black console window, or press `Ctrl-C` in it.

---

## macOS (Intel and Apple Silicon)

### 1. Install Python

macOS does not ship a usable Python 3.11+. Check what you have — open
**Terminal** (Applications → Utilities) and run:

```
python3 --version
```

If it prints 3.11 or higher, skip to step 2. Otherwise install it either way:

- **Installer (simplest):** download from
  <https://www.python.org/downloads/macos/> and run it. Afterwards, open the
  `Python 3.x` folder in Applications and **double-click
  `Install Certificates.command`**. Skipping this causes SSL errors when the
  app fetches market data.
- **Homebrew:** `brew install python@3.13`

### 2. Unpack the app

Double-click `Premium_Market_Dashboard_share.zip` in Finder. Move the resulting
folder somewhere permanent, e.g. `~/Premium_Market_Dashboard` — not the
Downloads folder, where macOS may quarantine it.

### 3. Clear the quarantine flag

Anything downloaded from mail or the web is quarantined by Gatekeeper and the
launcher will refuse to open. In Terminal, `cd` into the folder and run:

```
xattr -dr com.apple.quarantine . && chmod +x run_tracker.command
```

To `cd` into the folder without typing the path: type `cd ` (with a space) in
Terminal, then drag the folder from Finder onto the Terminal window and press
Return.

### 4. Run it

Double-click **`run_tracker.command`** in Finder.

If macOS still says *"cannot be opened because it is from an unidentified
developer"*, right-click the file → **Open** → **Open**. You only have to do
that once.

The first run creates a private virtual environment and downloads the
dependencies (~90 seconds). Terminal stays open showing the log, and your
browser opens at <http://127.0.0.1:5001>.

### 5. First load takes a few minutes

Same as Windows — allow up to **3 minutes** for the first dashboard load while
the market cache is built. Everything after that is instant.

### 6. Stopping it

Press `Ctrl-C` in the Terminal window, then close it.

### Note on port 5001

macOS Monterey and later use port **5000** for AirPlay Receiver. This app uses
**5001**, so there is no conflict. If 5001 is somehow taken, create a `.env`
file (see below) with `PORT=5002` and use that in the browser instead.

---

## Optional configuration (both platforms)

Everything below is optional. With no configuration at all the dashboard works
fully — you just won't get email.

### Email alerts — set these in the app

Go to the **Settings** tab, find **Email alerts**, and fill in the form. No
files to edit, and it works the same in the packaged build and from source.

| Field | What to put in it |
|---|---|
| **Send from** | The mailbox the alerts are sent *from*, e.g. `you@gmail.com`. |
| **App password** | For Gmail this must be a 16-character **App Password**, not your normal password: myaccount.google.com → Security → 2-Step Verification → App passwords. Leave blank when editing later to keep the saved one. |
| **Send alerts to** | Where the alerts land. Leave blank to send them to yourself. |
| **SMTP server / port** | `smtp.gmail.com` and `587` by default. Other providers publish their own. |

Press **Save**, then **Send a test email** — that confirms the password works
straight away instead of at the next signal change. If it fails, the page tells
you why. **Turn off** clears the account; in-app alerts continue either way.

Your settings are stored in `portfolio.db` next to the app and never leave the
machine.

### Tuning (optional, source runs only)

These are read from a `.env` file beside the app. Copy `.env.example` to `.env`
to use them. Email can also be set this way, but anything saved on the Settings
tab wins.

| Setting | What it does |
|---|---|
| `REFRESH_MINUTES` | How often signals recompute. Default 15. |
| `MARKET_CACHE_MINUTES` | How long market data is cached. Default 15. |
| `PORT` | Change only if 5001 is in use. Default 5001. |

Alerts are always recorded in the **Alerts** tab whether or not email is set up.

### Real-time quotes (optional, Windows or Mac)

If Interactive Brokers TWS or IB Gateway is running on the **same machine**
with the API enabled, the app finds it automatically (it probes ports 7496,
7497, 4001, 4002) and switches equity rows to `IBKR RT`. Without it, rows are
honestly labelled `DELAYED` and everything still works. Nobody on the team
needs an IBKR account to use this.

---

## Adding your own data

The database starts **empty** and is created on first run.

- **Watch List** tab → add tickers. Anything Yahoo Finance knows works:
  `AAPL`, `SPY`, `FXAIX`, `ES=F`, `EURUSD=X`, `BTC-USD`, `^GSPC`, `^TNX`,
  `SPY260918C700`.
- **Portfolio** tab → add holdings (symbol, shares, buy price, buy date), or
  bulk-import from a CSV. Comma, pipe, tab and semicolon delimiters are all
  detected; dollar signs and thousands separators are stripped; bad rows are
  reported by line number rather than skipped silently.

See `USER_GUIDE.md` for the full tour and
`Market_Dashboard_SCREEN_WALKTHROUGHv3.pdf` for annotated screenshots.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| Windows: `'python' is not recognized` | Python isn't on PATH. Re-run the installer, choose **Modify**, and tick "Add python.exe to PATH". |
| Mac: `run_tracker.command` does nothing / "unidentified developer" | Run the `xattr -dr com.apple.quarantine .` command in step 3, or right-click → Open. |
| Mac: `SSL: CERTIFICATE_VERIFY_FAILED` | Run `Install Certificates.command` from the Python 3.x folder in Applications. |
| Dashboard spins forever on first load | Normal for up to ~3 minutes on a cold cache. The other tabs load immediately in the meantime. |
| Prices look stale | Yahoo data is delayed by design. The source is labelled on every row. |
| Port already in use | Set `PORT=5002` in `.env`. |
| Want to start over | Quit the app and delete `portfolio.db`. It is recreated empty on the next run. |

---

## Privacy and safety

- `portfolio.db` holds **your** watch list, holdings and alerts. It is personal
  financial data — it is not in the shared zip and should not be passed on.
  Everyone starts with their own empty database.
- The app has **no login**. It binds to `127.0.0.1` only. Do not port-forward
  it, put it behind a public reverse proxy, or expose 5001 to the internet.
- Nothing in this app places trades. It is read-only market analysis.
