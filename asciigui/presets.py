"""Built-in looks and the user's saved presets (JSON in the user config folder, validated on load).

A preset only stores the *look* of the conversion; per-file values (trim, input limits, poster time, font file)
stay with the file. Nothing in a preset file is executed or used as a path: every value is type-checked and
range-checked by ascii_video.check_settings before it can reach the pipeline.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, fields

from ascii_video import Settings, SettingsError

PER_FILE_FIELDS = ("start", "max_seconds", "max_file_mb", "poster_at", "font")
PRESET_FIELDS = tuple(f.name for f in fields(Settings) if f.name not in PER_FILE_FIELDS)
MAX_PRESET_FILE_BYTES = 256 * 1024
MAX_PRESETS = 200
MAX_NAME = 48
FORMAT_VERSION = 1

BUILTIN: dict[str, dict] = {
    "Default": {},
    "Matrix": {
        "color": "green",
        "charset": " .:-=+*01#",
        "saturation": 1.0,
        "gamma": 0.8,
        "black": 0.05,
        "detail": 0.55,
        "bloom": "strong",
        "smooth": 0.35,
        "intro": 1.2,
        "columns": 140,
    },
    "Retro amber": {
        "color": "amber",
        "charset": "classic",
        "gamma": 0.85,
        "black": 0.08,
        "bloom": "soft",
        "smooth": 0.4,
        "detail": 0.35,
    },
    "Neon": {
        "color": "source",
        "charset": "dense",
        "saturation": 2.0,
        "brightness": 1.15,
        "gamma": 0.8,
        "edges": True,
        "bloom": "strong",
        "detail": 0.6,
    },
    "Mono classic": {
        "color": "mono",
        "charset": "simple",
        "gamma": 1.0,
        "bloom": "off",
        "smooth": 0.2,
        "detail": 0.3,
    },
    "Blocks": {
        "color": "source",
        "charset": "blocks",
        "saturation": 1.4,
        "columns": 100,
        "bloom": "soft",
        "detail": 0.2,
    },
    "Cyber cyan": {
        "color": "cyan",
        "charset": "dots",
        "edges": True,
        "bloom": "strong",
        "gamma": 0.85,
        "detail": 0.5,
    },
    "Ink on paper": {
        "color": "mono",
        "charset": "classic",
        "invert": True,
        "bloom": "off",
        "gamma": 1.1,
        "black": 0.1,
    },
}


class PresetError(ValueError):
    """A preset name or file that cannot be used; the message is shown to the user."""


def preset_values(settings: Settings) -> dict:
    """The look part of `settings` (what a preset stores)."""
    d = settings.to_dict()
    return {k: d[k] for k in PRESET_FIELDS}


def apply_preset(base: Settings, values: dict) -> Settings:
    """`base` with the preset's look applied: fields the preset leaves out fall back to the defaults, so a
    preset always gives the same picture; per-file fields (trim, font, limits) keep the values of `base`."""
    defaults = preset_values(Settings())
    keep = {k: v for k, v in base.to_dict().items() if k in PER_FILE_FIELDS}
    return Settings.from_dict({**defaults, **clean_values(values), **keep})


def clean_values(values: object) -> dict:
    """Validate untrusted preset values; raises PresetError with a readable message."""
    if not isinstance(values, dict):
        raise PresetError("a preset must be a JSON object of settings")
    extra = sorted(set(values) - set(PRESET_FIELDS))
    if extra:
        raise PresetError(f"unknown or per-file setting(s): {', '.join(map(str, extra))[:200]}")
    try:
        Settings.from_dict(values)
    except SettingsError as e:
        raise PresetError(str(e).lstrip("-")) from e
    return dict(values)


def check_name(name: object) -> str:
    if not isinstance(name, str):
        raise PresetError("the preset name must be text")
    name = " ".join(name.split())
    if not name:
        raise PresetError("the preset name is empty")
    if len(name) > MAX_NAME or not name.isprintable():
        raise PresetError(f"the preset name must be at most {MAX_NAME} printable characters")
    return name


@dataclass
class LoadReport:
    loaded: int = 0
    skipped: list[str] | None = None


def read_json(path: str) -> object:
    try:
        size = os.path.getsize(path)
    except OSError as e:
        raise PresetError(f"cannot read {os.path.basename(path)}: {e.strerror or e}") from e
    if size > MAX_PRESET_FILE_BYTES:
        raise PresetError(f"{os.path.basename(path)} is too large for a preset file ({size // 1024} KB)")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise PresetError(f"{os.path.basename(path)} is not a valid preset file: {e}") from e


def atomic_write_json(path: str, data: object) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


class PresetStore:
    """Built-in presets plus user presets stored in `path` ({"version": 1, "presets": {name: values}})."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.user: dict[str, dict] = {}

    # ------------------------------------------------------------------ queries
    def names(self) -> list[str]:
        return [*BUILTIN, *sorted(self.user, key=str.casefold)]

    def is_builtin(self, name: str) -> bool:
        return name in BUILTIN

    def get(self, name: str) -> dict:
        if name in BUILTIN:
            return dict(BUILTIN[name])
        if name in self.user:
            return dict(self.user[name])
        raise PresetError(f"there is no preset called {name!r}")

    def match(self, settings: Settings) -> str | None:
        """Name of the preset that gives exactly these looks, if any (user presets first)."""
        look = preset_values(settings)
        for name in [*sorted(self.user), *BUILTIN]:
            if preset_values(apply_preset(settings, self.get(name))) == look:
                return name
        return None

    # ------------------------------------------------------------------ changes
    def load(self) -> LoadReport:
        """Read the user presets; invalid entries are skipped (and reported), never half-applied."""
        report = LoadReport(skipped=[])
        self.user = {}
        if not os.path.exists(self.path):
            return report
        try:
            data = read_json(self.path)
            presets = data.get("presets") if isinstance(data, dict) else None
            if not isinstance(presets, dict):
                raise PresetError(f"{os.path.basename(self.path)} has no 'presets' object")
        except PresetError as e:
            # Keep the user's file: the next save would otherwise replace it with an empty list.
            raise PresetError(f"{e} - {self._set_aside(move=True)}") from e
        for raw_name, values in list(presets.items())[:MAX_PRESETS]:
            try:
                name = check_name(raw_name)
                if name in BUILTIN:
                    raise PresetError("name of a built-in preset")
                self.user[name] = clean_values(values)
                report.loaded += 1
            except PresetError as e:  # noqa: PERF203 (at most 200 entries)
                report.skipped.append(f"{str(raw_name)[:MAX_NAME]}: {e}")
        if report.skipped:
            report.skipped.append(self._set_aside(move=False))
        return report

    def _set_aside(self, *, move: bool) -> str:
        """Move (unreadable file) or copy (some entries skipped) presets.json to presets.json.bad."""
        bad = self.path + ".bad"
        try:
            if move:
                os.replace(self.path, bad)
            else:
                shutil.copyfile(self.path, bad)
        except OSError as e:
            return f"could not keep a copy as {os.path.basename(bad)}: {e.strerror or e}"
        return f"the original file was kept as {os.path.basename(bad)}"

    def save(self) -> None:
        atomic_write_json(self.path, {"version": FORMAT_VERSION, "presets": self.user})

    def put(self, name: str, settings: Settings) -> str:
        name = check_name(name)
        if name in BUILTIN:
            raise PresetError(f"'{name}' is a built-in preset; pick another name")
        if name not in self.user and len(self.user) >= MAX_PRESETS:
            raise PresetError(f"at most {MAX_PRESETS} presets can be saved")
        self.user[name] = preset_values(settings)
        self.save()
        return name

    def delete(self, name: str) -> None:
        if name in BUILTIN:
            raise PresetError("built-in presets cannot be deleted")
        if self.user.pop(name, None) is not None:
            self.save()

    # ------------------------------------------------------------------ files
    def export_file(self, name: str, path: str) -> None:
        atomic_write_json(path, {"version": FORMAT_VERSION, "name": name, "settings": self.get(name)})

    def import_file(self, path: str) -> list[str]:
        """Import one preset ({"name", "settings"}) or a whole store file; returns the imported names."""
        data = read_json(path)
        if not isinstance(data, dict):
            raise PresetError("a preset file must contain a JSON object")
        if "presets" in data:
            items = data["presets"]
            if not isinstance(items, dict):
                raise PresetError("'presets' must be an object")
            items = list(items.items())
        else:
            items = [(data.get("name") or os.path.splitext(os.path.basename(path))[0], data.get("settings"))]
        cleaned = []
        for raw_name, values in items[:MAX_PRESETS]:
            name = check_name(raw_name)
            if name in BUILTIN:
                name = check_name(f"{name} (imported)")
            cleaned.append((name, clean_values(values)))
        if len(set(self.user) | {n for n, _ in cleaned}) > MAX_PRESETS:
            raise PresetError(f"at most {MAX_PRESETS} presets can be saved")
        for name, values in cleaned:  # all or nothing
            self.user[name] = values
        self.save()
        return [n for n, _ in cleaned]
