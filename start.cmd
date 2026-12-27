@echo off
setlocal
cd /d "%~dp0"
set "PORT=%~1"
if "%PORT%"=="" set "PORT=8787"

if defined ADLOOM_PYTHON (
  "%ADLOOM_PYTHON%" server.py --port %PORT% --open
  goto :done
)

where py >nul 2>nul
if not errorlevel 1 (
  py -3 server.py --port %PORT% --open
  goto :done
)

where python >nul 2>nul
if not errorlevel 1 (
  python server.py --port %PORT% --open
  goto :done
)

echo [AdLoom] Python 3.10+ was not found.
echo          Install Python and make sure "python" or "py" is on PATH,
echo          then run: python server.py --port 8787
echo          Or set ADLOOM_PYTHON to a Python executable before calling start.cmd.
exit /b 1

:done
endlocal

