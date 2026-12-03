"""ascii_video.py: decoding, look, GIF/MP4 export, limits and the preview loop, all on generated clips."""

import os

import imageio_ffmpeg
import numpy as np
import pygame
import pytest
from PIL import Image

import ascii_video as av

FAST = ["--columns", "48", "--font-size", "6", "--fps", "20"]


@pytest.fixture
def gif(tmp_path):
    return av.synthetic_gif(str(tmp_path / "clip.gif"), frames=12, delay_ms=50)


@pytest.fixture
def mp4(tmp_path):
    path = str(tmp_path / "clip.mp4")
    writer = imageio_ffmpeg.write_frames(path, (160, 90), fps=24, macro_block_size=2, ffmpeg_log_level="error")
    writer.send(None)
    yy, xx = np.mgrid[0:90, 0:160]
    for k in range(24):  # one second: a bright bar sweeping right
        frame = np.zeros((90, 160, 3), np.uint8)
        frame[(np.abs(xx - 10 - 6 * k) < 8)] = (255, 200, 80)
        frame[..., 2] = np.maximum(frame[..., 2], (yy * 0.5).astype(np.uint8))
        writer.send(frame)
    writer.close()
    return path


def run(argv):
    a = av.parse_args(argv)
    return av.convert(a.inputs[0], a, log=lambda _m: None)


# --------------------------------------------------------------------------- detection and limits
@pytest.mark.parametrize(
    ("head", "expected"),
    [
        (b"GIF89a" + b"\0" * 10, ("pillow", "GIF")),
        (b"\x89PNG\r\n\x1a\n" + b"\0" * 8, ("pillow", "PNG")),
        (b"\xff\xd8\xff\xe0" + b"\0" * 12, ("pillow", "JPEG")),
        (b"RIFF\0\0\0\0WEBPVP8 ", ("pillow", "WEBP")),
        (b"\0\0\0\x20ftypisom" + b"\0" * 4, ("ffmpeg", "mov")),
        (b"\x1a\x45\xdf\xa3" + b"\0" * 12, ("ffmpeg", "matroska")),
    ],
)
def test_sniff_uses_content(head, expected):
    assert av.sniff(head) == expected


@pytest.mark.parametrize("content", [b"#EXTM3U\nhttp://example.com/x.ts\n", b"ffconcat version 1.0\n", b"hello"])
def test_playlists_and_other_files_are_refused_even_with_a_video_name(tmp_path, content):
    fake = tmp_path / "video.mp4"
    fake.write_bytes(content)
    with pytest.raises(av.MediaError, match="unsupported file type"):
        av.probe(str(fake))


@pytest.mark.parametrize("name", ["concat:a.mp4|b.mp4", "http://example.com/a.mp4", "does-not-exist.gif"])
def test_only_existing_local_files_are_accepted(name):
    with pytest.raises(av.MediaError, match="not an existing file"):
        av.probe(name)


def test_file_size_limit(gif):
    with pytest.raises(av.MediaError, match="limit"):
        av.probe(gif, max_mb=0.000001)


def test_huge_picture_is_refused(gif, monkeypatch):
    monkeypatch.setattr(av, "MAX_SOURCE_PIXELS", 100)
    with pytest.raises(av.MediaError, match="too large"):
        av.probe(gif)


def test_ffmpeg_gets_a_pinned_protocol_and_demuxer(mp4):
    media = av.probe(mp4)
    assert av.ffmpeg_url(media.path) == "file:" + os.path.abspath(mp4)
    params = av.ffmpeg_input_params(media, 5)
    assert params[:4] == ["-f", "mov", "-protocol_whitelist", "file"]
    assert all(isinstance(p, str) for p in params)


@pytest.mark.parametrize(
    "bad",
    [
        ["--columns", "5000"],
        ["--columns", "3"],
        ["--fps", "120"],
        ["--max-seconds", "1000"],
        ["--max-file-mb", "99999"],
        ["--charset", "x"],
        ["--smooth", "2"],
        ["--colors", "1"],
        ["--gif-tolerance", "500"],
        ["--detail", "3"],
    ],
)
def test_out_of_range_options_are_rejected(bad, gif, capsys):
    with pytest.raises(SystemExit):
        av.parse_args([gif, *bad])
    capsys.readouterr()


