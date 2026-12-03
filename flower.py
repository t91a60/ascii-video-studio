"""Flower blooming and dissolving into letters, rendered as ASCII.

art by @t91a60. Controls: Esc = quit, Space = restart.
Run `python flower.py --help` for options (--record, --fps, --size, ...).
"""

import math

import numpy as np

from asciirender import Renderer, Style, parse_args, pick_front, project, scatter, smooth

NAME = "flower.py"
WIDTH, HEIGHT = 960, 760
FONT_SIZE = 10
PAUSE = 10.0
DURATION = 10.0 + PAUSE
SCALE = 265
CENTER_Y = 0.56
CAMERA_DISTANCE = 5.0
ELEVATION = math.radians(55)
LAMP = np.array([-0.45, -0.75, 0.9])
BLOW_START = 7.6 + PAUSE

STYLE = Style(
    ramp=".:;=+*xo%#&@",
    glitch="01<>{}[]#$%&*+=?!ABXZ",
    message="let it bloom ",
    typed="bloom()",
    msg_threshold=0.86,
    edge_jump=(0.35, 2.0),
    edge_gain=1.25,
    edge_add=0.06,
    glitch_until=5.5,
    text_color=(220, 230, 255),
    glitch_tint=(0.5, 0.8, 1.0),
    type_end=0.85,
    type_span=0.55,
    glitch_end=1.3,
    blink_from=9.35 + PAUSE,
    bloom_wide=2,
)

# (petals, length, width, open angle (deg), t0, t1, curl, azimuth, tint)
LAYERS = [
    (6, 1.00, 0.34, 80, 2.0, 5.2, 0.70, 0.00, 1.00),
    (6, 0.80, 0.30, 58, 2.3, 5.5, 0.50, math.pi / 6, 0.95),
    (5, 0.62, 0.27, 40, 2.6, 5.8, 0.35, 0.30, 0.90),
    (4, 0.46, 0.24, 26, 2.9, 6.1, 0.20, 0.90, 0.85),
]

rng = np.random.default_rng(11)
RINGS, SPOKES = 64, 45
uu = np.linspace(0, 1, RINGS)[None, :, None]
vv = np.linspace(-1, 1, SPOKES)[None, None, :]

pet = {k: [] for k in ("theta", "L", "W", "open", "t0", "t1", "curl", "tint", "delay")}
for li, (n, length, width, opening, t0, t1, curl, az, tint) in enumerate(LAYERS):
    for k in range(n):
        pet["theta"].append(az + 2 * math.pi * k / n + rng.uniform(-0.08, 0.08))
        pet["L"].append(length * rng.uniform(0.95, 1.05))
        pet["W"].append(width)
        pet["open"].append(math.radians(opening))
        pet["t0"].append(t0 + rng.uniform(-0.1, 0.1))
        pet["t1"].append(t1)
        pet["curl"].append(curl)
        pet["tint"].append(tint * rng.uniform(0.8, 1.1))
        pet["delay"].append(BLOW_START + 0.22 * li + rng.uniform(0, 0.35))
pet = {k: np.array(v) for k, v in pet.items()}
N_PETALS = len(pet["theta"])
N_PETAL_POINTS = N_PETALS * RINGS * SPOKES

JITTER = rng.normal(size=(N_PETAL_POINTS, 3)) * np.array([0.6, 0.6, 0.9])
TAGS = rng.integers(0, 10_000, N_PETAL_POINTS)

STOPS = np.array([[0.03, 0.10, 0.62], [0.06, 0.30, 1.00], [0.28, 0.60, 1.00], [0.78, 0.90, 1.00]])
_pos = np.linspace(0, 1, RINGS) * (len(STOPS) - 1)
_i0 = np.minimum(_pos.astype(int), len(STOPS) - 2)
_fr = (_pos - _i0)[:, None]
STRIP_COLOR = STOPS[_i0] * (1 - _fr) + STOPS[_i0 + 1] * _fr
PETAL_COLOR = (STRIP_COLOR[None, :, None, :] * pet["tint"][:, None, None, None] * np.ones((1, 1, SPOKES, 1))).reshape(
    -1, 3
)

OCCLUSION = (
    (0.25 + 0.75 * np.linspace(0, 1, RINGS) ** 0.8)[None, :, None]
    * (1 - 0.35 * np.abs(np.linspace(-1, 1, SPOKES)) ** 3)[None, None, :]
    * np.ones((N_PETALS, 1, 1))
).reshape(-1)

N_SEEDS = 2600
_k = np.arange(N_SEEDS)
SEED_RADIUS = np.sqrt((_k + 0.5) / N_SEEDS)
SEED_ANGLE = _k * 2.39996323  # golden angle
SEED_JITTER = rng.normal(size=(N_SEEDS, 3)) * np.array([0.5, 0.5, 0.9])
SEED_TAGS = rng.integers(0, 10_000, N_SEEDS)
SEED_COLOR = (
    np.array([1.0, 0.85, 0.35]) * (1 - SEED_RADIUS[:, None]) + np.array([1.0, 0.45, 0.08]) * SEED_RADIUS[:, None]
)
SEED_DELAY = BLOW_START + 1.15

CAM_DIR = np.array([0.0, -math.cos(ELEVATION), math.sin(ELEVATION)])
CAM_UP = np.array([0.0, math.sin(ELEVATION), math.cos(ELEVATION)])
BEAM = LAMP / np.linalg.norm(LAMP)
HALFWAY = (BEAM + CAM_DIR) / np.linalg.norm(BEAM + CAM_DIR)
WIND = np.array([1.7, 0.0, 0.75])

