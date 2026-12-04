# PMD.ps1 — start / stop / status the Premium Market Dashboard, HIDDEN and DETACHED (2026-11-29).
#
# Started through WMI (Win32_Process.Create), so the app is not a child of the shell or the Claude
# session that ran this. Plain Start-Process was not enough: the bots died that way on 11/16 and
# 11/17, and the dashboard has needed restarting after every session restart for the same reason.
# Same approach as WTA-IBKR\IBKR-Bots.ps1 and WTA-Oanda\OANDA-Bots.ps1.
#
#   powershell -File PMD.ps1 status
#   powershell -File PMD.ps1 start   [-Port 5001]
#   powershell -File PMD.ps1 stop
#   powershell -File PMD.ps1 restart [-Port 5001]
#
# Already running is never started twice. Console output appends to console_logs\PMD.log, so the
# window that used to carry it is no longer where the yfinance noise and the request log live.
param([Parameter(Position = 0)][ValidateSet('start', 'stop', 'status', 'restart')][string]$Action = 'status',
      [int]$Port = 5001)

$Dir = $PSScriptRoot
$Py = Join-Path $Dir 'venv\Scripts\python.exe'
$App = Join-Path $Dir 'app.py'
$ConsoleLogs = Join-Path $Dir 'console_logs'
$Log = Join-Path $ConsoleLogs 'PMD.log'

# Matched on the FULL path to app.py, not the bare file name: every app in AI-Trading has an
# app.py, and "python app.py" in a command line says nothing about which one.
$Pattern = [regex]::Escape($App)

function Get-PmdProcs {
    @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -match $Pattern })
}

function Get-PortOwner([int]$p) {
    $c = Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue
    if ($c) { return @($c)[0].OwningProcess }
    return $null
}

function Start-Pmd {
    $running = Get-PmdProcs
    if ($running.Count) {
        "PMD already running (since {0:MM-dd HH:mm}), pid {1} - not started again" -f `
            $running[0].CreationDate, $running[0].ProcessId
        return
    }
    if (-not (Test-Path $Py))  { "MISSING $Py - run setup_and_run.bat once first"; return }
    if (-not (Test-Path $App)) { "MISSING $App"; return }

    $owner = Get-PortOwner $Port
    if ($owner) { "port $Port is already held by pid $owner - stop that first"; return }

    New-Item -ItemType Directory -Force $ConsoleLogs | Out-Null
    Add-Content -Path $Log -Value ("`r`n===== started {0:yyyy-MM-dd HH:mm:ss} on port $Port =====" -f (Get-Date))

    # PORT wins over .env: load_dotenv does not override a variable the environment already carries.
    $cmd = "cmd.exe /c title PMD && set PYTHONIOENCODING=utf-8 && set PORT=$Port && " +
           "`"$Py`" `"$App`" >> `"$Log`" 2>&1"
    $startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0 }
    $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = $cmd; CurrentDirectory = $Dir; ProcessStartupInformation = $startup }
    if ($r.ReturnValue -ne 0) { "PMD FAILED to start (WMI code {0})" -f $r.ReturnValue; return }

    # The WMI pid is the cmd.exe shim; wait for python to actually bind the port before reporting.
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 750
        if (Get-PortOwner $Port) { break }
    }
    $procs = Get-PmdProcs
    $owner = Get-PortOwner $Port
    if ($owner) { "PMD started hidden on http://127.0.0.1:$Port  (pid {0}, log {1})" -f $owner, $Log }
    elseif ($procs.Count) { "PMD process is up (pid {0}) but port $Port is not listening yet - check {1}" -f $procs[0].ProcessId, $Log }
    else { "PMD did not come up - check $Log" }
}

function Stop-Pmd {
    $procs = @(Get-PmdProcs)
    # An instance launched the old way - run_tracker.bat, or "python app.py" with a relative
    # path - carries no full path in its command line, so the pattern above cannot see it.
    # Whoever holds the port is the dashboard regardless of how it was started.
    foreach ($pt in 5001, 5002) {
        $o = Get-PortOwner $pt
        if ($o -and ($procs | Where-Object { $_.ProcessId -eq $o }).Count -eq 0) {
            $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$o" -ErrorAction SilentlyContinue
            if ($proc -and $proc.Name -eq 'python.exe') { $procs += $proc }
        }
    }
    if (-not $procs.Count) { "PMD not running"; return }
    foreach ($p in $procs) {
        # Kill the cmd.exe shim and its tree, or the redirect holds the log handle open.
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId=$($p.ParentProcessId)" -ErrorAction SilentlyContinue
        $root = if ($parent -and $parent.Name -eq 'cmd.exe') { $parent.ProcessId } else { $p.ProcessId }
        & taskkill /PID $root /T /F | Out-Null
        "PMD stopped (pid {0})" -f $root
    }
}

switch ($Action) {
    'start'  { Start-Pmd }
    'stop'   { Stop-Pmd }
    'restart' { Stop-Pmd; Start-Sleep -Seconds 3; Start-Pmd }
    'status' {
        $procs = Get-PmdProcs
        if ($procs.Count) {
            foreach ($p in $procs) {
                "PMD RUNNING since {0:MM-dd HH:mm} pid {1}" -f $p.CreationDate, $p.ProcessId
            }
            foreach ($p in 5001, 5002) {
                $o = Get-PortOwner $p
                if ($o) { "  port {0}: listening (pid {1})" -f $p, $o }
            }
            "  log: $Log"
        }
        else { "PMD stopped" }
    }
}
