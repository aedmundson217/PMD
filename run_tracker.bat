@echo off
REM Premium Market Dashboard - quick relaunch.
REM Run setup_and_run.bat once first; that creates the virtual environment.
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo No virtual environment here yet.
    echo Run setup_and_run.bat first - it creates one and installs the
    echo dependencies. After that, this script starts the app quickly.
    pause
    exit /b 1
)

echo Starting on http://127.0.0.1:5001  (Ctrl-C to stop)
start "" http://127.0.0.1:5001
venv\Scripts\python.exe app.py
pause
