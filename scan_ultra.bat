@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
chcp 65001 >nul
cd /d "%~dp0"
title Google AI Ultra - Scan CLI

set "PY="
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" -c "import sys, frida; assert sys.version_info >= (3, 9)" >nul 2>&1
  if not errorlevel 1 set "PY=%~dp0.venv\Scripts\python.exe"
)

if not defined PY (
  for %%C in ("py -3" "py -3.14" "py -3.13" "python") do (
    if not defined PY (
      %%~C -c "import sys, frida; assert sys.version_info >= (3, 9)" >nul 2>&1
      if not errorlevel 1 set "PY=%%~C"
    )
  )
)

if not defined PY (
  echo [ERROR] Khong tim thay Python co san Frida. Hay chay setup.bat truoc.
  pause
  exit /b 1
)

%PY% "ultra_core.py" --scan %*
echo.
pause
