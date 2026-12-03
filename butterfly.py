"""Butterfly hatching from a cracking shell, rendered as ASCII.

art by @t91a60. Controls: Esc = quit, Space = restart.
Run `python butterfly.py --help` for options (--record, --fps, --size, ...).
"""

import math

import numpy as np

from asciirender import Renderer, Style, parse_args, pick_front, project, scatter, smooth

NAME = "butterfly.py"
WIDTH, HEIGHT = 960, 760
FONT_SIZE = 10
PAUSE = 10.0  # extra time the finished butterfly rests before lift-off
DURATION = 10.0 + PAUSE
SCALE = 265
CENTER_Y = 0.50  # fraction of the window height
CAMERA_DISTANCE = 5.0
LAMP = np.array([-0.5, 0.6, 0.75])
CRACK, HATCH, OPEN_END, LIFTOFF = 2.9, 3.3, 5.6, 7.7 + PAUSE

STYLE = Style(
    ramp=".:;=+*xo%#&@",
    glitch="01<>{}[]#$%&*+=?!ABXZ",
    message="become ",
    typed="metamorphose()",
    msg_threshold=0.80,
    edge_jump=(0.28, 1.8),
    edge_gain=1.25,
    edge_add=[0.22, 0.08, 0.14],
    glitch_until=OPEN_END,
    text_color=(220, 230, 255),
    glitch_tint=(1.0, 0.6, 0.75),
    type_end=1.0,
    type_span=0.6,
    glitch_end=1.4,
    blink_from=9.4 + PAUSE,
    bloom_wide=2,
)

rng = np.random.default_rng(11)


def smooth_curve(keys, x):
    """Cubic Hermite interpolation through (x, y) key points."""
    xs, ys = np.array(keys, float).T
    i = np.clip(np.searchsorted(xs, x) - 1, 0, len(xs) - 2)
    slope = np.gradient(ys, xs)
    h = xs[i + 1] - xs[i]
    s = (x - xs[i]) / h
    return (
        (2 * s**3 - 3 * s**2 + 1) * ys[i]
        + (s**3 - 2 * s**2 + s) * h * slope[i]
        + (3 * s**2 - 2 * s**3) * ys[i + 1]
        + (s**3 - s**2) * h * slope[i + 1]
    )


FORE_WING = [
    (-14, 0.82),
    (-4, 0.90),
    (10, 0.95),
    (24, 1.12),
    (36, 1.33),
    (43, 1.36),
    (50, 1.16),
    (58, 0.72),
    (66, 0.10),
]
HIND_WING = [
    (-88, 0.12),
    (-78, 0.62),
    (-66, 0.88),
    (-54, 0.97),
    (-42, 0.96),
    (-28, 0.90),
    (-12, 0.78),
    (4, 0.55),
    (14, 0.30),
]
RINGS, SPOKES = 84, 130
WING_STOPS = np.array([[0.40, 0.02, 0.22], [0.90, 0.06, 0.42], [1.00, 0.32, 0.66], [1.00, 0.76, 0.90]])


def build_wing(keys, veins, spot_row):
    angle = np.linspace(keys[0][0], keys[-1][0], SPOKES)
    v = np.linspace(0, 1, SPOKES)[None, :]
    u = np.linspace(0, 1, RINGS)[:, None]
    r = np.maximum(smooth_curve(keys, angle), 0.05)
    r = r * (1 + 0.022 * np.cos(v[0] * math.pi * 2 * veins))
    rad = u * r[None, :]
    a = np.radians(angle)[None, :]
    lat, fwd = rad * np.cos(a), rad * np.sin(a)
    cu = u * np.ones_like(v)
    s = np.clip(cu * 1.15, 0, 1) * (len(WING_STOPS) - 1)
    i = np.minimum(s.astype(int), len(WING_STOPS) - 2)
    f = (s - i)[..., None]
    col = WING_STOPS[i] * (1 - f) + WING_STOPS[i + 1] * f
    ao = 0.45 + 0.55 * cu**0.6
    edge = smooth(0.80, 0.88, cu + 0.10 * smooth(0.72, 1.0, v) + 0.015 * np.cos(v * math.pi * 2 * veins))
    cell = (v * veins) % 1
    phase = np.abs(cell - 0.5)
    gap = np.minimum(cell, 1 - cell)
    vein = ((gap * rad < 0.0035 * veins) & (cu > 0.22)).astype(float)
    dark = np.maximum(edge, vein * 0.72)
    col = col * (1 - dark[..., None]) + np.array([0.32, 0.02, 0.18]) * dark[..., None]
    ao = ao * (1 - 0.5 * dark)
    spot = (np.abs(cu - spot_row) < 0.026) & (phase < 0.20)
    col[spot] = [1.0, 0.97, 0.88]
    ao[spot] = 1.25
    return lat, fwd, cu, v * np.ones_like(cu), col, ao


