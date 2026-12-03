"""End-to-end: CLI entry points, recording, and the live loop driven by a fake clock and fake events."""

import types

import pygame
import pytest

import asciirender
import butterfly
import flower
import hand

SCRIPTS = [butterfly, flower, hand]


@pytest.mark.parametrize("module", SCRIPTS, ids=lambda m: m.NAME)
def test_selftest_entry_point(module, capsys):
    module.main(["--selftest", "--size", "480x380", "--font-size", "8"])
    assert "self-test OK" in capsys.readouterr().out


def test_record_writes_frames_and_protects_the_folder(tmp_path, capsys):
    out = tmp_path / "frames"
    flower.main(["--record", "--fps", "1", "--out", str(out), "--no-bloom", "--size", "480x380"])
    frames = sorted(out.glob("f_*.png"))
    assert len(frames) == int(flower.DURATION * 1)
    assert frames[0].name == "f_00000.png"
    with pytest.raises(SystemExit) as e:
        flower.main(["--record", "--fps", "1", "--out", str(out), "--no-bloom", "--size", "480x380"])
    assert "already contains frames" in str(e.value)
    flower.main(["--record", "--fps", "1", "--out", str(out), "--no-bloom", "--size", "480x380", "--force"])
    capsys.readouterr()


def test_live_loop_wraps_restarts_and_quits_cleanly(monkeypatch):
    clock = {"t": 0.0}

    def fake_perf_counter():
        clock["t"] += 0.2  # every frame advances the animation by 0.2 s
        return clock["t"]

    frames = {"n": 0}

    def fake_events():
        frames["n"] += 1
        if frames["n"] == 30:
            return [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE)]
        if frames["n"] == 160:
            return [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)]
        return []

    states = {"n": 0}

    class CountingState(asciirender.State):
        def __init__(self, *a, **k):
            states["n"] += 1
            super().__init__(*a, **k)

    monkeypatch.setattr(asciirender.time, "perf_counter", fake_perf_counter)
    monkeypatch.setattr(pygame.event, "get", fake_events)
    monkeypatch.setattr(pygame.time, "Clock", lambda: types.SimpleNamespace(tick=lambda fps=0: 0))
    monkeypatch.setattr(asciirender, "State", CountingState)

    butterfly.main(["--no-bloom", "--size", "480x380"])  # returns only if ESC was handled
    assert frames["n"] == 160
    assert states["n"] >= 3  # initial + Space restart + at least one loop wrap


def test_glyph_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(asciirender, "GLYPH_CACHE_MAX", 64)
    args = asciirender.parse_args("t", 480, 380, ["--selftest", "--size", "480x380"])
    r = asciirender.Renderer(
        args,
        butterfly.STYLE,
        title="t",
        base_size=(960, 760),
        font_size=10,
        scale=265,
        center_y=0.5,
        duration=butterfly.DURATION,
        folder="x",
        credit=None,
    )
    state = asciirender.State(r.grid.rows, r.grid.columns)
    for t in (8.0, 9.0, 12.0, 15.0):
        r.draw(t, 1 / 60, state, butterfly.rasterize(t, r.grid))
    assert 0 < len(r.glyphs) <= 64
    pygame.quit()
