# Credits & asset provenance

| Asset | Origin | License |
| --- | --- | --- |
| `docs/hero.gif` | `ascii_video.py` rendering of the procedurally generated clips from `scripts/make_demo_clips.py` (sphere, plasma, waves) | CC0 (own work) |
| `docs/scenes.png` | frames recorded from the project's own scenes with `butterfly.py` / `flower.py` / `hand.py --record` | same as the project code |
| `docs/screenshots/*.png` | screenshots of the GUI converting the procedural clips above | same as the project code |
| `docs/ascii_gui.ico`, `asciigui/icon.png` | app icon drawn for this project | same as the project code |
| `creation_ref.png` | reference image used by `hand.py` | provided with the original project; provenance to be confirmed by the author |

No third-party video or audio is included in this repository.

## Libraries (installed from PyPI, not vendored)

pygame / pygame-ce (LGPL-2.1), PySide6-Essentials / Qt for Python (LGPL-3.0), NumPy (BSD-3-Clause), Pillow (MIT-CMU / HPND),
imageio-ffmpeg (BSD-2-Clause; downloads/ships an ffmpeg binary, GPL/LGPL depending on build). PyInstaller (GPL-2.0 with
bootloader exception) is used only for the optional `build.bat`.

## Project license

The project itself has **no license yet** (TBD) -- the author still has to choose one.
