#!/bin/bash
# Premium Market Dashboard — macOS launcher.
# Creates the virtual environment on first run, then starts the app.
cd "$(dirname "$0")" || exit 1

PY=""
for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1; then
        v=$("$c" -c 'import sys;print(sys.version_info[0]*100+sys.version_info[1])')
        if [ "$v" -ge 311 ]; then PY="$c"; break; fi
    fi
done
if [ -z "$PY" ]; then
    echo "No Python 3.11+ found. Install it from https://www.python.org/downloads/macos/"
    read -r -p "Press Return to close."
    exit 1
fi

if [ ! -x venv/bin/python ]; then
    echo "First run — creating the virtual environment with $PY ..."
    "$PY" -m venv venv || { read -r -p "venv creation failed. Press Return."; exit 1; }
    venv/bin/python -m pip install --upgrade pip
    venv/bin/python -m pip install -r requirements.txt || {
        read -r -p "Dependency install failed. Press Return."; exit 1; }
fi

echo "Starting on http://127.0.0.1:5001  (Ctrl-C to stop)"
( sleep 4; open http://127.0.0.1:5001 ) &
venv/bin/python app.py
read -r -p "Server stopped. Press Return to close."
