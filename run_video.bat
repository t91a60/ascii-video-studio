@echo off
rem Drag and drop one or more MP4 / GIF files onto this file: each becomes <name>_ascii.gif next to it.
rem From a console: run_video.bat clip.mp4 [options]   (see: run_video.bat --help)
setlocal
set PYGAME_HIDE_SUPPORT_PROMPT=1
set "HERE=%~dp0"
if not exist "%HERE%.venv\Scripts\python.exe" (
    echo Run install.bat first.
    pause
    exit /b 1
)
if "%~1"=="" (
    echo Drag and drop an MP4 or GIF file onto run_video.bat.
    echo Or from a console:  run_video.bat clip.mp4 --preview --columns 160 --mp4
    echo.
    "%HERE%.venv\Scripts\python.exe" "%HERE%ascii_video.py" --help
    pause
    exit /b 1
)
"%HERE%.venv\Scripts\python.exe" "%HERE%ascii_video.py" %*
if errorlevel 1 (
    echo.
    echo Conversion failed - see the message above.
    pause
    exit /b 1
)
echo.
echo Done.
pause
