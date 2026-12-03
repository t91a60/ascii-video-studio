@echo off
rem Builds standalone .exe files into dist\ (optional; needs install.bat to have run first).
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run install.bat first.
    goto failed
)
set "VPY=.venv\Scripts\python.exe"

"%VPY%" -m pip install --require-hashes --only-binary=:all: -r requirements-build.txt
if errorlevel 1 goto failed

for %%s in (butterfly flower) do (
    "%VPY%" -m PyInstaller --noconfirm --clean --onefile --windowed --name %%s %%s.py
    if errorlevel 1 goto failed
)
rem hand.py also needs its reference picture bundled next to the code
"%VPY%" -m PyInstaller --noconfirm --clean --onefile --windowed --name hand --add-data "creation_ref.png;." hand.py
if errorlevel 1 goto failed

rem ascii_video is a console tool; it needs the ffmpeg binary that ships inside imageio-ffmpeg
"%VPY%" -m PyInstaller --noconfirm --clean --onefile --console --name ascii_video --collect-all imageio_ffmpeg ascii_video.py
if errorlevel 1 goto failed

rem ascii_gui is the desktop app: windowed (no console), with its icon and the ffmpeg binary.
rem --onedir (a folder) because Qt is large: it starts much faster than a self-extracting --onefile.
"%VPY%" -m PyInstaller --noconfirm --clean --onedir --windowed --name ascii_gui --icon docs\ascii_gui.ico ^
    --add-data "asciigui\icon.png;asciigui" --collect-all imageio_ffmpeg ascii_gui.py
if errorlevel 1 goto failed
rem ascii_gui.exe is a GUI-subsystem program: cmd does not wait for it (and errorlevel would stay 0) unless it is
rem started with "start /wait", so the self-test result is only checked correctly this way.
start "" /wait "dist\ascii_gui\ascii_gui.exe" --selftest
if errorlevel 1 goto failed

echo.
echo Done. The executables are in the dist folder (the desktop app is dist\ascii_gui\ascii_gui.exe).
echo Note: use "python script.py --record" (not the exe) when you want console output while recording.
if not defined NOPAUSE pause
exit /b 0

:failed
echo.
echo Build failed - see the error above.
if not defined NOPAUSE pause
exit /b 1
