@echo off
rem ============================================================================
rem  ARTEX one-click launcher  --  bring the stack up, then open the Web UI
rem
rem  What it does, in order:
rem    1. PostgreSQL   : reuse if up, otherwise start it as SYSTEM via the
rem                      "ARTEX-pg-system" task (falls back to "ARTEX-pg")
rem    2. ARTEX server : reuse if healthy, otherwise start it (supervisor task
rem                      first, detached process as fallback) and wait health
rem    3. Browser      : open http://127.0.0.1:8787 (Edge/Chrome app window)
rem
rem  Why batch and not PowerShell: this host's task scheduler cannot run
rem  PowerShell launchers, and cmd->powershell argument passing mangles CJK
rem  paths into a GBK mojibake directory. Every path below derives from %~dp0,
rem  so the script works from any CWD and any mount point.
rem
rem  Usage:
rem    artex-open.cmd              start everything if needed, then open the UI
rem    artex-open.cmd /noopen      start only, print the URL
rem    artex-open.cmd /plain       open in the default browser, no app window
rem    artex-open.cmd /wait 120    health timeout in seconds (default 180)
rem ============================================================================
setlocal enabledelayedexpansion

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "EXE=%ROOT%\artex.exe"
set "LOGDIR=%ROOT%\runlogs"
set "DATADIR=%ROOT%\data"
set "PGBIN=%ROOT%\pg\pgsql\bin"
set "URL=http://127.0.0.1:8787"
set "HEALTH=%URL%/api/health"
rem Handed to the PowerShell probes through the environment, which preserves the
rem real Unicode path. Never inline a CJK path into a cmd-built helper script.
set "ARTEX_ROOT=%ROOT%"
set "ARTEX_HEALTH=%HEALTH%"
set "ARTEX_URL=%URL%"

set "OPEN=1"
set "WAITMAX=180"
rem MODE=app opens a chrome-less window (Edge/Chrome), MODE=plain just hands the
rem URL to the default browser. Both paths are exercised before shipping.
set "MODE=app"
:parse_args
if "%~1"=="" goto args_done
if /i "%~1"=="/noopen" (set "OPEN=0" & shift & goto parse_args)
if /i "%~1"=="-noopen" (set "OPEN=0" & shift & goto parse_args)
if /i "%~1"=="/plain" (set "MODE=plain" & shift & goto parse_args)
if /i "%~1"=="-plain" (set "MODE=plain" & shift & goto parse_args)
if /i "%~1"=="/wait" (set "WAITMAX=%~2" & shift & shift & goto parse_args)
if /i "%~1"=="-wait" (set "WAITMAX=%~2" & shift & shift & goto parse_args)
echo [x] Unknown argument: %~1
echo     Use: artex-open.cmd [/noopen] [/plain] [/wait SECONDS]
exit /b 2
:args_done

if not exist "%LOGDIR%" mkdir "%LOGDIR%" >nul 2>&1
if not exist "%DATADIR%" mkdir "%DATADIR%" >nul 2>&1

echo ============================================================
echo  ARTEX launcher
echo   root : %ROOT%
echo   url  : %URL%
echo ============================================================

if not exist "%EXE%" (
  echo [x] artex.exe not found: %EXE%
  echo     This launcher must stay in the ARTEX install directory.
  call :hold_window
  exit /b 1
)

rem ---------------------------------------------------------------------------
rem  1) database
rem ---------------------------------------------------------------------------
call :pg_up
if not errorlevel 1 (
  echo [ok] PostgreSQL is up on 127.0.0.1:5432
  goto pg_ready
)
echo [^>] PostgreSQL is down; starting it ...
rem Two ways in, in order of reliability on this host:
rem   1. pg-supervise.ps1 run as SYSTEM - postgres.exe refuses an
rem      Administrators token, and "ARTEX-pg" (pgdba / Interactive logon) fails
rem      with "no valid credential" once that logon session is gone. SYSTEM has
rem      no such problem and is available whenever this launcher runs elevated.
rem   2. the legacy "ARTEX-pg" task, in case the SYSTEM path is blocked.
schtasks /Run /TN "ARTEX-pg-system" >nul 2>&1
set /a pw=0
:pg_wait
ping -n 3 127.0.0.1 >nul 2>&1
call :pg_up
if not errorlevel 1 goto pg_ready
set /a pw+=1
if !pw! equ 5 (
  echo [^!] SYSTEM task did not bring PostgreSQL up; trying the "ARTEX-pg" task.
  schtasks /Run /TN "ARTEX-pg" >nul 2>&1
)
if !pw! lss 40 goto pg_wait
echo [x] PostgreSQL did not come up within about 80s.
echo     Last lines of %ROOT%\pg\log\supervisor.log :
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path (Join-Path $env:ARTEX_ROOT 'pg\log\supervisor.log')) { Get-Content (Join-Path $env:ARTEX_ROOT 'pg\log\supervisor.log') -Tail 12 }"
call :err_tail
call :hold_window
exit /b 1
:pg_ready

