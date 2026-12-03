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

The project is licensed under the [GNU General Public License v3.0 or later](../LICENSE)
([SPDX: GPL-3.0-or-later](https://spdx.org/licenses/GPL-3.0-or-later.html)).

The third-party libraries listed above keep their own licenses. They are compatible with GPL-3.0-or-later as used
here: LGPL libraries may be linked, BSD/MIT/HPND components may be used, and a GPL or LGPL build of ffmpeg shipped
by imageio-ffmpeg is compatible. Redistributors of a built app must also follow those licenses (in particular the
Qt / PySide6 LGPL terms). PyInstaller is used only for the optional Windows build (`build.bat` / the release workflow).
