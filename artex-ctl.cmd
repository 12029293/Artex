@echo off
rem ============================================================================
rem  ARTEX control script  --  start / stop / restart / status / log
rem
rem  This is the INTERACTIVE counterpart to start-artex.cmd:
rem    start-artex.cmd   supervisor loop owned by the "ARTEX" scheduled task
rem                      (runs forever, auto-restarts)
rem    artex-ctl.cmd     this file: run it by hand, returns when done
rem
rem  Why a batch file and not PowerShell: this host's task scheduler cannot run
rem  PowerShell launchers, and passing CJK paths to a child "powershell -File"
rem  mangles them into a GBK mojibake directory.
rem
rem  Why this hostname-free style: every path is derived from %~dp0, so the
rem  script works from any CWD and from any mount point.
rem
rem  Usage:
rem    artex-ctl.cmd            start (waits for health, then returns)
rem    artex-ctl.cmd start      same as above
rem    artex-ctl.cmd stop       stop the server (leaves PostgreSQL running)
rem    artex-ctl.cmd restart    stop then start
rem    artex-ctl.cmd status     report process / ports / health
rem    artex-ctl.cmd log        follow the server error log
rem ============================================================================
setlocal enabledelayedexpansion

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

set "EXE=%ROOT%\artex.exe"
set "LOGDIR=%ROOT%\runlogs"
set "DATADIR=%ROOT%\data"
set "PGBIN=%ROOT%\pg\pgsql\bin"
set "HEALTH=http://127.0.0.1:8787/api/health"
rem Handed to PowerShell through the environment, which preserves the real
rem Unicode path. Never build a helper script by echoing a CJK path: cmd writes
rem in the OEM code page and corrupts it (see :find_pid).
set "ARTEX_ROOT=%ROOT%"

if not exist "%LOGDIR%" mkdir "%LOGDIR%" >nul 2>&1
if not exist "%DATADIR%" mkdir "%DATADIR%" >nul 2>&1

set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=start"

if /i "%ACTION%"=="start"   goto do_start
if /i "%ACTION%"=="stop"    goto do_stop
if /i "%ACTION%"=="restart" goto do_restart
if /i "%ACTION%"=="status"  goto do_status
if /i "%ACTION%"=="log"     goto do_log
echo [x] Unknown action: %ACTION%
echo     Use: start, stop, restart, status, log
exit /b 2

rem ---------------------------------------------------------------------------
rem  start
rem ---------------------------------------------------------------------------
:do_start
if not exist "%EXE%" (
  echo [x] artex.exe not found: %EXE%
  exit /b 1
)

rem Guard against a second supervisor: the "ARTEX" task runs start-artex.cmd, which
rem holds artex.exe in the FOREGROUND and restarts it forever. If that loop is live
rem and we launch our own copy, ours cannot bind the port, the loop retries, and the
rem two fight indefinitely. Detect the loop and refuse instead.
call :supervisor_running
if not errorlevel 1 (
  echo [^^!] The "ARTEX" scheduled task is running its supervisor loop.
  echo     Manage it with the task, not this script:
  echo       schtasks /End /TN "ARTEX"      then re-run this command
  call :probe_health
  exit /b 1
)

rem Already running? A previous interactive run or a stray double-click can leave a
rem bare artex.exe holding the port; never start a second copy.
call :find_pid
if defined ARTPID (
  echo [=] ARTEX already running ^(PID !ARTPID!^)
  call :probe_health
  exit /b 0
)

call :ensure_pg
if errorlevel 1 (
  echo [x] PostgreSQL 127.0.0.1:5432 is not reachable.
  echo     Start it with:  schtasks /Run /TN "ARTEX-pg"
  exit /b 1
)

echo [^>] Starting ARTEX ...
rem /D sets the working directory: config.json is resolved against the CWD, so
rem launching from anywhere else would silently ignore the deployment config.
start "ARTEX" /B /D "%ROOT%" "%EXE%" -addr 127.0.0.1:8787 -proxy 127.0.0.1:8788 -data "%DATADIR%" >> "%LOGDIR%\artex.out.log" 2>> "%LOGDIR%\artex.err.log"

