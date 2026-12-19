@echo off
rem ===========================================================================
rem  Launch metatube-server for JavSP (optional metadata source).
rem  JavSP silently skips this source when the server is not running.
rem
rem  Keep this file ASCII-only. The console here uses codepage 936 (GBK), and
rem  UTF-8 Chinese text in a .bat makes cmd split lines at stray bytes, which
rem  prints bogus "'xxx' is not recognized" errors and can corrupt IF blocks.
rem
rem  Port detection uses netstat on purpose: Get-NetTCPConnection goes through
rem  CIM/WMI, and when security software blocks that it silently returns "no
rem  listener" instead of an error. netstat cannot lie that way.
rem  A listening socket is recognised by its foreign address 0.0.0.0:0, which
rem  is locale independent (the state column text is not), and token 5 of such
rem  a line is the owning PID.
rem ===========================================================================
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title metatube-server 127.0.0.1:8080

set "EXE=metatube-server.exe"
set "BIND=127.0.0.1"
set "PORT=8080"
set "DSN=metatube.db"
set "PROXY=http://127.0.0.1:7897"
set "PROXYPORT=7897"

if not exist "%EXE%" goto :no_exe

rem ---- 1. is anything listening on the port already? ------------------------
set "PIDON="
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /c:":%PORT% " ^| findstr /c:"0.0.0.0:0"') do set "PIDON=%%P"
if defined PIDON goto :port_busy

rem ---- 2. optional Clash proxy ---------------------------------------------
set "CLASH="
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /c:":%PROXYPORT% " ^| findstr /c:"0.0.0.0:0"') do set "CLASH=%%P"
if not defined CLASH goto :no_proxy

set "HTTP_PROXY=%PROXY%"
set "HTTPS_PROXY=%PROXY%"
echo Proxy: %PROXY% ^(Clash detected, PID !CLASH!^)
goto :launch

:no_proxy
echo [WARN] Nothing is listening on 127.0.0.1:%PROXYPORT% - starting WITHOUT HTTP_PROXY.
echo        Overseas providers may time out; start Clash first if you need them.
goto :launch

rem ---- 3. start ------------------------------------------------------------
:launch
echo.
echo Starting metatube-server on %BIND%:%PORT% ...
echo Keep this window open - closing it stops the server. Ctrl+C also stops it.
echo API check: http://%BIND%:%PORT%/v1/providers
echo.
"%EXE%" -bind %BIND% -port %PORT% -dsn %DSN%
set "CODE=!errorlevel!"
if not defined CODE set "CODE=1"
echo.
echo [metatube-server exited, code !CODE!]
if not "!CODE!"=="0" echo Hints: port %PORT% may be busy, or %DSN% is locked by another instance.
pause
exit /b !CODE!

rem ---- port already in use -------------------------------------------------
:port_busy
rem  Something holds the port. Is it metatube-server? Ask its own API.
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -Uri 'http://%BIND%:%PORT%/v1/providers' -UseBasicParsing -TimeoutSec 5; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>&1
if errorlevel 1 goto :port_foreign

echo metatube-server is ALREADY running on %BIND%:%PORT% ^(PID !PIDON!^).
echo Nothing to do.
pause
exit /b 0

:port_foreign
echo [ERROR] Port %PORT% is held by another program ^(PID !PIDON!^), not metatube-server.
echo         Close that program, or run metatube-server on a free port instead:
echo             %EXE% -bind %BIND% -port 8090 -dsn %DSN%
echo         ...then set crawler.metatube.server in config.yml to the same port.
pause
exit /b 1

rem ---- missing exe ---------------------------------------------------------
:no_exe
echo [ERROR] %EXE% not found in:
echo         %~dp0
echo         Get it from the metatube-sdk-go releases page and put it in that folder.
pause
exit /b 1
