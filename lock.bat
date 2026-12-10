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

rem Do not trust the exit code here: the new Python Install Manager's "py" can exit with 0 for
rem "py -3.13" even when 3.13 is not installed. Instead each candidate must print AVSPY followed by the major and minor version numbers
rem and that output must match the requested version exactly.
set "PY="
for %%V in (3.13 3.12 3.11) do call :detect_python %%V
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
