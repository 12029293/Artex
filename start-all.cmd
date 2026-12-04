@echo off
rem ARTEX launcher.
rem   1) make sure PostgreSQL is up (in its own HIDDEN console, see below)
rem   2) open the Web UI in the browser once 8787 listens
rem   3) run artex.exe in this window (Ctrl-C stops the server only)
rem Use stop-all.cmd to stop the server and PostgreSQL.
setlocal
cd /d D:\Artex

set "PGBIN=D:\Artex\pg\pgsql\bin"
set "PGDATA=D:\Artex\pg\cluster"
set "PGLOG=D:\Artex\pg\pg.log"

rem ---------------------------------------------------------------------------
rem 1) PostgreSQL
rem
rem Postgres is deliberately started in a HIDDEN console via start-pg-hidden.vbs.
rem If it shares this console, Ctrl-C (or closing this window) sends a console
rem control event to the whole group and postgres dies with 0xC000013A in the
rem middle of a commit -- unclean shutdown, crash recovery on next start. That
rem happened on 2026-11-17 13:54:36. A separate console keeps it out of reach;
rem making it hidden avoids the extra ARTEX-pg taskbar button.
rem ---------------------------------------------------------------------------
"%PGBIN%\pg_isready.exe" -h 127.0.0.1 -p 5432 -q
if not errorlevel 1 goto pg_ready

echo [pg] starting PostgreSQL hidden in the background ...
"%SystemRoot%\System32\wscript.exe" //nologo "%~dp0start-pg-hidden.vbs"
set /a wt=0
:pg_wait
"%PGBIN%\pg_isready.exe" -h 127.0.0.1 -p 5432 -q
if not errorlevel 1 goto pg_ready
set /a wt+=1
if %wt% geq 30 goto pg_inline
ping -n 2 127.0.0.1 >nul 2>&1
goto pg_wait

rem Fallback: if the detached start did not take, do it inline (proven path,
rem at the cost of being killable by Ctrl-C again).
:pg_inline
echo [pg] detached start did not come up in 30s; trying inline start ...
"%PGBIN%\pg_ctl.exe" -D "%PGDATA%" -l "%PGLOG%" -w -t 60 start
if errorlevel 1 (
	echo [pg] failed to start, see %PGLOG%
	exit /b 1
)

:pg_ready
echo [pg] ok on 127.0.0.1:5432

rem ---------------------------------------------------------------------------
rem 2) Web UI: helper polls until 8787 listens, then opens the browser.
rem    Detached, so it never blocks the server log below.
rem ---------------------------------------------------------------------------
start "" /b "%~dp0open-ui.cmd"

rem ---------------------------------------------------------------------------
rem 3) Server. If it is already listening, do not start a second copy: it would
rem    fail to bind 8787 and only add noise (the helper already opened the
rem    browser above).
rem ---------------------------------------------------------------------------
netstat -ano | findstr /c:":8787" | findstr /c:"LISTENING" >nul 2>&1
if not errorlevel 1 (
	echo [artex] already running on 127.0.0.1:8787 - not starting a second copy.
	echo [artex] to stop it: stop-all.cmd
	exit /b 0
)

echo [artex] http://127.0.0.1:8787
echo [artex] stop with stop-all.cmd, not by closing this window.
artex.exe -addr 127.0.0.1:8787 %*
