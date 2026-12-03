"""Sweeps every scene over its whole timeline without a window and checks the invariants."""

import numpy as np
import pytest

import butterfly
import flower
import hand
from asciirender import Grid

GRID = Grid(width=960, height=760, cell_w=6, cell_h=12, columns=160, rows=63, scale=265, center_y=380)
HAND_GRID = Grid(width=1280, height=720, cell_w=5, cell_h=9, columns=256, rows=80, scale=215, center_y=360)


@pytest.fixture(scope="module")
def hands():
    return hand.Hands(hand.find_image())


def check(res, grid):
    if res is None:
        return False
    light, rgb, depth, flying, pid = res
    shape = (grid.rows, grid.columns)
    assert light.shape == shape and rgb.shape == shape + (3,) and depth.shape == shape
    assert flying.shape == shape and pid.shape == shape
    for a in (light, rgb, depth):
        assert np.isfinite(a).all()
    assert light.min() >= 0 and light.max() <= 1.0 + 1e-9
    assert rgb.min() >= 0
    return bool((light > 0.03).any())


@pytest.mark.filterwarnings("error::RuntimeWarning")
@pytest.mark.parametrize("module", [butterfly, flower])
def test_scene_timeline(module):
    lit_frames = 0
    for t in np.linspace(0, module.DURATION, 100, endpoint=False):
        lit_frames += check(module.rasterize(float(t), GRID), GRID)
    assert lit_frames > 40  # the scene really draws something for most of its duration


@pytest.mark.filterwarnings("error::RuntimeWarning")
def test_hand_timeline(hands):
    lit_frames = 0
    for t in np.linspace(0, hand.DURATION, 100, endpoint=False):
        lit_frames += check(hands.rasterize(float(t), HAND_GRID), HAND_GRID)
    assert lit_frames > 40


def test_loop_ends_dark():
    """Last frame of the loop must be (almost) empty so restarting does not pop."""
    for module in (butterfly, flower):
        res = module.rasterize(module.DURATION - 0.05, GRID)
        assert res is None or (res[0] > 0.03).sum() < 40
