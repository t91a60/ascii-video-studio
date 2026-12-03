"""ASCII Video Studio - drag & drop desktop app for ascii_video.py.

    python ascii_gui.py                 -> open the window
    python ascii_gui.py clip.mp4 a.gif  -> open with these files queued
    python ascii_gui.py --selftest      -> off-screen end-to-end check (used by install.bat and CI)

Needs PySide6 (installed by install.bat). Settings, presets and the log live in the user config folder
(Windows: %LOCALAPPDATA%\\ascii\\ascii-video-studio).
"""

from __future__ import annotations

import sys

try:
    from asciigui.app import main
except ImportError as e:  # PySide6 missing: say so instead of a traceback
    if "PySide6" not in str(e) and "shiboken" not in str(e):
        raise
    sys.exit(f"ascii_gui.py needs PySide6: run install.bat, or  python -m pip install -r requirements.txt  ({e})")

if __name__ == "__main__":
    sys.exit(main())