call :wait_health
if errorlevel 1 (
  echo [x] Started but the health check failed. Last error lines:
  echo     ------------------------------------------------------------
  powershell -NoProfile -Command "if (Test-Path '%LOGDIR%\artex.err.log') { Get-Content '%LOGDIR%\artex.err.log' -Tail 15 }"
  echo     ------------------------------------------------------------
  exit /b 1
)
call :probe_health
echo [ok] ARTEX is up:  http://127.0.0.1:8787
exit /b 0

rem ---------------------------------------------------------------------------
rem  stop
rem ---------------------------------------------------------------------------
:do_stop
call :find_pid
if not defined ARTPID (
  echo [=] ARTEX is not running.
  exit /b 0
)
echo [^>] Stopping ARTEX ^(PID !ARTPID!^) ...
taskkill /PID !ARTPID! /T /F >nul 2>&1

set /a sw=0
:stop_wait
call :find_pid
if not defined ARTPID goto stop_done
set /a sw+=1
if !sw! geq 20 goto stop_forced
ping -n 2 127.0.0.1 >nul 2>&1
goto stop_wait
:stop_forced
echo [^^!] Process still alive after 20s; check it manually.
exit /b 1
:stop_done
echo [ok] ARTEX stopped.
exit /b 0

rem ---------------------------------------------------------------------------
rem  restart
rem ---------------------------------------------------------------------------
:do_restart
call "%~f0" stop
if errorlevel 1 exit /b 1
rem Let the listener leave TIME_WAIT so the new process can bind the port.
ping -n 3 127.0.0.1 >nul 2>&1
call "%~f0" start
exit /b !ERRORLEVEL!

rem ---------------------------------------------------------------------------
rem  status
rem ---------------------------------------------------------------------------
:do_status
echo === ARTEX status ===
if exist "%EXE%" (
  echo   exe      : %EXE%
  for %%F in ("%EXE%") do echo   size     : %%~zF bytes
  for %%F in ("%EXE%") do echo   built    : %%~tF
) else (
  echo   exe      : MISSING
)
call :find_pid
if defined ARTPID (
  echo   process  : running, PID !ARTPID!
) else (
  echo   process  : not running
)

rem Who owns the lifecycle matters for operations: the supervisor restarts the
rem server automatically, while a ctl-started instance does not survive a crash.
call :supervisor_running
if errorlevel 1 (
  echo   supervisor: off ^(task "ARTEX" idle; this process will not auto-restart^)
) else (
  echo   supervisor: ON ^(task "ARTEX" loop; it restarts the server automatically^)
)

call :pg_up
if errorlevel 1 (echo   postgres : DOWN) else (echo   postgres : up)

call :port_up 8787
if errorlevel 1 (echo   :8787    : not listening) else (echo   :8787    : listening)
call :port_up 8788
if errorlevel 1 (echo   :8788    : not listening) else (echo   :8788    : listening)

call :probe_health
echo   ---- last 5 supervisor log lines ----
powershell -NoProfile -Command "if (Test-Path '%LOGDIR%\artex.log') { Get-Content '%LOGDIR%\artex.log' -Tail 5 }"
exit /b 0

rem ---------------------------------------------------------------------------
rem  log
rem ---------------------------------------------------------------------------
:do_log
if not exist "%LOGDIR%\artex.err.log" (
  echo [=] No error log yet: %LOGDIR%\artex.err.log
  exit /b 0
)
powershell -NoProfile -Command "Get-Content '%LOGDIR%\artex.err.log' -Tail 60 -Wait"
exit /b 0

rem ===========================================================================
rem  helpers
rem ===========================================================================

