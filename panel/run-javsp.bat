@echo off
setlocal
for %%I in ("%~dp0..") do set "REPO=%%~fI"
cd /d "%REPO%"
set "PY=%REPO%\.venv\Scripts\python.exe"
if not exist "%PY%" (
  where python >nul 2>nul
  if errorlevel 1 (
    echo [ERROR] Python not found: expected "%PY%" or python on PATH.
    echo         Create .venv in the repo root and install dependencies first.
    pause
    exit /b 1
  )
  set "PY=python"
)
echo === JavSP ===
echo repo: %REPO%
echo python: %PY%
"%PY%" -m javsp %*
echo.
echo [JavSP exited with code %errorlevel%]
pause
