@echo off
REM Premium Market Dashboard - stop (hidden, detached). See PMD.ps1.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0PMD.ps1" stop %*
