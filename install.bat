@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
set PYGAME_HIDE_SUPPORT_PROMPT=1

where py >nul 2>&1
if errorlevel 1 (
    echo Python launcher "py" was not found. Install Python 3.11 or newer from https://www.python.org/downloads/
    goto failed
)

rem Do not trust the exit code here: the new Python Install Manager's "py" can exit with 0 for
rem "py -3.13" even when 3.13 is not installed. Instead each candidate must print AVSPY followed by the major and minor version numbers
rem and that output must match the requested version exactly.
set "PY="
for %%V in (3.13 3.12 3.11) do call :detect_python %%V
if "!PY!"=="" (
    echo This project requires Python 3.11 or newer.
    echo The "py" launcher was found, but no Python 3.11, 3.12 or 3.13 is installed.
    echo Download 3.11+ from https://www.python.org/downloads/ and run this installer again.
    py -3 -c "import sys; print('  Found instead: Python '+sys.version.split()[0])" 2>nul
    goto failed
)

if exist ".venv\Scripts\python.exe" goto check_existing_venv
echo Creating virtual environment in .venv with !PY! ...
!PY! -m venv .venv
if errorlevel 1 goto failed
if not exist ".venv\Scripts\python.exe" goto venv_not_created
goto venv_ready

:check_existing_venv
rem An existing .venv can be broken, e.g. left over from a Python that is no longer installed.
rem Run the probe with delayed expansion disabled, so an exclamation mark in the %TEMP% path is kept as-is.
rem -S skips site/sitecustomize, so startup hooks cannot print before the marker.
setlocal DisableDelayedExpansion
set "VENV_FILE=%TEMP%\ascii-video-studio-venv-%RANDOM%%RANDOM%.txt"
set "VENV_OK="
".venv\Scripts\python.exe" -S -c "import sys; print(chr(65) + chr(86) + chr(83) + chr(80) + chr(89) + chr(79) + chr(75))" >"%VENV_FILE%" 2>nul
if exist "%VENV_FILE%" for /f "usebackq delims=" %%O in ("%VENV_FILE%") do if /i "%%O"=="AVSPYOK" set "VENV_OK=1"
if exist "%VENV_FILE%" del "%VENV_FILE%" >nul 2>&1
rem %VENV_OK% is expanded while this line is parsed, before endlocal discards it.
endlocal & if "%VENV_OK%"=="1" goto venv_ready
echo The existing virtual environment in .venv is broken: .venv\Scripts\python.exe does not run.
echo Delete the .venv folder and run install.bat again.
goto failed

:venv_not_created
echo.
echo The selected Python (!PY!) could not create a virtual environment: .venv\Scripts\python.exe is missing.
echo Install Python 3.11 or newer from https://www.python.org/downloads/ or run: py install 3.13
echo Then delete the .venv folder if it exists and run install.bat again.
goto failed

:venv_ready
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

rem %1 = candidate version, e.g. 3.13. Sets PY=py -%1 only if that interpreter really runs
rem and reports exactly that version. The output is captured through a temp file, so this does
rem not depend on the exit code.
:detect_python
if defined PY exit /b 0
rem Run the probe with delayed expansion disabled, so an exclamation mark in the %TEMP% path is kept as-is.
rem -S skips site/sitecustomize, so startup hooks cannot print before the marker.
setlocal DisableDelayedExpansion
set "PYVER_FILE=%TEMP%\ascii-video-studio-pyver-%RANDOM%%RANDOM%.txt"
set "PYVER_MATCH="
py -%1 -S -c "import sys; print(chr(65) + chr(86) + chr(83) + chr(80) + chr(89) + str(sys.version_info[0]) + chr(46) + str(sys.version_info[1]))" >"%PYVER_FILE%" 2>nul
if exist "%PYVER_FILE%" for /f "usebackq delims=" %%O in ("%PYVER_FILE%") do if /i "%%O"=="AVSPY%1" set "PYVER_MATCH=1"
if exist "%PYVER_FILE%" del "%PYVER_FILE%" >nul 2>&1
rem %PYVER_MATCH% is expanded while this line is parsed, before endlocal discards it.
endlocal & if "%PYVER_MATCH%"=="1" set "PY=py -%1"
exit /b 0