rem ---------------------------------------------------------------------------
rem  2) ARTEX server
rem
rem  Branch semantics, deliberate:
rem   - supervisor task "ARTEX" already Running : its loop owns artex.exe, a
rem     second copy would fight for the port, so only wait for health.
rem   - task Ready but a bare artex.exe holds the port : an earlier interactive
rem     run; reuse it instead of fighting.
rem   - nothing running : prefer the supervisor task (auto-restart on crash),
rem     fall back to a detached process if the task cannot be started.
rem ---------------------------------------------------------------------------
call :probe_health
if not errorlevel 1 (
  echo [ok] ARTEX already healthy; reusing the running instance.
  goto server_ready
)

set "TASKSTATE="
rem Query CSV and take field 3: the LIST format has localized labels, so parsing
rem by label would break on a Chinese or English task scheduler.
for /f "usebackq tokens=1-3 delims=," %%A in (`schtasks /Query /TN "ARTEX" /FO CSV /NH 2^>nul`) do set "TASKSTATE=%%~C"
if defined TASKSTATE echo [i] supervisor task state: !TASKSTATE!

call :find_pid
if /i "!TASKSTATE!"=="Running" (
  rem The task shell is alive: either its supervisor loop is about to start
  rem artex.exe, or a supervisor sits in the 6s / 2min retry backoff. Nudge it.
  echo [^>] Supervisor task is already running; bringing up the server behind it.
  call :kick_supervisor
  call :wait_health 30
  if not errorlevel 1 goto server_ready
  if defined ARTPID (
    echo [^!] Supervisor did not deliver a healthy server in 30s; launching directly.
    call :launch_direct
  )
) else (
  if defined ARTPID (
    echo [^>] artex.exe already running as PID !ARTPID!, waiting for it.
  ) else (
    rem Starting the task (start-artex.cmd in the foreground) hangs at 0x41303
    rem when no console logon behind it is alive. So: drop a supervisor into the
    rem background first, and fall back to the task only when that fails.
    echo [^>] Launching ARTEX ...
    call :launch_direct
    call :wait_health 20
    if errorlevel 1 (
      echo [^!] Direct launch did not come up; starting supervisor task "ARTEX" ...
      schtasks /Run /TN "ARTEX" >nul 2>&1
    )
  )
)

call :wait_health %WAITMAX%
if errorlevel 1 (
  echo [x] ARTEX did not become healthy within %WAITMAX%s.
  call :err_tail
  call :hold_window
  exit /b 1
)
:server_ready
echo [ok] ARTEX is up: %URL%

rem ---------------------------------------------------------------------------
rem  3) browser
rem ---------------------------------------------------------------------------
if "%OPEN%"=="0" (
  echo [i] /noopen given; open %URL% yourself.
  exit /b 0
)

rem Two launch strategies, picked by measurement on this host:
rem
rem  app mode (where supported)
rem      Start-Process <browser> --app=<url> --user-data-dir=<own profile>
rem      The dedicated profile is what makes the call return: a Chromium browser
rem      started --app against a profile that is ALREADY open never hands the
rem      process back, it blocks for the lifetime of the window. A private
rem      profile costs nothing here because ARTEX keeps its state server-side.
rem
rem  plain mode (fallback, or /plain)
rem      The URL is handed to the default browser, which always returns.
rem
rem Never cmd's own "start": a double-clicked .cmd on this host has no console
rem association, and "start" of a GUI image then dies with
rem ERROR_SHUTDOWN_IN_PROGRESS before the browser is up.
rem
rem The wait below is bounded but honest: a second window is only reported as
rem opened when the browser really produced processes before the timeout. The
rem blocking call is never left running, so the launcher always exits.
set "PROFILE=%ROOT%\.browser-profile"
set "BROWSER="
if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" set "BROWSER=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not defined BROWSER if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "BROWSER=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not defined BROWSER if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "BROWSER=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"

if not defined BROWSER goto open_default
if "%MODE%"=="plain" goto open_default

echo [^>] Opening %URL% in an app window ...
set "ARTEX_BROWSER=!BROWSER!"
set "ARTEX_PROFILE=!PROFILE!"
set "ARTEX_EDGE_PROFILE=!PROFILE!"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$exe = $env:ARTEX_BROWSER; $prof = $env:ARTEX_PROFILE; $before = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -eq [IO.Path]::GetFileNameWithoutExtension($exe) } | ForEach-Object { $_.Id }); $a = @(('--app=' + $env:ARTEX_URL), ('--user-data-dir=' + $prof), '--no-first-run', '--window-size=1440,900'); $p = Start-Process -FilePath $exe -ArgumentList $a -PassThru -ErrorAction Stop; for ($i = 0; $i -lt 30; $i++) { if ($p.HasExited) { break }; $now = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -eq [IO.Path]::GetFileNameWithoutExtension($exe) } | ForEach-Object { $_.Id }); if (($now | Where-Object { $before -notcontains $_ }).Count -gt 0) { exit 0 }; Start-Sleep -Milliseconds 500 }; Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue; exit 3" >nul 2>&1
if not errorlevel 1 (
  echo [ok] app window opened.
  exit /b 0
)
echo [^!] App mode did not open a window; using the default browser instead.
echo [^!] App mode failed; opening the default browser instead.

