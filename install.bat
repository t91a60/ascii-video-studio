@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
set PYGAME_HIDE_SUPPORT_PROMPT=1

where py >nul 2>&1
if errorlevel 1 (
    echo Python launcher "py" was not found. Install Python 3.11 or newer from https://www.python.org/downloads/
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
    echo This project requires Python 3.11 or newer.
    echo The "py" launcher was found, but no Python 3.11, 3.12 or 3.13 is installed.
    echo Download 3.11+ from https://www.python.org/downloads/ and run this installer again.
    py -3 -c "import sys; print('  Found instead: Python '+sys.version.split()[0])" 2>nul
    goto failed
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment in .venv with !PY! ...
    !PY! -m venv .venv
    if errorlevel 1 goto failed
)
set "VPY=.venv\Scripts\python.exe"

echo.
echo Upgrading pip from the hashed lock ...
"%VPY%" -m pip install --require-hashes --upgrade -r requirements-pip.txt
if errorlevel 1 goto failed

echo.
echo Installing numpy, pygame, Pillow, imageio-ffmpeg and PySide6 from the hashed lock ...
"%VPY%" -m pip install --require-hashes --only-binary=:all: -r requirements.txt
if errorlevel 1 (
    echo.
    echo pygame has no prebuilt wheel for this Python yet - trying pygame-ce instead ...
    "%VPY%" -m pip install --require-hashes --only-binary=:all: -r requirements-ce.txt
    if errorlevel 1 goto failed
)

echo.
echo Verifying every script with an off-screen self-test ...
for %%s in (butterfly flower hand ascii_video) do (
    "%VPY%" %%s.py --selftest
    if errorlevel 1 goto failed
)
"%VPY%" ascii_gui.py --selftest
if errorlevel 1 goto failed

echo.
echo All good. Start an animation with run.bat, or directly:
echo     .venv\Scripts\python.exe butterfly.py
echo     .venv\Scripts\python.exe flower.py
echo     .venv\Scripts\python.exe hand.py
echo Convert a video or GIF to ASCII art:
echo     run_gui.bat     - the desktop app (drag and drop, live preview, presets, batch export)
echo     run_video.bat   - drag and drop files onto it for a quick conversion with default settings
if not defined NOPAUSE pause
exit /b 0

:failed
echo.
echo Setup failed - see the error above.
if not defined NOPAUSE pause
exit /b 1
