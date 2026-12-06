@echo off
chcp 65001 >nul
setlocal EnableExtensions
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "APP_DIR=%ROOT%\app"
set "VENV_PY=%APP_DIR%\.venv\Scripts\python.exe"
set "PYTHONDONTWRITEBYTECODE=1"

if exist "%VENV_PY%" (
  set "PYTHONPATH=%APP_DIR%\src"
  "%VENV_PY%" -c "import fastapi, uvicorn, httpx, pydantic, markdown_it, yaml, filelock, bs4, protego" >nul 2>&1
  if not errorlevel 1 (
    "%VENV_PY%" -m getinfo.workbench.demo_launcher %*
    goto :done
  )
)

set "SYS_PY="
where py >nul 2>&1 && (
  py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1 && set "SYS_PY=py -3"
)
if not defined SYS_PY (
  where python >nul 2>&1 && (
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1 && set "SYS_PY=python"
  )
)
if not defined SYS_PY (
  echo [Orbisarium] 未检测到 Python 3.11+。请先从 https://www.python.org/ 安装 Python 3.12 并勾选 Add Python to PATH。
  pause
  exit /b 1
)

echo [Orbisarium] 首次启动，正在创建本地虚拟环境并安装轻量依赖（约 15-30 秒）...
%SYS_PY% -m venv "%APP_DIR%\.venv"
if errorlevel 1 goto :fail
"%VENV_PY%" -m pip install -e "%APP_DIR%"
if errorlevel 1 goto :fail
set "PYTHONPATH=%APP_DIR%\src"
"%VENV_PY%" -m getinfo.workbench.demo_launcher %*

:done
if errorlevel 1 goto :fail
exit /b 0

:fail
echo.
echo [Orbisarium] 启动遇到问题，请检查上方提示信息。
pause
exit /b 1