:open_default
echo [^>] Opening %URL% ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process $env:ARTEX_URL" >nul 2>&1
exit /b 0

rem ===========================================================================
rem  helpers
rem ===========================================================================

rem Silent health probe. errorlevel 0 = healthy.
:probe_health
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-WebRequest $env:ARTEX_HEALTH -UseBasicParsing -TimeoutSec 3; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>&1
exit /b !ERRORLEVEL!

rem Waits up to %~1 seconds for health. errorlevel 1 on timeout.
:wait_health
set /a wt=0
:wait_health_loop
call :probe_health
if not errorlevel 1 (
  echo [ok] health check passed.
  exit /b 0
)
set /a wt+=2
if !wt! geq %~1 exit /b 1
ping -n 3 127.0.0.1 >nul 2>&1
goto wait_health_loop

rem errorlevel 0 when PostgreSQL accepts connections.
:pg_up
"%PGBIN%\pg_isready.exe" -h 127.0.0.1 -p 5432 >nul 2>&1
exit /b !ERRORLEVEL!

rem Sets ARTPID to the artex.exe owned by THIS deployment, else leaves it empty.
:find_pid
set "ARTPID="
set "PS1=%TEMP%\artex_open_pid.ps1"
> "%PS1%" echo $exe = Join-Path $env:ARTEX_ROOT 'artex.exe'
>> "%PS1%" echo Get-Process artex -ErrorAction SilentlyContinue ^| Where-Object { $_.Path -eq $exe } ^| Select-Object -First 1 -ExpandProperty Id
for /f "usebackq delims=" %%P in (`powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1%" 2^>nul`) do set "ARTPID=%%P"
del "%PS1%" >nul 2>&1
exit /b 0

rem Prints the tail of the server error log.
:err_tail
echo     ---- last 15 lines of the server error log ----
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path (Join-Path $env:ARTEX_ROOT 'runlogs\artex.err.log')) { Get-Content (Join-Path $env:ARTEX_ROOT 'runlogs\artex.err.log') -Tail 15 }"
echo     -----------------------------------------------
exit /b 0

rem A supervisor (start-artex.cmd) that is mid-backoff sleeps 6s between
rem attempts and can wait up to 2 minutes for PostgreSQL, so "task Running" does
rem not mean the server is coming up now. Nudging means: drop artex.exe if one is
rem half-dead on the port, then make sure SOME supervisor is running -- the live
rem loop, or the same script started here in the background. A second artex.exe
rem that loses the race simply fails to bind the port and exits, which is harmless.
:kick_supervisor
call :find_pid
if defined ARTPID (
  taskkill /PID !ARTPID! /T /F >nul 2>&1
  ping -n 2 127.0.0.1 >nul 2>&1
)
set "SUP="
set "PS3=%TEMP%\artex_open_sup.ps1"
> "%PS3%" echo $h = Get-CimInstance Win32_Process -Filter "Name='cmd.exe'" -ErrorAction SilentlyContinue
>> "%PS3%" echo $h = $h ^| Where-Object { $_.CommandLine -and $_.CommandLine.Contains('start-artex.cmd') }
>> "%PS3%" echo if ($h) { '1' }
for /f "usebackq delims=" %%S in (`powershell -NoProfile -ExecutionPolicy Bypass -File "%PS3%" 2^>nul`) do set "SUP=%%S"
del "%PS3%" >nul 2>&1
if defined SUP (
  echo [i] supervisor loop is live; nudged it to retry now.
  exit /b 0
)
rem Nothing of ours is supervising: the task shell may just be starting, so
rem give the loop a moment before opening a second one.
ping -n 4 127.0.0.1 >nul 2>&1
if defined ARTPID exit /b 0
echo [^>] Task is Running but no supervisor holds it; starting one in the background.
start "ARTEX-supervisor" /MIN cmd /c ""%ROOT%\start-artex.cmd" >nul 2>&1"
ping -n 4 127.0.0.1 >nul 2>&1
exit /b 0

rem Starts artex.exe directly, detached, with this deployment's config.
rem /D sets the CWD because config.json is resolved against it; the DSN is passed
rem the same way the scheduled supervisor does so both paths behave identically.
:launch_direct
start "ARTEX" /B /D "%ROOT%" "%EXE%" -addr 127.0.0.1:8787 -proxy 127.0.0.1:8788 -data "%DATADIR%" >> "%LOGDIR%\artex.out.log" 2>> "%LOGDIR%\artex.err.log"
exit /b 0

rem Double-clicked from Explorer: keep the window open so the error can be read.
:hold_window
echo %cmdcmdline% | findstr /I /C:"%~nx0" >nul && (
  echo.
  pause
)
exit /b 0
