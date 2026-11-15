@echo off
rem Launches ARTEX (:8787 app, :8788 traffic proxy) against the bundled PostgreSQL.
rem PowerShell launchers do not execute from this host's task scheduler, so the
rem supervisor is a batch loop: exit 75 = self-update restart, 0 = deliberate stop.
setlocal enabledelayedexpansion
chcp 65001 >nul
set ROOT=%~dp0
set ROOT=%ROOT:~0,-1%
set LOGDIR=%ROOT%\runlogs
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
if not exist "%ROOT%\data" mkdir "%ROOT%\data"

set "ARTEX_CONFIG=%ROOT%\config.json"
set "ARTEX_PG_DSN=postgres://artex:artex_local_2026@127.0.0.1:5432/artex?sslmode=disable"

rem Wait for the database: up to 60 x 2s.
set /a tries=0
:waitpg
"%ROOT%\pg\pgsql\bin\pg_isready.exe" -h 127.0.0.1 -p 5432 >nul 2>&1
if not errorlevel 1 goto pgok
set /a tries+=1
if !tries! geq 60 goto pgtimeout
ping -n 3 127.0.0.1 >nul 2>&1
goto waitpg
:pgtimeout
echo [%DATE% %TIME%] database not reachable, starting anyway>> "%LOGDIR%\artex.log"
goto run
:pgok
echo [%DATE% %TIME%] database ready>> "%LOGDIR%\artex.log"

:run
echo [%DATE% %TIME%] starting artex>> "%LOGDIR%\artex.log"
"%ROOT%\artex.exe" -addr 127.0.0.1:8787 -proxy 127.0.0.1:8788 -data "%ROOT%\data" >> "%LOGDIR%\artex.out.log" 2>> "%LOGDIR%\artex.err.log"
set "CODE=!ERRORLEVEL!"
echo [%DATE% %TIME%] artex exited code=!CODE!>> "%LOGDIR%\artex.log"
if "!CODE!"=="0" goto :eof
if "!CODE!"=="75" ( ping -n 2 127.0.0.1 >nul & goto run )
ping -n 6 127.0.0.1 >nul
goto run