def test_several_inputs_cannot_share_one_output(gif, capsys):
    with pytest.raises(SystemExit):
        av.parse_args([gif, gif, "--out", "x.gif"])
    capsys.readouterr()


# --------------------------------------------------------------------------- output safety
def test_existing_output_is_not_overwritten_without_force(gif, tmp_path):
    out = tmp_path / "clip_ascii.gif"
    out.write_bytes(b"precious")
    with pytest.raises(av.MediaError, match="already exists"):
        run([gif, *FAST])
    assert out.read_bytes() == b"precious"
    run([gif, *FAST, "--force"])
    assert out.read_bytes()[:6] == b"GIF89a"


def test_output_cannot_replace_the_input(gif):
    with pytest.raises(av.MediaError, match="overwrite the input"):
        run([gif, "--out", gif, "--force", *FAST])


def test_output_extension_is_checked(gif, tmp_path):
    with pytest.raises(av.MediaError, match="must end with .gif"):
        run([gif, "--out", str(tmp_path / "x.exe"), *FAST])


def test_no_temporary_files_are_left_behind(gif, tmp_path):
    run([gif, *FAST, "--mp4", "--poster", str(tmp_path / "p.png")])
    assert sorted(os.listdir(tmp_path)) == ["clip.gif", "clip_ascii.gif", "clip_ascii.mp4", "p.png"]


# --------------------------------------------------------------------------- conversion
def test_gif_to_ascii_gif(gif, tmp_path):
    (out,) = run([gif, *FAST])
    assert out == str(tmp_path / "clip_ascii.gif")
    with Image.open(out) as im:
        assert im.info["loop"] == 0
        assert im.n_frames == 12  # 12 x 50 ms resampled at 20 fps
        assert im.info["duration"] == 50
        pygame.font.init()
        font = av.load_font(6)
        cw, ch = font.size("M")
        assert im.size[0] == 48 * cw and im.size[1] % ch == 0
        im.seek(6)
        assert np.asarray(im.convert("RGB")).max() > 100  # something bright was drawn


def test_mp4_to_gif_mp4_and_poster(mp4, tmp_path):
    poster = str(tmp_path / "poster.png")
    written = run([mp4, *FAST, "--mp4", "--poster", poster, "--poster-at", "0.5"])
    gif_out, mp4_out, png_out = written
    with Image.open(gif_out) as im:
        assert im.n_frames == 20  # 1 s at 20 fps
    gen = imageio_ffmpeg.read_frames(mp4_out)
    meta = next(gen)
    frames = sum(1 for _ in gen)
    assert frames == 20 and meta["size"][0] % 2 == 0 and meta["size"][1] % 2 == 0
    assert Image.open(png_out).size == Image.open(gif_out).size


def test_start_and_max_seconds(mp4):
    (out,) = run([mp4, *FAST, "--start", "0.5", "--max-seconds", "0.25"])
    with Image.open(out) as im:
        assert im.n_frames == 5


def test_gif_frame_delays_are_resampled(tmp_path):
    clip = av.synthetic_gif(str(tmp_path / "slow.gif"), frames=4, delay_ms=100)
    media = av.probe(clip)
    frames = list(av.cell_frames(media, 48, 12, av.Fraction(20), max_seconds=10))
    assert len(frames) == 8  # every 100 ms source frame is shown twice at 20 fps
    assert np.array_equal(frames[0], frames[1]) and not np.array_equal(frames[1], frames[2])
    assert frames[0].shape == (12 * av.SUB, 48 * av.SUB, 3)


def test_still_image_gives_one_frame(tmp_path):
    png = tmp_path / "still.png"
    Image.new("RGB", (64, 64), (200, 50, 50)).save(png)
    (out,) = run([str(png), *FAST])
    with Image.open(out) as im:
        assert getattr(im, "n_frames", 1) == 1