WINGS = [build_wing(FORE_WING, 8, 0.91), build_wing(HIND_WING, 7, 0.91)]

# Body
BODY_U, BODY_V = 120, 60
body_y = np.linspace(-0.46, 0.36, BODY_U)
body_r = np.interp(
    body_y,
    [-0.46, -0.40, -0.25, -0.08, -0.02, 0.10, 0.20, 0.235, 0.27, 0.32, 0.36],
    [0.005, 0.030, 0.050, 0.042, 0.050, 0.075, 0.058, 0.035, 0.052, 0.045, 0.005],
)
body_a = np.linspace(0, 2 * math.pi, BODY_V)
BODY = np.stack(
    np.broadcast_arrays(body_r[:, None] * np.cos(body_a), body_y[:, None], body_r[:, None] * np.sin(body_a)), -1
)
BODY_COLOR = (
    np.array([0.75, 0.48, 0.16])
    * (0.65 + 0.35 * np.sin(body_y * 80) ** 2)[:, None, None]
    * np.ones((BODY_U, BODY_V, 1))
)

# Antennae
ANT_POINTS = 260
ant_q = np.linspace(0, 1, ANT_POINTS)
ANT = np.concatenate(
    [
        np.stack([sd * (0.02 + 0.24 * ant_q**1.3), 0.33 + 0.42 * ant_q, 0.04 + 0.10 * ant_q - 0.07 * ant_q**3], -1)
        for sd in (-1, 1)
    ]
)
ANT_COLOR = np.tile(np.array([1.0, 0.78, 0.35]) * (0.65 + 0.5 * (ant_q > 0.93))[:, None], (2, 1))

# Shell
SHELL_U, SHELL_V = 150, 170
shell_y = np.linspace(-0.62, 0.62, SHELL_U)
shell_r = smooth_curve(
    [(-0.62, 0.01), (-0.5, 0.11), (-0.25, 0.22), (0.05, 0.30), (0.25, 0.28), (0.42, 0.17), (0.54, 0.06), (0.62, 0.015)],
    shell_y,
)
shell_a = np.linspace(-math.pi, math.pi, SHELL_V)
ridge = (1 + 0.07 * np.cos(shell_a * 6))[None, :] * (1 + 0.05 * np.sin(shell_y * 34) * (shell_y < 0.08))[:, None]
SHELL = np.stack(
    np.broadcast_arrays(
        shell_r[:, None] * ridge * np.sin(shell_a), shell_y[:, None], shell_r[:, None] * ridge * np.cos(shell_a)
    ),
    -1,
).copy()
shell_k = np.linspace(0, 1, SHELL_U)[:, None, None]
SHELL_COLOR = (np.array([0.62, 0.04, 0.32]) * (1 - shell_k) + np.array([1.0, 0.62, 0.84]) * shell_k) * np.ones(
    (SHELL_U, SHELL_V, 1)
)
gold = (np.abs(shell_y - 0.27) < 0.02)[:, None] & (np.cos(shell_a * 12) > 0.1)[None, :]
SHELL_COLOR[gold] = [1.0, 0.75, 0.2]
zig = 0.16 * np.sign(np.sin(shell_y * 31)) * np.abs(np.sin(shell_y * 15.5))
SEAM = np.abs(shell_a[None, :] + zig[:, None]) / math.pi
SHELL_DELAY = (HATCH + 0.85 * SEAM + 0.25 * (0.62 - shell_y[:, None]) / 1.24).reshape(-1)
N_SHELL = SHELL_U * SHELL_V
SHELL_JITTER = rng.normal(size=(N_SHELL, 3)) * np.array([0.8, 0.8, 0.6])
SHELL_TAGS = rng.integers(0, 10_000, N_SHELL)
SHELL_OUT = SHELL.reshape(-1, 3) * np.array([1.0, 0.25, 1.0])

N_BODY = 4 * RINGS * SPOKES + BODY_U * BODY_V + 2 * ANT_POINTS
BODY_TAGS = rng.integers(0, 10_000, N_BODY)
BODY_JITTER = rng.normal(size=(N_BODY, 3))


def normals(p):
    n = np.cross(np.gradient(p, axis=0), np.gradient(p, axis=1))
    return (n / (np.linalg.norm(n, axis=-1, keepdims=True) + 1e-9)).reshape(-1, 3)


