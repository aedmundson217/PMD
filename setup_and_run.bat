@echo off
REM Premium Market Dashboard - Windows launcher.
REM Creates the virtual environment on first run, then starts the app.
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo First run - creating the virtual environment...
    py -3 -m venv venv 2>nul || python -m venv venv
    if not exist "venv\Scripts\python.exe" (
        echo Could not create the virtual environment.
        echo Install Python 3.11+ from https://www.python.org/downloads/windows/
        echo and tick "Add python.exe to PATH".
        pause
        exit /b 1
    )
    venv\Scripts\python.exe -m pip install --upgrade pip
    venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Dependency install failed.
        pause
        exit /b 1
    )
)

echo Starting on http://127.0.0.1:5001  (Ctrl-C to stop)
start "" http://127.0.0.1:5001
venv\Scripts\python.exe app.py
pause
