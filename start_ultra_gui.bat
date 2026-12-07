@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
chcp 65001 >nul
cd /d "%~dp0"
title Google AI Ultra Manager

set "PY="
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" -c "import sys, frida, tkinter; assert sys.version_info >= (3, 9)" >nul 2>&1
  if not errorlevel 1 set "PY=%~dp0.venv\Scripts\python.exe"
)

if not defined PY (
  for %%C in ("py -3" "py -3.14" "py -3.13" "python") do (
    if not defined PY (
      %%~C -c "import sys, frida, tkinter; assert sys.version_info >= (3, 9)" >nul 2>&1
      if not errorlevel 1 set "PY=%%~C"
    )
  )
)

if not defined PY (
  echo [ERROR] Khong tim thay moi truong Python 3.9+ co san Frida va Tkinter.
  echo Hay chay setup.bat truoc.
  pause
  exit /b 1
)

echo ============================================================
echo   Google AI Ultra Manager
echo ============================================================
echo Dang mo giao dien quan ly...
echo.
%PY% "ultra_manager.py"
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" (
  echo.
  echo [!] Ung dung thoat voi ma loi %RESULT%.
  pause
)
exit /b %RESULT%
