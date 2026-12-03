@echo off
rem Starts ASCII Video Studio, the desktop app (ascii_gui.py). Files dropped onto this .bat are added to its queue.
setlocal
set PYGAME_HIDE_SUPPORT_PROMPT=1
set "HERE=%~dp0"
if not exist "%HERE%.venv\Scripts\pythonw.exe" (
    echo Run install.bat first.
    pause
    exit /b 1
)
rem Check the GUI toolkit with the console Python first, so a broken install shows a readable message here.
"%HERE%.venv\Scripts\python.exe" -c "import PySide6.QtWidgets" >nul 2>&1
if errorlevel 1 (
    echo PySide6 is missing or broken in .venv - run install.bat again.
    "%HERE%.venv\Scripts\python.exe" -c "import PySide6.QtWidgets"
    pause
    exit /b 1
)
rem pythonw = no console window; errors are shown as dialogs and written to the log (Help > Show log file).
start "" "%HERE%.venv\Scripts\pythonw.exe" "%HERE%ascii_gui.py" %*
