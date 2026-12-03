@echo off
rem Regenerates hashed lock files (requirements-*.txt) from the *.in sources.
rem Optional args are passed through, e.g.  lock.bat --upgrade
setlocal EnableDelayedExpansion
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
    echo Python launcher "py" was not found. Install Python 3.11 or newer, or run: python scripts\lock.py
    goto failed
)

set "PY="
for %%V in (3.13 3.12 3.11) do (
    if "!PY!"=="" (
        py -%%V -c "import sys" >nul 2>&1
        if not errorlevel 1 set "PY=py -%%V"
    )
)
if "!PY!"=="" (
    echo This project requires Python 3.11 or newer to regenerate the lock files.
    echo Download 3.11+ from https://www.python.org/downloads/ or run: python scripts\lock.py
    goto failed
)
!PY! scripts\lock.py %*
if errorlevel 1 goto failed
if not defined NOPAUSE pause
exit /b 0

:failed
echo.
echo Lock regeneration failed - see the error above.
if not defined NOPAUSE pause
exit /b 1
