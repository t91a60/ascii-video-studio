import pygame
import pytest

import hand


def save_picture(path, size, color=None, source=None):
    if source is not None:
        surf = pygame.transform.smoothscale(pygame.image.load(source), size)
    else:
        surf = pygame.Surface(size)
        surf.fill(color)
    pygame.image.save(surf, str(path))
    return str(path)


def test_scaled_picture_is_accepted_and_keeps_world_size(tmp_path):
    original = hand.Hands(hand.find_image())
    small = hand.Hands(save_picture(tmp_path / "p.png", (1439, 809), source=hand.find_image()))
    assert abs(original.pixels / small.pixels - 1919 / 1439) < 1e-6
    # both versions describe the same world: the hands span about the same width
    assert abs(original.points[:, 0].max() - small.points[:, 0].max()) < 0.05


def test_wrong_aspect_ratio_is_a_clear_error(tmp_path):
    with pytest.raises(ValueError, match="aspect ratio"):
        hand.Hands(save_picture(tmp_path / "sq.png", (800, 800), (255, 255, 255)))


def test_black_picture_is_a_clear_error(tmp_path):
    with pytest.raises(ValueError, match="no bright pixels"):
        hand.Hands(save_picture(tmp_path / "black.png", (1919, 1079), (0, 0, 0)))


def test_picture_without_hands_in_the_finger_regions_is_a_clear_error(tmp_path):
    surf = pygame.Surface((1919, 1079))
    surf.fill((0, 0, 0))
    surf.fill((255, 255, 255), pygame.Rect(0, 0, 200, 200))  # bright, but nowhere near any finger
    path = tmp_path / "corner.png"
    pygame.image.save(surf, str(path))
    with pytest.raises(ValueError, match="finger"):
        hand.Hands(str(path))


def test_missing_picture_message(monkeypatch):
    monkeypatch.setattr(hand, "IMAGE_NAME", "does_not_exist.png")
    with pytest.raises(FileNotFoundError, match="--add-data"):
        hand.find_image()
