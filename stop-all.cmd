@echo off
rem Stop ARTEX and PostgreSQL.
taskkill /IM artex.exe /F >nul 2>&1
"D:\Artex\pg\pgsql\bin\pg_ctl.exe" -D "D:\Artex\pg\cluster" -w -m fast stop
echo done.
