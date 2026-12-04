@echo off
REM ===========================================================
REM  Jljw Account Manager - launcher
REM  NOTE: keep this file ASCII-only. cmd.exe reads .cmd as the
REM  OEM codepage (GBK on zh-CN); UTF-8 Chinese text corrupts
REM  parsing and the window closes silently.
REM ===========================================================
setlocal enabledelayedexpansion

set "APPDIR=%~dp0"
set "SYSPY=C:\Users\Administrator\AppData\Local\Programs\Python\Python313\python.exe"

cd /d "%APPDIR%"

echo ===========================================================
echo   Jljw Account Manager
echo ===========================================================
echo.

if not exist "%SYSPY%" (
    echo [ERROR] Python not found: %SYSPY%
    echo.
    echo Tried the system Python because tkinter is required.
    echo Install Python 3.11+ with tcl/tk, or edit SYSPY in this file.
    echo.
    pause
    exit /b 1
)

REM Clear proxies so localhost calls are not intercepted
set "HTTP_PROXY="
set "HTTPS_PROXY="
set "http_proxy="
set "https_proxy="
set "ALL_PROXY="
set "all_proxy="

REM Verify dependencies before starting the GUI
"%SYSPY%" -c "import tkinter, requests, cv2, numpy" 2>nul
if errorlevel 1 (
    echo [ERROR] Missing dependency. Run:
    echo         "%SYSPY%" -m pip install requests opencv-python numpy pillow
    echo.
    pause
    exit /b 1
)

echo Starting GUI...
echo.
"%SYSPY%" "%APPDIR%app.py"
set "RC=%ERRORLEVEL%"

if not "%RC%"=="0" (
    echo.
    echo [ERROR] App exited with code %RC%
    echo See the traceback above.
    echo.
    pause
)

endlocal
