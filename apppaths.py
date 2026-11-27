"""
Where the app reads its code and writes its data.

Running from source these are the same folder, which is why nothing needed
this module before. Inside a PyInstaller bundle they are different:

    RESOURCE_DIR  read-only, unpacked to a temp folder on every launch
                  (templates live here; anything written here is lost)
    DATA_DIR      next to the .exe, writable and persistent
                  (portfolio.db, .env and sp500_cache.json live here)

Writing the database into RESOURCE_DIR would silently discard the tester's
watch list and holdings every time they close the app.
"""

from __future__ import annotations

import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)

if FROZEN:
    # _MEIPASS is the temp folder PyInstaller unpacks the bundle into.
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    DATA_DIR = Path(sys.executable).parent
else:
    RESOURCE_DIR = Path(__file__).parent
    DATA_DIR = Path(__file__).parent


def resource(name: str) -> Path:
    """A file shipped with the app (read-only when frozen)."""
    return RESOURCE_DIR / name


def data(name: str) -> Path:
    """A file the app creates and updates (always writable)."""
    return DATA_DIR / name
