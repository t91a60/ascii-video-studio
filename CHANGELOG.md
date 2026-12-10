# Changelog

All notable changes to this project are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- `install.bat` and `lock.bat` no longer pick a Python version that is not installed. The new Python Install
  Manager's `py` launcher can exit with code 0 for `py -3.13` even when 3.13 is missing (`[ERROR] No runtime installed that matches 3.13`), and `-m venv` could then exit with 0 without creating `.venv`, so pip failed
  with "The system cannot find the path specified". Each candidate (3.13, 3.12, 3.11) is now accepted only if it
  prints its own version. `install.bat` also stops with a clear message if the virtual environment was not
  created, or if an existing `.venv\Scripts\python.exe` does not run.
- `install.bat` and `lock.bat`: the Python probes now run with `-S` and accept the marker on any output line, so a
  `sitecustomize.py` that prints at startup no longer makes a working Python look missing or broken. The probe
  output is captured with delayed expansion disabled, so a `!` in the `%TEMP%` path no longer breaks detection.

## [1.0.2] - 2026-12-03

### Added
- Optional Authenticode signing of the Windows release zip through SignPath Foundation (`release` workflow, artifact
  configuration in `.signpath/artifact-configuration.xml`). Until the SignPath secret and variables are set, the
  workflow still publishes an unsigned build. See the README [Code signing policy](README.md#code-signing-policy).

### Changed
- Minimum Python is now **3.11** (CI: 3.11 / 3.12 / 3.13 on Ubuntu 24.04 and Windows). Pillow is locked at 13.x,
  which fixes the Dependabot alerts that fired on the old 3.9/3.10 lock forks (11.3 / 12.3).
- pip is allowed up to 26.x now that Python 3.9 is no longer supported.

### Fixed
- The GUI `--selftest` no longer leaves a temporary config directory behind in the system temp folder.
- `Mp4Writer` now deletes its temporary file if FFmpeg fails to start, and the GUI theme icon write cleans up
  a partial temp file on error.

### Removed
- Runtime warning and GUI status when Pillow was older than 13 (that path existed only for Python 3.9/3.10).

## [1.0.1] - 2026-12-03

### Added
- `LICENSE`: the project is now licensed under **GPL-3.0-or-later** (README badge and section, `docs/CREDITS.md`,
  `pyproject.toml` metadata).
- Repository health files: `SECURITY.md` (private vulnerability reporting), `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`
  (Contributor Covenant 2.1), issue forms, pull request template, `CODEOWNERS`, `.github/release.yml` (release-note categories).
- `.coderabbit.yaml` for AI code review (CodeRabbit), plus `.markdownlint.yaml` and `.yamllint.yaml`.
- `CHANGELOG.md`.

### Fixed
- `build.bat` now waits for `ascii_gui.exe --selftest` (`start /wait`), so a failing self-test stops the build instead
  of being silently ignored.
- The About dialog (and the Qt application version) showed an internal `3.0.0`; it now shows the real release version.
- A test used `*` in a folder name, which is illegal on Windows (CI now passes on Windows).
- CI: LF checkout on Windows so `ruff format --check` passes; Linux jobs pinned to `ubuntu-24.04` (Python 3.9 is not
  available on newer images).

### Changed
- `.bat` files are stored with CRLF line endings in the repository (`.gitattributes`), so "Download ZIP" works on Windows.
- Project metadata in `pyproject.toml` (`[project]` table, version, license).
- The v1.0.0 release notes were corrected: they claimed there was no license.

## [1.0.0] - 2026-12-03

First public release.

### Added
- **ASCII Video Studio** desktop app (PySide6): drag & drop queue, live preview (ASCII / original / side-by-side / wipe),
  8 built-in presets with a gallery, custom presets (JSON import/export), GIF / MP4 / PNG export with size estimates.
- `ascii_video.py` CLI and importable pipeline (`Settings` → `plan_conversion` → `export`); `run_video.bat` drag & drop.
- Three 3D ASCII scenes: butterfly, flower, hands.
- Input validation and limits, ffmpeg locked to a forced demuxer and `file:` protocol only, atomic output writes.
- Hash-locked dependencies (`pip --require-hashes`), SHA-pinned GitHub Actions, Dependabot, CI on Linux and Windows
  (Python 3.9 / 3.12 / 3.13), 145 tests.
- Manual release workflow that builds the Windows app (`ascii_gui.exe`) with PyInstaller.

[Unreleased]: https://github.com/t91a60/ascii-video-studio/compare/v1.0.2...HEAD
[1.0.2]: https://github.com/t91a60/ascii-video-studio/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/t91a60/ascii-video-studio/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/t91a60/ascii-video-studio/releases/tag/v1.0.0