# Everything that never changes between frames is concatenated once, not 60 times a second.
ALL_COLOR = np.concatenate([PETAL_COLOR, SEED_COLOR])
ALL_DELAY = np.concatenate([np.repeat(pet["delay"], RINGS * SPOKES), np.full(N_SEEDS, SEED_DELAY)])
ALL_JITTER = np.concatenate([JITTER, SEED_JITTER])
ALL_AO = np.concatenate([OCCLUSION, np.ones(N_SEEDS)])
ALL_TAGS = np.concatenate([TAGS, SEED_TAGS])


def petals(t):
    prog = smooth(pet["t0"], pet["t1"], t)
    alpha = np.radians(6) + (pet["open"] - np.radians(6)) * prog
    phi = alpha[:, None, None] * (0.25 + 0.75 * uu) + (pet["curl"] * prog)[:, None, None] * uu**2
    du = 1 / (RINGS - 1)
    length = pet["L"][:, None, None]
    rho = np.cumsum(np.sin(phi), axis=1) * du * length
    z = np.cumsum(np.cos(phi), axis=1) * du * length
    w = pet["W"][:, None, None] * np.sin(np.pi * uu**1.6) ** 0.7
    off_side = vv * w
    off_normal = 0.55 * vv**2 * w
    radial = 0.04 + rho - off_normal * np.cos(phi)
    zs = z + off_normal * np.sin(phi)
    th = pet["theta"][:, None, None]
    x = radial * np.cos(th) - off_side * np.sin(th)
    y = radial * np.sin(th) + off_side * np.cos(th)
    pts = np.stack(np.broadcast_arrays(x, y, zs), axis=-1)
    n = np.cross(np.gradient(pts, axis=1), np.gradient(pts, axis=2))
    n /= np.linalg.norm(n, axis=-1, keepdims=True) + 1e-9
    return pts.reshape(-1, 3), n.reshape(-1, 3)


def centre(t):
    grow = smooth(3.0, 5.5, t)
    r = SEED_RADIUS * 0.17 * grow
    pts = np.stack([r * np.cos(SEED_ANGLE), r * np.sin(SEED_ANGLE), 0.10 + 0.10 * (1 - SEED_RADIUS**2) * grow], -1)
    n = np.stack([np.cos(SEED_ANGLE) * SEED_RADIUS * 0.7, np.sin(SEED_ANGLE) * SEED_RADIUS * 0.7, np.ones(N_SEEDS)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return pts, n


def rasterize(t, g):
    s = smooth(0.9, 2.6, t) * (1 + 0.02 * math.sin(2 * math.pi * (t - 6) / 2.4) * smooth(6, 6.8, t))
    if s <= 0:
        return None
    pp, pn = petals(t)
    cp, cn = centre(t)
    pos = np.concatenate([pp, cp]) * s
    nrm = np.concatenate([pn, cn])

    yaw = 0.4 + 0.32 * t
    cy, sy_ = math.cos(yaw), math.sin(yaw)
    rot = np.array([[cy, -sy_, 0], [sy_, cy, 0], [0, 0, 1]])
    pos = pos @ rot.T
    nrm = nrm @ rot.T

    tau = np.maximum(0.0, t - ALL_DELAY)
    split = np.maximum(0.0, tau - 0.3)
    pos = pos + WIND * (tau**2)[:, None] * 1.5 + ALL_JITTER * (split**1.5 * 0.9)[:, None]
    pos[:, 2] += 0.1 * np.sin(tau * 5 + ALL_TAGS % 7) * split
    keep = (split == 0) | (ALL_TAGS % 9 == 0)
    fade = np.clip(1 - tau / 1.5, 0, 1) * keep
    flying = split > 0

    # 1) visibility first: only the winning point of each character cell gets shaded
    depth = pos @ CAM_DIR
    k = CAMERA_DISTANCE / np.maximum(CAMERA_DISTANCE - depth, 0.1)  # guarded: never divides by zero
    c, r, inside = project(pos[:, 0] * k, (pos @ CAM_UP) * k, g)
    idx = np.nonzero(inside & (fade > 0))[0]
    used, win = pick_front(r[idx] * g.columns + c[idx], depth[idx], g.rows * g.columns)
    w = idx[win]
    nrm, col, ao, fade, depth = nrm[w], ALL_COLOR[w], ALL_AO[w], fade[w], depth[w]

    # 2) shading
    facing = nrm @ CAM_DIR
    nrm = np.where((facing < 0)[:, None], -nrm, nrm)
    facing = np.abs(facing)
    diff = np.maximum(nrm @ BEAM, 0)
    spec = np.maximum(nrm @ HALFWAY, 0) ** 24
    lum = (0.25 + 0.95 * diff + 0.3 * (1 - facing) ** 2) * (0.35 + 0.65 * ao)
    dof = 0.55 + 0.45 * np.clip((depth + 0.8) / 1.6, 0, 1)
    rgb = (col * lum[:, None] * 1.2 + 0.45 * spec[:, None]) * (dof * fade)[:, None]
    light = np.clip((lum + 0.45 * spec) * dof * fade, 0, 1)
    return scatter(g, used, light, rgb, depth, flying[w], ALL_TAGS[w])


def main(argv=None):
    args = parse_args(NAME, WIDTH, HEIGHT, argv)
    renderer = Renderer(
        args,
        STYLE,
        title=NAME,
        base_size=(WIDTH, HEIGHT),
        font_size=FONT_SIZE,
        scale=SCALE,
        center_y=CENTER_Y,
        duration=DURATION,
        folder="frames3d",
        credit="art by @t91a60",
    )
    renderer.run(lambda t: rasterize(t, renderer.grid))


if __name__ == "__main__":
    main()
