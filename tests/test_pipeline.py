"""The importable pipeline behind the CLI and the GUI: settings validation, export with progress/cancel,
size estimates, and that a library export is byte-identical to the CLI."""

import json
import os

import pytest

import ascii_video as av


@pytest.fixture
def clip(tmp_path):
    return av.synthetic_gif(str(tmp_path / "clip.gif"), frames=12, delay_ms=50)


def small(**kw):
    return av.Settings(columns=48, font_size=6, fps=20, **kw)


def test_defaults_match_cli():
    a = av.parse_args(["x.gif"])
    assert av.settings_from_args(a) == av.Settings()


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"columns": 10}, "columns"),
        ({"fps": 0}, "fps"),
        ({"gamma": float("nan")}, "gamma"),
        ({"brightness": float("inf")}, "brightness"),
        ({"charset": "x"}, "charset"),
        ({"color": "purple"}, "color"),
        ({"color": "#12345"}, "color"),
        ({"bloom": "huge"}, "bloom"),
        ({"message": "   "}, "message"),
        ({"message": "a\nb"}, "message"),
        ({"max_seconds": 500}, "max_seconds"),
        ({"colors": 1}, "colors"),
    ],
)
def test_check_settings_rejects(change, field):
    with pytest.raises(av.SettingsError) as e:
        av.check_settings(av.Settings(**change))
    assert e.value.name == field


def test_hex_colour_tint():
    av.check_settings(av.Settings(color="#ff00Aa"))
    assert av.tint("#ff0000") == (1.0, 0.0, 0.0)


def test_from_dict_types():
    s = av.Settings.from_dict({"columns": 80, "gamma": 1, "edges": True, "font": None})
    assert s.columns == 80 and s.gamma == 1.0 and isinstance(s.gamma, float) and s.edges
    for bad in ({"columns": "80"}, {"columns": True}, {"edges": 1}, {"gamma": "1"}, {"nope": 1}, {"charset": 5}):
        with pytest.raises(av.SettingsError):
            av.Settings.from_dict(bad)
    with pytest.raises(av.SettingsError):
        av.Settings.from_dict(json.loads('{"gamma": NaN}'))  # JSON allows NaN; the pipeline must not


def test_plan_frames_and_geometry(clip):
    plan = av.plan_conversion(av.probe(clip), small())
    assert plan.source_seconds == pytest.approx(0.6)
    assert plan.frames == 12 and plan.width == 48 * plan.cell[0]
    late = av.plan_conversion(av.probe(clip), small(start=5))
    assert late.frames == 0


def test_export_progress_and_byte_identical_to_cli(clip, tmp_path):
    cli = str(tmp_path / "cli.gif")
    a = av.parse_args([clip, "--out", cli, "--columns", "48", "--font-size", "6", "--fps", "20"])
    av.convert(clip, a, log=lambda _m: None)
    seen = []
    plan = av.plan_conversion(av.probe(clip), small())
    lib = str(tmp_path / "lib.gif")
    written = av.export(plan, av.Targets(gif=lib), progress=lambda *p: seen.append(p), log=lambda _m: None)
    assert written == [lib]
    with open(cli, "rb") as f1, open(lib, "rb") as f2:
        assert f1.read() == f2.read()
    assert seen[-1][2] == "save" and seen[0] == (1, 12, "render")


def test_export_cancel_leaves_nothing(clip, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    plan = av.plan_conversion(av.probe(clip), small())
    calls = []

    def cancel():
        calls.append(1)
        return len(calls) > 3

    targets = av.Targets(gif=str(out / "a.gif"), mp4=str(out / "a.mp4"), poster=str(out / "a.png"))
    with pytest.raises(av.Cancelled):
        av.export(plan, targets, cancel=cancel, log=lambda _m: None)
    assert os.listdir(out) == []  # no output and no temp files


def test_poster_is_written_atomically(clip, tmp_path):
    plan = av.plan_conversion(av.probe(clip), small(poster_at=0.2))
    png = str(tmp_path / "p.png")
    assert av.export(plan, av.Targets(poster=png), log=lambda _m: None) == [png]
    assert sorted(os.listdir(tmp_path)) == ["clip.gif", "p.png"]


def test_estimate_sizes_are_plausible(clip, tmp_path):
    plan = av.plan_conversion(av.probe(clip), small())
    renderer = av.make_renderer(plan)
    frames = [rgb for _, rgb in av.render_frames(plan, renderer)]
    est = av.estimate_sizes(plan, frames[:6])
    assert set(est) == {"gif", "mp4", "png"}
    out = str(tmp_path / "real.gif")
    av.export(plan, av.Targets(gif=out), log=lambda _m: None)
    real = os.path.getsize(out)
    assert 0.5 * real < est["gif"] < 2.0 * real
    runs = av.estimate_runs(len(frames), runs=2, length=3)
    spread = av.estimate_sizes(plan, [[frames[i] for i in r] for r in runs], kinds=("gif", "mp4"))
    assert set(spread) == {"gif", "mp4"}
    assert 0.5 * real < spread["gif"] < 2.0 * real
    real_mp4 = str(tmp_path / "real.mp4")
    av.export(plan, av.Targets(mp4=real_mp4), log=lambda _m: None)
    assert 0.5 * os.path.getsize(real_mp4) < spread["mp4"] < 2.0 * os.path.getsize(real_mp4)


def test_estimate_runs_spread_over_the_clip():
    assert av.estimate_runs(0) == []
    assert av.estimate_runs(20) == [range(20)]  # short previews are sampled whole
    runs = av.estimate_runs(150)
    assert [len(r) for r in runs] == [av.ESTIMATE_RUN_LENGTH] * av.ESTIMATE_RUNS
    assert runs[0].start == 0 and runs[-1].stop == 150
    assert all(a.stop <= b.start for a, b in zip(runs, runs[1:], strict=False))


def test_headless_renderers_coexist(clip):
    plan = av.plan_conversion(av.probe(clip), small())
    r1, r2 = av.make_renderer(plan), av.make_renderer(plan)
    f1 = next(av.render_frames(plan, r1))[1]
    f2 = next(av.render_frames(plan, r2))[1]
    assert (f1 == f2).all()