SHELL_NORMALS = normals(SHELL)
SHELL_NORMALS = np.where(np.sum(SHELL_NORMALS * SHELL_OUT, axis=1, keepdims=True) < 0, -SHELL_NORMALS, SHELL_NORMALS)


def flap_angle(t):
    a = 87 - 69 * smooth(HATCH + 0.45, OPEN_END, t)
    a += (
        7
        * math.sin(2 * math.pi * (t - OPEN_END) / 1.8)
        * smooth(5.5, 6.2, t)
        * (1 - smooth(LIFTOFF - 0.5, LIFTOFF - 0.2, t))
    )
    beat = smooth(LIFTOFF - 0.45, LIFTOFF, t)
    a += beat * (14 - 48 * math.cos(2 * math.pi * (t - LIFTOFF + 0.45) / 0.62))
    return math.radians(float(a))


def butterfly(t):
    grow = float(smooth(HATCH + 0.1, OPEN_END - 0.2, t))
    size = 0.15 + 0.85 * grow
    crumple = (1 - grow) ** 1.4
    points, norms, colors, shadows = [], [], [], []
    for wi, (lat, fwd, cu, vv, col, ao) in enumerate(WINGS):
        f = flap_angle(t - 0.025 * wi)
        tip_angle = flap_angle(t - 0.025 * wi - 0.09)
        angle = f + (tip_angle - f) * cu**1.5
        x = lat * size
        wob = crumple * 0.10 * np.sin(vv * 21 + cu * 9) * cu
        bow = 0.10 * np.sin(cu * math.pi) * grow + 0.012 * np.cos(vv * 40) * cu + wob
        lift = 0.018 if wi == 0 else -0.018
        for sd in (-1, 1):
            px = sd * (0.045 + x * np.cos(angle) - bow * np.sin(angle))
            pz = 0.02 + lift + x * np.sin(angle) + bow * np.cos(angle)
            py = 0.08 - 0.06 * wi + fwd * size
            p = np.stack([px, py, pz], -1)
            points.append(p.reshape(-1, 3))
            norms.append(normals(p))
            colors.append(col.reshape(-1, 3))
            shadows.append(ao.reshape(-1))
    points += [BODY.reshape(-1, 3), ANT * (0.5 + 0.5 * grow) + np.array([0, 0.165 * (1 - grow), 0])]
    norms += [normals(BODY), np.tile([0.0, 0.0, 1.0], (2 * ANT_POINTS, 1))]
    colors += [BODY_COLOR.reshape(-1, 3), ANT_COLOR]
    shadows += [np.full(BODY_U * BODY_V, 0.9), np.full(2 * ANT_POINTS, 1.0)]
    return np.concatenate(points), np.concatenate(norms), np.concatenate(colors), np.concatenate(shadows)


def rot(yaw, pitch, roll):
    c, s = math.cos(yaw), math.sin(yaw)
    ry = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    c, s = math.cos(pitch), math.sin(pitch)
    rx = np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    c, s = math.cos(roll), math.sin(roll)
    rz = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    return rz @ rx @ ry


BEAM = LAMP / np.linalg.norm(LAMP)
VIEW = np.array([0.0, 0.0, 1.0])
HALFWAY = (BEAM + VIEW) / np.linalg.norm(BEAM + VIEW)
WIND = np.array([0.9, 0.5, 0.35])


