@echo off
cd /d D:/Artex
:loop
D:/Artex/artex.exe.new -addr 127.0.0.1:8803 >> D:/Artex/runlogs/service.out.log 2>> D:/Artex/runlogs/service.err.log
timeout /t 5 /nobreak >nul
goto loop
