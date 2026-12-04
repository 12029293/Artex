@echo off
rem Helper: wait until ARTEX listens on 127.0.0.1:8787, then open the Web UI.
rem Started hidden-ish (/b) by start-all.cmd, so it must never print to the console.
rem Pure batch on purpose: no PowerShell (execution policy / CJK path mangling),
rem no external tools (curl is not guaranteed on Windows).
setlocal
set "URL=http://127.0.0.1:8787"

rem Up to ~90 tries x 1s. goto leaves the for loop immediately.
for /l %%i in (1,1,90) do (
	netstat -ano | findstr /c:":8787" | findstr /c:"LISTENING" >nul 2>&1 && goto :open
	ping -n 2 127.0.0.1 >nul 2>&1
)
rem Never came up: stay silent, the console already shows the server log.
exit /b 1

:open
start "" "%URL%"
exit /b 0
