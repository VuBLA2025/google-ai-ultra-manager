@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
chcp 65001 >nul
cd /d "%~dp0"
title Google AI Ultra Manager - Setup

set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" goto check_deps

set "BASE_PY="
for %%C in ("py -3.14" "py -3.13" "py -3" "python") do (
  if not defined BASE_PY (
    %%~C -c "import sys, tkinter; assert sys.version_info >= (3, 9)" >nul 2>&1
    if not errorlevel 1 set "BASE_PY=%%~C"
  )
)

if not defined BASE_PY (
  echo [ERROR] Can Python 3.9+ co san Tkinter.
  goto failed
)

echo Dang tao .venv bang %BASE_PY%...
%BASE_PY% -m venv ".venv"
if errorlevel 1 goto failed

:check_deps
"%PY%" -c "import sys, tkinter; assert sys.version_info >= (3, 9)" >nul 2>&1
if errorlevel 1 (
  echo [ERROR] .venv khong hop le hoac thieu Tkinter. Xoa thu muc .venv roi chay lai setup.bat.
  goto failed
)

"%PY%" -c "import frida; assert frida.__version__ == '16.5.9'" >nul 2>&1
if errorlevel 1 (
  echo Dang cai dat frida==16.5.9...
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 goto failed
)

"%PY%" -c "import frida; print('[OK] Frida', frida.__version__)"
if errorlevel 1 goto failed

if not exist "_plan_a_lib\modules\module_910.apk" (
  echo [ERROR] Thieu _plan_a_lib\modules\module_910.apk
  goto failed
)

"%PY%" -c "import ultra_core; assert ultra_core.has_working_adb(), 'ADB khong hoat dong'; print('[OK] ADB:', ultra_core.adb_path())"
if errorlevel 1 goto failed

echo.
echo [OK] Cai dat hoan tat. Hay mo gia lap va chay start_ultra_gui.bat.
pause
exit /b 0

:failed
echo.
echo [ERROR] Cai dat that bai. Kiem tra thong bao loi ben tren.
pause
exit /b 1
