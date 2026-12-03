"""Regression tests for bad input: out-of-range options, odd folder names, unusable fonts and pictures."""

import sys

import pygame
import pytest

import asciirender
import flower
import hand

SMALL = ["--no-bloom", "--size", "480x380"]


@pytest.mark.parametrize(
    "bad",
    [
        ["--size", "99999x99999"],
        ["--size", "8193x600"],
        ["--fps", "100000"],
        ["--fps", "-3"],
        ["--font-size", "5000"],
    ],
)
def test_absurd_option_values_are_rejected(bad, capsys):
    with pytest.raises(SystemExit):
        asciirender.parse_args("x.py", 960, 760, bad)
    capsys.readouterr()


def test_documented_extremes_are_still_accepted():
    a = asciirender.parse_args("x.py", 960, 760, ["--fps", "1000", "--size", "8192x200", "--font-size", "128"])
    assert (a.fps, a.width, a.height, a.font_size) == (1000, 8192, 200, 128)


def test_existing_frames_are_protected_even_when_folder_name_has_glob_characters(tmp_path):
    # glob metacharacters used to hide existing frames from the check ('*' is illegal in Windows file names)
    folder = tmp_path / ("fr[a]mes" if sys.platform == "win32" else "fr[a]mes*")
    folder.mkdir()
    precious = folder / "f_00000.png"
    precious.write_bytes(b"keep me")
    with pytest.raises(SystemExit, match="already contains frames"):
        flower.main(["--record", "--fps", "1", "--out", str(folder), *SMALL])
    assert precious.read_bytes() == b"keep me"
    assert not pygame.display.get_init()  # refused before any window was opened


def test_force_removes_stale_frames(tmp_path):
    stale = tmp_path / "f_99999.png"
    stale.write_bytes(b"old clip")
    other = tmp_path / "notes.txt"
    other.write_text("not a frame")
    flower.main(["--record", "--fps", "1", "--out", str(tmp_path), "--force", *SMALL])
    assert not stale.exists()
    assert other.read_text() == "not a frame"  # only f_*.png files are ever touched
    assert len(list(tmp_path.glob("f_*.png"))) == int(flower.DURATION)


def test_output_path_that_is_a_file_is_a_clean_error(tmp_path):
    target = tmp_path / "file.txt"
    target.write_text("x")
    with pytest.raises(SystemExit, match="cannot prepare output folder"):
        flower.main(["--record", "--fps", "1", "--out", str(target), *SMALL])


def test_missing_font_is_a_clean_error(tmp_path):
    with pytest.raises(SystemExit, match="cannot use font"):
        flower.main(["--selftest", "--font", str(tmp_path / "nope.ttf"), *SMALL])


def test_file_that_is_not_a_font_is_a_clean_error(tmp_path):
    fake = tmp_path / "fake.ttf"
    fake.write_text("this is not a font")
    with pytest.raises(SystemExit, match="cannot use font"):
        flower.main(["--selftest", "--font", str(fake), *SMALL])


def test_font_too_big_for_the_window_is_a_clean_error():
    with pytest.raises(SystemExit, match="characters"):
        flower.main(["--selftest", "--size", "200x200", "--font-size", "128"])


def test_hand_with_a_bad_picture_exits_cleanly_before_opening_a_window(tmp_path, monkeypatch):
    black = tmp_path / "black.png"
    surf = pygame.Surface((1919, 1079))
    pygame.image.save(surf, str(black))
    monkeypatch.setattr(hand, "find_image", lambda: str(black))
    with pytest.raises(SystemExit, match="no bright pixels"):
        hand.main(["--selftest", *SMALL])
    assert not pygame.display.get_init()
