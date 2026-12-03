@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run install.bat first.
    pause
    exit /b 1
)
choice /c 123 /n /m "Pick an animation [1 = butterfly, 2 = flower, 3 = hand]: "
set "S=butterfly"
if errorlevel 2 set "S=flower"
if errorlevel 3 set "S=hand"
".venv\Scripts\python.exe" %S%.py %*
if errorlevel 1 pause
