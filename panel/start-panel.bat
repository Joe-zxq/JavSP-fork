@echo off
setlocal
cd /d "%~dp0"
for %%I in ("%~dp0..") do set "REPO=%%~fI"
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
echo === JavSP panel ===
echo repo: %REPO%
echo python: %PY%
echo Close this window to stop the panel.
echo.
"%PY%" "%~dp0panel.py" %*
echo.
echo [panel exited with code %errorlevel%]
pause