rem Sets ARTPID to the artex.exe PID belonging to THIS deployment, or leaves it
rem undefined.
rem
rem Two traps this avoids:
rem  1. "cmd echo" writes in the OEM code page, so a CJK path echoed into a helper
rem     file comes back mojibake (D:\逆向 -> D:\閫嗗悜) and never matches any real
rem     process. The helper therefore never receives a path from cmd: it derives
rem     the expected exe path from the script's own location.
rem  2. Piping through "for /f" needs ^| escaping that fails silently, so the query
rem     lives in a temp .ps1.
:find_pid
set "ARTPID="
set "PS1=%TEMP%\artex_pid.ps1"
rem The helper reads the deployment root from the environment (ARTEX_ROOT), never
rem from an inlined path: "cmd echo" would transcode a CJK path to the OEM code
rem page and the comparison would silently match nothing.
> "%PS1%" echo $exe = Join-Path $env:ARTEX_ROOT 'artex.exe'
>> "%PS1%" echo $p = Get-Process artex -ErrorAction SilentlyContinue
>> "%PS1%" echo if ($p) { $p ^| Where-Object { $_.Path -eq $exe } ^| Select-Object -First 1 -ExpandProperty Id }
for /f "usebackq delims=" %%P in (`powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1%" 2^>nul`) do set "ARTPID=%%P"
del "%PS1%" >nul 2>&1
exit /b 0

rem errorlevel 0 when the "ARTEX" task's supervisor loop (start-artex.cmd) is alive.
rem Detected via cmd.exe running our supervisor script; the artex.exe child alone is
rem not enough, because this script starts one too. As everywhere else, the query
rem lives in a temp .ps1 so no ^| escaping has to survive the cmd round-trip.
:supervisor_running
set "PS2=%TEMP%\artex_sup.ps1"
> "%PS2%" echo $h = Get-CimInstance Win32_Process -Filter "Name='cmd.exe'" -ErrorAction SilentlyContinue
>> "%PS2%" echo $h = $h ^| Where-Object { $_.CommandLine -and $_.CommandLine.Contains('start-artex.cmd') }
>> "%PS2%" echo if ($h) { exit 0 } else { exit 1 }
powershell -NoProfile -ExecutionPolicy Bypass -File "%PS2%" >nul 2>&1
set "SUPER=!ERRORLEVEL!"
del "%PS2%" >nul 2>&1
exit /b !SUPER!

rem Waits up to ~90s for /api/health to answer. errorlevel 1 on timeout.
:wait_health
set /a wh=0
:wait_health_loop
call :probe_health_quiet
if not errorlevel 1 exit /b 0
set /a wh+=1
if !wh! geq 45 exit /b 1
ping -n 3 127.0.0.1 >nul 2>&1
goto wait_health_loop

rem Prints the health JSON (or a clear failure line).
:probe_health
powershell -NoProfile -Command "try { (Invoke-WebRequest '%HEALTH%' -UseBasicParsing -TimeoutSec 5).Content } catch { 'health   : unreachable' }"
exit /b 0

rem Silent probe. errorlevel 0 = healthy.
:probe_health_quiet
powershell -NoProfile -Command "try { $null = Invoke-WebRequest '%HEALTH%' -UseBasicParsing -TimeoutSec 3; exit 0 } catch { exit 1 }" >nul 2>&1
exit /b !ERRORLEVEL!

rem errorlevel 0 when PostgreSQL accepts connections.
:pg_up
"%PGBIN%\pg_isready.exe" -h 127.0.0.1 -p 5432 >nul 2>&1
exit /b !ERRORLEVEL!

rem errorlevel 0 when something listens on the given port.
:port_up
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort %~1 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>&1
exit /b !ERRORLEVEL!

rem errorlevel 0 when PostgreSQL is up (starting it via the pg task if needed).
:ensure_pg
call :pg_up
if not errorlevel 1 exit /b 0
echo [^>] PostgreSQL is down; trying the ARTEX-pg task ...
schtasks /Run /TN "ARTEX-pg" >nul 2>&1
set /a pw=0
:ensure_pg_wait
call :pg_up
if not errorlevel 1 (
  echo [ok] PostgreSQL is up.
  exit /b 0
)
set /a pw+=1
if !pw! geq 30 exit /b 1
ping -n 3 127.0.0.1 >nul 2>&1
goto ensure_pg_wait
