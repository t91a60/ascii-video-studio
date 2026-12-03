"""Preset store: built-ins, validation of untrusted JSON, atomic saves, import/export."""

import json
import os

import pytest

pytest.importorskip("PySide6")

import ascii_video as av  # noqa: E402
from asciigui.presets import (  # noqa: E402
    BUILTIN,
    MAX_PRESET_FILE_BYTES,
    PER_FILE_FIELDS,
    PRESET_FIELDS,
    PresetError,
    PresetStore,
    apply_preset,
    preset_values,
)


@pytest.fixture
def store(tmp_path):
    return PresetStore(str(tmp_path / "cfg" / "presets.json"))


@pytest.mark.parametrize("name", list(BUILTIN))
def test_builtins_are_valid(name):
    s = apply_preset(av.Settings(), BUILTIN[name])
    av.check_settings(s)
    assert set(BUILTIN[name]) <= set(PRESET_FIELDS)


def test_builtins_are_distinct():
    looks = [json.dumps(preset_values(apply_preset(av.Settings(), v)), sort_keys=True) for v in BUILTIN.values()]
    assert len(set(looks)) == len(looks)


def test_apply_keeps_per_file_values():
    base = av.Settings(start=3.0, max_seconds=4.0, poster_at=2.0, columns=300)
    s = apply_preset(base, BUILTIN["Matrix"])
    assert (s.start, s.max_seconds, s.poster_at) == (3.0, 4.0, 2.0)
    assert s.columns == 140 and s.color == "green"
    assert apply_preset(s, {}).columns == av.Settings().columns  # omitted fields fall back to the defaults


def test_save_load_roundtrip(store):
    s = av.Settings(color="#123abc", charset="ab@", columns=99, edges=True)
    assert store.put("  My   look ", s) == "My look"
    again = PresetStore(store.path)
    report = again.load()
    assert report.loaded == 1 and not report.skipped
    assert apply_preset(av.Settings(), again.get("My look")) == apply_preset(av.Settings(), preset_values(s))
    assert again.match(s) == "My look"
    assert os.listdir(os.path.dirname(store.path)) == ["presets.json"]  # no temp files left


def test_match_builtin(store):
    assert store.match(av.Settings()) == "Default"
    assert store.match(apply_preset(av.Settings(), BUILTIN["Neon"])) == "Neon"
    assert store.match(av.Settings(gamma=0.123)) is None


def test_load_skips_invalid_entries(store):
    os.makedirs(os.path.dirname(store.path))
    data = {
        "version": 1,
        "presets": {
            "ok": {"color": "amber"},
            "bad type": {"columns": "many"},
            "out of range": {"columns": 9999},
            "per-file": {"start": 3},
            "unknown": {"evil": "__import__('os')"},
            "Default": {"color": "pink"},
            "": {"color": "pink"},
            "not object": [1, 2],
        },
    }
    with open(store.path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    report = store.load()
    assert report.loaded == 1 and list(store.user) == ["ok"]
    assert len(report.skipped) == 8 and "presets.json.bad" in report.skipped[-1]
    with open(store.path + ".bad", encoding="utf-8") as f:
        assert json.load(f) == data  # the skipped entries survive the next save


@pytest.mark.parametrize("content", ["{not json", "[]", '{"presets": 5}', "\xff\xfe"])
def test_load_rejects_broken_files(store, content):
    os.makedirs(os.path.dirname(store.path))
    with open(store.path, "w", encoding="latin-1") as f:
        f.write(content)
    with pytest.raises(PresetError, match="presets.json.bad"):
        store.load()
    assert not os.path.exists(store.path) and os.path.exists(store.path + ".bad")
    store.put("new", av.Settings())  # saving afterwards does not destroy the user's original file
    with open(store.path + ".bad", encoding="latin-1") as f:
        assert f.read() == content


def test_load_rejects_huge_file(store):
    os.makedirs(os.path.dirname(store.path))
    with open(store.path, "w") as f:
        f.write(" " * (MAX_PRESET_FILE_BYTES + 1))
    with pytest.raises(PresetError, match="too large"):
        store.load()


def test_names_and_builtins_protected(store):
    with pytest.raises(PresetError):
        store.put("Matrix", av.Settings())
    with pytest.raises(PresetError):
        store.put("x" * 100, av.Settings())
    with pytest.raises(PresetError):
        store.put("bell\x07name", av.Settings())
    with pytest.raises(PresetError):
        store.delete("Neon")


def test_export_import(store, tmp_path):
    store.put("Mine", av.Settings(color="cyan"))
    path = str(tmp_path / "mine.json")
    store.export_file("Mine", path)
    other = PresetStore(str(tmp_path / "other.json"))
    assert other.import_file(path) == ["Mine"]
    assert other.get("Mine")["color"] == "cyan"
    store.export_file("Matrix", str(tmp_path / "matrix.json"))
    assert other.import_file(str(tmp_path / "matrix.json")) == ["Matrix (imported)"]


def test_import_is_all_or_nothing(store, tmp_path):
    path = tmp_path / "multi.json"
    path.write_text(json.dumps({"presets": {"a": {"color": "pink"}, "b": {"columns": -1}}}))
    with pytest.raises(PresetError):
        store.import_file(str(path))
    assert store.user == {}


def test_per_file_fields_not_in_presets():
    assert not set(PER_FILE_FIELDS) & set(PRESET_FIELDS)
