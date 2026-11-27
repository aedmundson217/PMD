"""
Build Premium_Market_Dashboard_share.zip — the copy you send a colleague.

    venv\\Scripts\\python.exe build_share_zip.py

The previous archive was assembled by hand, which is how it silently went a
day out of date. This lists what belongs in a share build explicitly, so
re-running it after any change produces a correct archive.

Two rules govern the contents:

  * **Everything needed to run**, and nothing else. No virtualenv, no caches,
    no build tooling, no screenshots.
  * **Nothing private.** `.env` holds a real mail password and `portfolio.db`
    holds real positions. Both are denied by pattern, and the archive is
    re-opened and re-checked after writing — a leak here is unrecoverable
    once the file is sent.

`.env.example` ships in its place so the recipient knows which keys to set.
"""
from __future__ import annotations

import fnmatch
import os
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
# The archive always lives beside this script, in market_tracker/. Copies
# kept anywhere else go stale silently — an out-of-date one existed in the
# parent folder for a day before anyone noticed.
OUT = HERE / "Premium_Market_Dashboard_share.zip"
TMP = HERE / "Premium_Market_Dashboard_share.zip.tmp"

# ---------------------------------------------------------------- contents
CODE = [
    "app.py",
    "apppaths.py",
    "asset_classes.py",
    "csv_import.py",
    "digest.py",
    "earnings.py",
    "earnings_calendar.py",
    "earnings_report.py",
    "indicators.py",
    "market_data.py",
    "alert_outcomes.py",
    "greeks.py",
    "option_expiry.py",
    "option_symbol.py",
    "position_alerts.py",
    "quotes.py",
    "screener5m.py",
    "screeners.py",
    "signal_engine.py",
    "track_record.py",
    "universe.py",
]

TEMPLATES = [
    "templates/_macros.html",
    "templates/alerts.html",
    "templates/base.html",
    "templates/dashboard.html",
    "templates/index.html",
    "templates/markets.html",
    "templates/portfolio.html",
    "templates/screener.html",
    "templates/screeners.html",
    "templates/settings.html",
]

LAUNCHERS = [
    "requirements.txt",
    "run_tracker.bat",
    "run_tracker.command",
    "setup_and_run.bat",
]

DOCS = [
    "INSTALL.md",
    "README.md",
    "SETUP.md",
    "USER_GUIDE.md",
    "USER_GUIDE.pdf",
    "SCREENER_VS_TRADINGVIEW.md",
    "SCREENER_VS_TRADINGVIEW.pdf",
    "DATA_ELEMENTS.md",
    "DATA_ELEMENTS.pdf",
    "HIT_RATE.md",
    "HIT_RATE.pdf",
    "ENHANCEMENT_PROPOSALS.md",
    "ENHANCEMENT_PROPOSALS.pdf",
    "Premium_Market_Dashboard_INSTALL.pdf",
    "Market_Dashboard_SCREEN_WALKTHROUGHv4.pdf",
]

MANIFEST = CODE + TEMPLATES + LAUNCHERS + DOCS

# Belt and braces. Anything matching these must never reach the archive, no
# matter how it got onto a list.
DENY = [
    ".env", ".env.*", "*.db", "*.sqlite*",
    "*_cache.json", "sp500_cache.json", "earnings_cache.json",
    "*.zip", "*.tmp", "*.bak", "*.pyc",
    "venv/*", "venv-build/*", "__pycache__/*", "screenshots/*", ".claude/*",
    # Frozen-build artefacts from build_exe.py.
    "dist/*", "build_pyinstaller/*", "*.spec",
]
# ...except the credential *template*, which is the point of shipping it.
DENY_EXCEPT = {".env.example"}

ENV_EXAMPLE = """# Premium Market Dashboard — copy to .env and fill in.
# Every value is optional; the app runs on free Yahoo data without any of them.

# Gmail address + APP PASSWORD (not your account password) for signal alerts.
EMAIL_ADDRESS=
EMAIL_PASSWORD=
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
ALERT_TO=

# Minutes between background signal refreshes (default 15).
REFRESH_MINUTES=15
# Minutes the market panels and screeners cache their data (default 15).
MARKET_CACHE_MINUTES=15
# Port the app listens on (default 5001).
PORT=5001
"""


def denied(name: str) -> bool:
    if name in DENY_EXCEPT:
        return False
    base = os.path.basename(name)
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(base, p)
               for p in DENY)


def env_example() -> str:
    """Prefer a real file, then the previous archive's copy, then the literal."""
    disk = HERE / ".env.example"
    if disk.exists():
        return disk.read_text(encoding="utf-8")
    if OUT.exists():
        try:
            with zipfile.ZipFile(OUT) as z:
                return z.read(".env.example").decode("utf-8")
        except Exception:
            pass
    return ENV_EXAMPLE


def build() -> Path:
    missing = [f for f in MANIFEST if not (HERE / f).exists()]
    if missing:
        raise SystemExit("missing from the working folder:\n  "
                         + "\n  ".join(missing))

    leaks = [f for f in MANIFEST if denied(f)]
    if leaks:
        raise SystemExit("manifest contains denied files:\n  "
                         + "\n  ".join(leaks))

    TMP.unlink(missing_ok=True)
    with zipfile.ZipFile(TMP, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(".env.example", env_example())
        for rel in MANIFEST:
            z.write(HERE / rel, rel)

    # Re-open and re-check. The manifest is checked above, but this catches
    # anything that slipped in some other way, and it is the last chance
    # before the file leaves the machine.
    with zipfile.ZipFile(TMP) as z:
        names = z.namelist()
        bad = [n for n in names if denied(n)]
        if bad:
            TMP.unlink(missing_ok=True)
            raise SystemExit("archive rejected — private files present:\n  "
                             + "\n  ".join(bad))
        if z.testzip() is not None:
            TMP.unlink(missing_ok=True)
            raise SystemExit("archive failed its own CRC check")

    OUT.unlink(missing_ok=True)
    TMP.replace(OUT)
    return OUT


if __name__ == "__main__":
    path = build()
    with zipfile.ZipFile(path) as z:
        infos = sorted(z.infolist(), key=lambda i: i.filename)
        raw = sum(i.file_size for i in infos)
    print(f"wrote {path.name}")
    print(f"  {len(infos)} files · {raw / 1e6:.1f} MB uncompressed · "
          f"{path.stat().st_size / 1e6:.1f} MB zipped")
