@echo off
rem Regenerates hashed lock files (requirements-*.txt) from the *.in sources.
rem Optional args are passed through, e.g.  lock.bat --upgrade
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
    echo Python launcher "py" was not found. Install Python 3.9+ or run: python scripts\lock.py
    goto failed
)
py -3 scripts\lock.py %*
if errorlevel 1 goto failed
if not defined NOPAUSE pause
exit /b 0

:failed
echo.
echo Lock regeneration failed - see the error above.
if not defined NOPAUSE pause
exit /b 1
