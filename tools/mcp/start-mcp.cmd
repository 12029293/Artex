@echo off
REM ============================================================
REM  ARTEX MCP 连接器启动脚本
REM  用法：双击本文件，或  start-mcp.cmd [端口]
REM ============================================================
setlocal

set PORT=%~1
if "%PORT%"=="" set PORT=8790

REM 清掉可能干扰本地回环的代理
set HTTP_PROXY=
set HTTPS_PROXY=
set http_proxy=
set https_proxy=
set ALL_PROXY=
set all_proxy=

echo ============================================================
echo   ARTEX MCP Connector
echo   端口   : %PORT%
echo   端点   : http://127.0.0.1:%PORT%/mcp
echo   健康   : http://127.0.0.1:%PORT%/health
echo ============================================================
echo.

cd /d "%~dp0"
python artex_mcp_connector.py --port %PORT%

if errorlevel 1 (
    echo.
    echo [ERROR] 启动失败。检查：
    echo   1. Python 是否在 PATH 里
    echo   2. D:\Artex\jwt.key 是否存在
    echo   3. ARTEX 是否运行在 http://127.0.0.1:8787
    pause
)

endlocal
