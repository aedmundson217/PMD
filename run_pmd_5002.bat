@echo off
REM ---------------------------------------------------------------------------
REM Premium Market Dashboard - standalone launcher on port 5002.
REM
REM Double-click this. It runs in its own window and stays up until you close
REM it or press Ctrl-C - nothing else can stop it out from under you.
REM
REM Port 5002 deliberately: the older single-list dashboard in
REM OptionAIAgent\market_tracker uses 5001, so both can run side by side.
REM PORT is set here rather than in .env because load_dotenv does not override
REM a variable the environment already carries, so this always wins.
REM ---------------------------------------------------------------------------
cd /d "%~dp0"

set PORT=5002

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

echo.
echo Premium Market Dashboard  -  http://127.0.0.1:5002
echo Leave this window open. Ctrl-C stops the app.
echo.
start "" http://127.0.0.1:5002
venv\Scripts\python.exe app.py
pause
