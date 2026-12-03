import warnings

import numpy as np
import pytest

from asciirender import Grid, parse_args, pick_front, project, scatter, smooth

GRID = Grid(width=960, height=760, cell_w=6, cell_h=12, columns=160, rows=63, scale=265, center_y=380)


def test_smooth_endpoints_and_monotonic():
    x = np.linspace(-1, 2, 301)
    y = smooth(0.0, 1.0, x)
    assert y[0] == 0 and y[-1] == 1
    assert np.all(np.diff(y) >= 0)
    assert smooth(0.0, 1.0, 0.5) == pytest.approx(0.5)


def test_pick_front_matches_argsort_reference():
    rng = np.random.default_rng(3)
    n, ncells = 20000, 500
    ids = rng.integers(0, ncells, n)
    depth = rng.normal(size=n)  # distinct values, so the winner of every cell is unambiguous
    used, win = pick_front(ids, depth, ncells)
    order = np.argsort(-depth, kind="stable")
    ref_used, first = np.unique(ids[order], return_index=True)
    assert np.array_equal(used, ref_used)
    assert np.array_equal(win, order[first])


def test_pick_front_handles_empty_input():
    used, win = pick_front(np.array([], int), np.array([]), 10)
    assert used.size == 0 and win.size == 0


def test_project_marks_out_of_range_and_survives_nan_inf():
    sx = np.array([0.0, 100.0, -100.0, np.nan, np.inf, -np.inf, 0.0])
    sy = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, np.nan])
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # a cast warning would fail the test
        c, r, inside = project(sx, sy, GRID)
    assert inside.tolist() == [True, False, False, False, False, False, False]
    assert 0 <= c[0] < GRID.columns and 0 <= r[0] < GRID.rows


def test_project_uses_floor_for_negative_fractions():
    # x slightly left of column 0 must not be truncated into column 0
    c, _, inside = project(np.array([-(GRID.width / 2 + 1) / GRID.scale]), np.array([0.0]), GRID)
    assert not inside[0] and c[0] == -1


def test_scatter_shapes_and_values():
    used = np.array([0, 5, 700])
    out = scatter(
        GRID,
        used,
        np.array([0.1, 0.2, 0.3]),
        np.ones((3, 3)),
        np.zeros(3),
        np.array([True, False, True]),
        np.array([1, 2, 3]),
    )
    light, rgb, depth, flying, pid = out
    shape = (GRID.rows, GRID.columns)
    assert light.shape == shape and rgb.shape == shape + (3,) and depth.shape == shape
    assert light.ravel()[5] == pytest.approx(0.2) and flying.ravel()[700] and pid.ravel()[700] == 3
    assert (light > 0).sum() == 3


def test_parse_args_defaults_and_validation(capsys):
    a = parse_args("x.py", 960, 760, [])
    assert (a.width, a.height, a.fps, a.record, a.selftest) == (960, 760, 60, False, False)
    assert parse_args("x.py", 960, 760, ["--size", "1280X720"]).width == 1280
    for bad in (["--size", "abc"], ["--size", "100x100"], ["--fps", "0"], ["--font-size", "2"]):
        with pytest.raises(SystemExit):
            parse_args("x.py", 960, 760, bad)
    capsys.readouterr()