def scene(t):
    parts = []
    if 1.0 < t < HATCH + 3.0:
        s = float(smooth(1.05, 2.5, t))
        shiver = 0.05 * math.sin(t * 46) * float(smooth(2.5, HATCH, t)) * (1 - float(smooth(HATCH, HATCH + 0.4, t)))
        rotation = rot(-0.9 + 0.95 * float(smooth(1.0, HATCH + 0.2, t)), 0.08, shiver)
        tau = np.maximum(0.0, t - SHELL_DELAY)
        split = np.maximum(0.0, tau - 0.12)
        pos = SHELL.reshape(-1, 3) * s + SHELL_OUT * (tau * 1.5)[:, None]
        pos = pos @ rotation.T + WIND * (tau**2)[:, None] + SHELL_JITTER * (split**1.4 * 0.45)[:, None]
        keep = (split == 0) | (SHELL_TAGS % 4 == 0)
        fade = np.clip(1 - tau / 1.0, 0, 1) * keep
        g = float(smooth(CRACK - 0.3, HATCH + 0.1, t))
        glow = np.exp(-((SEAM.reshape(-1) / (0.02 + 0.13 * g)) ** 2)) * g
        col = SHELL_COLOR.reshape(-1, 3) * (1 - glow[:, None]) + np.array([1.0, 0.88, 0.95]) * glow[:, None]
        parts.append((pos, SHELL_NORMALS @ rotation.T, col, 0.9 + glow, fade, split > 0, SHELL_TAGS, glow))
    if HATCH < t < 9.45 + PAUSE:
        p, n, c, a = butterfly(t)
        b = float(smooth(OPEN_END, 6.3, t)) * (1 - float(smooth(LIFTOFF - 0.4, LIFTOFF, t)))
        p = p * (1 + 0.015 * math.sin(2 * math.pi * (t - 6) / 2.4) * b)
        out = float(smooth(HATCH, OPEN_END, t))
        fly = float(np.clip((t - LIFTOFF) / 1.25, 0, 1.6))
        yaw = 0.75 - 1.25 * float(smooth(HATCH, 7.4, t)) + 0.45 * float(smooth(7.3 + PAUSE, 8.6 + PAUSE, t))
        pitch = -0.08 - 0.42 * out + 0.62 * float(smooth(LIFTOFF - 0.2, LIFTOFF + 1.0, t))
        rotation = rot(yaw, pitch, 0.10 * math.sin(t * 1.3) * out - 0.18 * float(smooth(LIFTOFF, LIFTOFF + 0.8, t)))
        hover = 0.035 * math.sin(t * 2.4) * out
        pos = p @ rotation.T + np.array([0.05 * math.sin(fly * 4), hover - 0.12 * math.sin(min(fly, 1) * math.pi), 0])
        pos[:, 2] += 4.55 * fly**2.2
        tau = max(0.0, t - (LIFTOFF + 0.95))
        pos = pos + BODY_JITTER * np.array([0.22, 0.22, 0.35]) * tau**1.2 * 1.5
        fade = np.full(N_BODY, float(smooth(HATCH, HATCH + 0.5, t)) * (1 - float(smooth(8.95 + PAUSE, 9.4 + PAUSE, t))))
        fade *= 100 - 72 * float(smooth(8.6 + PAUSE, 9.1 + PAUSE, t)) > (BODY_TAGS % 100)
        flying = float(smooth(LIFTOFF + 0.65, LIFTOFF + 1.05, t)) > (BODY_TAGS % 1000) / 1000
        parts.append((pos, n @ rotation.T, c, a, fade, flying, BODY_TAGS, np.zeros(N_BODY)))
    return parts


def rasterize(t, g):
    parts = scene(t)
    if not parts:
        return None
    pos, nrm, col, ao, fade, flying, pid, glow = [np.concatenate(x) for x in zip(*parts, strict=True)]
    depth = pos[:, 2]

    # 1) visibility first: only the winning point of each character cell gets shaded
    near = depth < CAMERA_DISTANCE - 0.12
    k = CAMERA_DISTANCE / np.maximum(CAMERA_DISTANCE - depth, 0.1)
    c, r, inside = project(pos[:, 0] * k, pos[:, 1] * k, g)
    idx = np.nonzero(near & inside & (fade > 0))[0]
    used, win = pick_front(r[idx] * g.columns + c[idx], depth[idx], g.rows * g.columns)
    w = idx[win]
    nrm, col, ao, fade, glow, depth = nrm[w], col[w], ao[w], fade[w], glow[w], depth[w]

    # 2) shading
    facing = nrm[:, 2]
    nrm = np.where((facing < 0)[:, None], -nrm, nrm)
    facing = np.abs(facing)
    diff = np.maximum(nrm @ BEAM, 0)
    spec = np.maximum(nrm @ HALFWAY, 0) ** 22
    lum = (0.25 + 0.95 * diff + 0.3 * (1 - facing) ** 2) * (0.25 + 0.75 * ao) + 0.6 * glow
    dof = 0.55 + 0.45 * np.clip((depth + 0.8) / 1.6, 0, 1)
    shift = (1 - facing)[:, None] ** 2 * np.array([0.10, -0.02, 0.22])
    sheen = (0.45 * spec * np.clip(ao, 0, 1))[:, None]
    rgb = ((col + shift * col[:, 0:1]) * lum[:, None] * 1.2 + sheen) * (dof * fade)[:, None]
    light = np.clip((lum * (0.35 + 0.65 * col.max(1)) + 0.45 * spec * ao) * dof * fade, 0, 1)
    return scatter(g, used, light, rgb, depth, flying[w], pid[w])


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
        folder="frames",
        credit="art by @t91a60",
    )
    renderer.run(lambda t: rasterize(t, renderer.grid))


if __name__ == "__main__":
    main()