# --------------------------------------------------------------------------- look
def test_cells_to_frame_grids():
    rng = np.random.default_rng(1)
    px = rng.integers(0, 256, (10 * av.SUB, 20 * av.SUB, 3), dtype=np.uint8)
    for color in ("source", "mono", "green"):
        light, rgb, depth, flying, pid = av.cells_to_frame(px, av.Look(color=color))
        assert light.shape == (10, 20) and rgb.shape == (10, 20, 3)
        assert light.min() >= 0 and light.max() <= 1 and rgb.min() >= 0 and rgb.max() <= 1
        assert not flying.any() and not pid.any() and np.isfinite(depth).all()


def test_black_stays_empty_and_invert_flips():
    black = np.zeros((4 * av.SUB, 4 * av.SUB, 3), np.uint8)
    assert av.cells_to_frame(black, av.Look())[0].max() == 0
    assert av.cells_to_frame(black, av.Look(invert=True))[0].min() == 1


def test_detail_keeps_thin_bright_lines():
    px = np.zeros((av.SUB, av.SUB, 3), np.uint8)
    px[0, :] = 255  # one bright sub-pixel row in a single cell
    avg = av.cells_to_frame(px, av.Look(detail=0.0))[0][0, 0]
    keep = av.cells_to_frame(px, av.Look(detail=1.0))[0][0, 0]
    assert keep == pytest.approx(1.0) and avg < 0.5


def test_auto_levels_only_brightens_and_is_bounded():
    levels = av.AutoLevels()
    assert levels(np.full((5, 5), 0.01)) == 4.0
    assert av.AutoLevels()(np.full((5, 5), 1.0)) == 1.0
    assert av.AutoLevels(enabled=False)(np.full((5, 5), 0.1)) == 1.0


def test_gif_writer_error_never_exceeds_tolerance(tmp_path):
    rng = np.random.default_rng(7)
    base = rng.integers(0, 256, (40, 60, 3)).astype(np.int16)
    frames = [np.clip(base + rng.integers(-6, 7, base.shape) * (k > 0), 0, 255).astype(np.uint8) for k in range(5)]
    exact, lossy = str(tmp_path / "exact.gif"), str(tmp_path / "lossy.gif")
    for path, tol in ((exact, 0), (lossy, 8)):
        w = av.GifWriter(path, 5, 64, dither=False, tolerance=tol)
        for f in frames:
            w.add(f)
        w.close()
    with Image.open(exact) as a, Image.open(lossy) as b:
        for k in range(5):
            a.seek(k)
            b.seek(k)
            diff = np.abs(np.asarray(a.convert("RGB"), int) - np.asarray(b.convert("RGB"), int))
            assert diff.max() <= 8
    assert os.path.getsize(lossy) < os.path.getsize(exact)


# --------------------------------------------------------------------------- live preview
def test_preview_plays_loops_and_quits(gif, monkeypatch):
    calls = {"n": 0}

    def fake_events():
        calls["n"] += 1
        if calls["n"] == 5:
            return [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE)]
        if calls["n"] == 30:  # 12-frame clip: has looped at least once by now
            return [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)]
        return []

    monkeypatch.setattr(pygame.event, "get", fake_events)
    monkeypatch.setattr(pygame.time, "Clock", lambda: type("C", (), {"tick": lambda self, fps=0: 0})())
    assert run([gif, *FAST, "--preview", "--no-gif"]) == []
    assert calls["n"] == 30


def test_selftest_entry_point(capsys):
    assert av.main(["--selftest"]) == 0
    assert "self-test OK" in capsys.readouterr().out


def test_main_reports_errors_and_continues(gif, tmp_path, capsys):
    bogus = tmp_path / "bogus.mp4"
    bogus.write_text("nope")
    assert av.main([str(bogus), gif, *FAST]) == 1
    err = capsys.readouterr().err
    assert "unsupported file type" in err
    assert (tmp_path / "clip_ascii.gif").exists()


def test_old_pillow_gets_a_security_warning(monkeypatch):
    monkeypatch.setattr(av.PIL, "__version__", "11.3.0")
    assert "security" in av.pillow_warning()
    monkeypatch.setattr(av.PIL, "__version__", "13.0.0")
    assert av.pillow_warning() == ""
