"""Two hands reaching towards each other, rendered as ASCII from creation_ref.png.

renderer from art by @t91a60. Controls: Esc = quit, Space = restart.
Run `python hand.py --help` for options (--record, --fps, --size, ...).

All pixel coordinates below (fingertips, knuckles, pivots) were authored for a
1919x1079 picture. A picture with the same aspect ratio but another size is
supported: every coordinate is scaled by the size ratio.
"""

import math
import os
import sys

import numpy as np

from asciirender import Renderer, Style, parse_args, pick_front, project, scatter, smooth

# isort: split
# pygame must be imported after asciirender, which silences the pygame start-up banner
import pygame

NAME = "hand.py"
WIDTH, HEIGHT = 1280, 720
FONT_SIZE = 7
PAUSE = 10.0
SCALE = 215
CENTER_Y = 0.50
CAMERA_DISTANCE = 4.2
LAMP = np.array([-0.5, 0.75, 0.45])
ARRIVAL, REACH_TIME = 4.6, 5.6
TOUCH = REACH_TIME + PAUSE
BLAST = TOUCH + 0.9
DURATION = BLAST + 2.6

IMAGE_NAME = "creation_ref.png"
REF_W, REF_H = 1919, 1079  # picture the coordinates below were authored for
PIXELS = 270  # picture pixels per world unit (at REF_W)
BULGE = 0.32
ADAM_TIP, GOD_TIP = (860, 595), (1070, 575)
# (side, knuckle, tip, half width) in reference-picture pixels
FINGERS = [
    (0, (796, 582), (866, 598), 22),
    (0, (772, 592), (772, 665), 40),
    (0, (681, 598), (681, 665), 44),
    (1, (1215, 575), (1060, 577), 30),
    (1, (1248, 705), (1248, 825), 46),
    (1, (1328, 722), (1328, 812), 28),
]
POINTERS = (0, 3)  # indices into FINGERS whose tips the sparks follow

ADAM_STOPS = [
    (89, 61, 43),
    (108, 79, 59),
    (122, 91, 68),
    (137, 105, 82),
    (160, 128, 105),
    (178, 147, 126),
    (189, 158, 138),
    (198, 168, 148),
    (211, 184, 166),
]
GOD_STOPS = [
    (103, 75, 58),
    (121, 94, 76),
    (135, 108, 88),
    (149, 121, 101),
    (163, 135, 115),
    (179, 151, 132),
    (194, 166, 149),
    (204, 177, 160),
    (214, 187, 171),
]
SPARK_STOPS = [(255, 190, 110), (255, 235, 200), (255, 250, 240)]
HOT = np.array([1.0, 0.95, 0.86])
SPARKS = 500

STYLE = Style(
    ramp=".:;-=+*xo%#&@",
    glitch="01<>{}[]#$%&*+=?!ABXZ",
    message="creation ",
    typed="genesis()",
    msg_threshold=0.97,
    edge_jump=(0.28, 1.8),
    edge_gain=1.15,
    edge_add=0.0,
    glitch_until=REACH_TIME,
    text_color=(255, 236, 210),
    glitch_tint=(1.0, 0.8, 0.62),
    type_end=0.9,
    type_span=0.6,
    glitch_end=1.3,
    blink_from=DURATION - 0.6,
    blend=0.4,
)


def rotz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def rotx(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def roty(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def skin_ramp(stops, n=256):
    pos = np.concatenate([[0.0], np.linspace(0.15, 1.0, len(stops))])
    palette = np.concatenate([[[0, 0, 0]], np.array(stops) / 255])
    x = np.linspace(0, 1, n)
    return np.stack([np.interp(x, pos, palette[:, i]) for i in range(3)], -1)


SKIN = np.stack([skin_ramp(ADAM_STOPS), skin_ramp(GOD_STOPS), skin_ramp(SPARK_STOPS)])


def box_blur(a, rx, ry):
    p = np.pad(a, ((ry, ry), (rx, rx)), mode="edge")
    c = np.zeros((p.shape[0] + 1, p.shape[1] + 1))
    c[1:, 1:] = p.cumsum(0).cumsum(1)
    return (
        c[2 * ry + 1 :, 2 * rx + 1 :]
        - c[: -2 * ry - 1, 2 * rx + 1 :]
        - c[2 * ry + 1 :, : -2 * rx - 1]
        + c[: -2 * ry - 1, : -2 * rx - 1]
    ) / ((2 * rx + 1) * (2 * ry + 1))


def bend(v, a, b):
    ca, sa, cb, sb = np.cos(a), np.sin(a), np.cos(b), np.sin(b)
    lifted = v[..., 1] * cb - v[..., 2] * sb
    return np.stack([v[..., 0] * ca - lifted * sa, v[..., 0] * sa + lifted * ca, v[..., 1] * sb + v[..., 2] * cb], -1)


def find_image():
    here = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, IMAGE_NAME)
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"{IMAGE_NAME} not found next to the script ({path}). "
            f"When building an exe, bundle it with --add-data (see build.bat)."
        )
    return path


class Hands:
    """Point cloud of the two hands (built from the picture) plus their animation."""

    def __init__(self, path):
        ink = pygame.surfarray.array3d(pygame.image.load(path)).transpose(1, 0, 2).mean(-1) / 255
        pic_h, pic_w = ink.shape
        s = pic_w / REF_W
        if abs(pic_h / REF_H - s) > 0.02 * s:
            raise ValueError(
                f"{path}: expected a {REF_W}x{REF_H} picture (or the same aspect ratio), got {pic_w}x{pic_h}"
            )

        def px(v):  # integer pixel radius scaled to this picture
            return max(1, int(round(v * s)))

        self.pic_w, self.pic_h, self.pixels = pic_w, pic_h, PIXELS * s
        density = box_blur(ink, px(3), px(6))
        mask = density > 0.05
        if not mask.any():
            raise ValueError(f"{path}: the picture has no bright pixels to build the hands from")
        shading = np.clip(box_blur(ink, px(4), px(10)) / np.percentile(density[mask], 97), 0, 1) ** 0.8
        ramp_px = 220 * s
        shading *= smooth(0, ramp_px, np.arange(pic_w)) * smooth(0, ramp_px, pic_w - np.arange(pic_w))
        puff = box_blur(box_blur(mask.astype(float), px(12), px(12)), px(12), px(12))
        relief = np.sqrt(np.clip(puff, 0, 1)) * mask * BULGE
        gy, gx = np.gradient(relief)
        normal = np.stack([-gx * self.pixels, gy * self.pixels, np.ones_like(relief)], -1)
        normal /= np.linalg.norm(normal, axis=-1, keepdims=True)

        ys, xs = np.nonzero(mask[:: px(3), :: px(2)])
        ys, xs = ys * px(3), xs * px(2)
        middle = (ADAM_TIP[0] + GOD_TIP[0]) / 2 * s
        order = np.argsort(xs > middle, kind="stable")
        ys, xs = ys[order], xs[order]
        god = xs > middle
        n_adam = int((~god).sum())
        self.sides = (slice(0, n_adam), slice(n_adam, len(xs)))

        self.points = np.concatenate([self.world(xs, ys), relief[ys, xs][:, None]], -1)
        self.normals = normal[ys, xs]
        shade = shading[ys, xs]
        self.pivots = np.array([[*self.world(0, 750 * s), 0.0], [*self.world(pic_w, 420 * s), 0.0]])
        self.fingertips = np.array(
            [[*self.world(ADAM_TIP[0] * s, ADAM_TIP[1] * s), 0.05], [*self.world(GOD_TIP[0] * s, GOD_TIP[1] * s), 0.05]]
        )

        self.finger_points = []
        taken = np.zeros(len(xs), bool)
        for i, (side, knuckle, tip, half) in enumerate(FINGERS):
            knuckle = (knuckle[0] * s, knuckle[1] * s)
            tip = (tip[0] * s, tip[1] * s)
            axis = np.subtract(tip, knuckle, dtype=float)
            length = np.linalg.norm(axis)
            axis /= length
            along = (xs - knuckle[0]) * axis[0] + (ys - knuckle[1]) * axis[1]
            across = (xs - knuckle[0]) * axis[1] - (ys - knuckle[1]) * axis[0]
            inside = (
                (god == bool(side)) & ~taken & (along >= 0) & (along <= 1.25 * length) & (np.abs(across) <= half * s)
            )
            taken |= inside
            if inside.sum() <= 50:
                raise ValueError(
                    f"{path}: finger #{i} region found only {int(inside.sum())} points. "
                    f"The picture does not match the one the finger coordinates were made for."
                )
            self.finger_points.append(
                (np.nonzero(inside)[0], np.clip(along[inside] / length, 0, 1), np.array([*self.world(*knuckle), 0.0]))
            )

        rng = np.random.default_rng(11)
        self.spark_dirs = rng.normal(size=(SPARKS, 3))
        self.spark_dirs /= np.linalg.norm(self.spark_dirs, axis=1, keepdims=True)
        self.spark_radii = np.abs(rng.normal(size=SPARKS)) * 0.5
        self.who = np.concatenate([god.astype(int), np.full(SPARKS, 2)])
        self.hand_count, self.total = len(self.points), len(self.who)
        self.brightness = np.concatenate([shade, np.ones(SPARKS)])
        self.spark_normals = np.tile([0.0, 0.0, 1.0], (SPARKS, 1))
        self.tags = rng.integers(0, 10_000, self.total)
        self.jitter = rng.normal(size=(self.total, 3)) * np.array([0.8, 0.8, 0.6])

        self.beam = LAMP / np.linalg.norm(LAMP)
        self.halfway = (self.beam + [0.0, 0.0, 1.0]) / np.linalg.norm(self.beam + [0.0, 0.0, 1.0])

    def world(self, x, y):
        return np.stack(
            [(np.asarray(x) - self.pic_w / 2) / self.pixels, (self.pic_h / 2 - np.asarray(y)) / self.pixels], -1
        )

    # ---------------------------------------------------------------- animation
    @staticmethod
    def finger_pose(t, reach):
        hold = float(smooth(REACH_TIME, REACH_TIME + 1.0, t)) * (1 - float(smooth(TOUCH, TOUCH + 0.5, t)))
        pulse_adam = max(0.0, math.sin(2 * math.pi * (t - REACH_TIME) / 4.4)) ** 3 * hold
        pulse_god = max(0.0, math.sin(2 * math.pi * (t - REACH_TIME - 2.2) / 4.4)) ** 3 * hold
        final = float(smooth(TOUCH, TOUCH + 0.9, t))

        def sway(phase):
            return 0.05 * math.sin(t * 1.3 + phase)

        return [
            (-0.20 + 0.32 * reach + 0.10 * pulse_adam + 0.08 * final, 0.0),
            (-0.14 + 0.20 * reach + sway(0.0), -0.18 * (1 - reach)),
            (-0.08 + 0.10 * reach + sway(1.5), -0.10 * (1 - reach)),
            (0.75 * (1 - reach) + 0.12 * pulse_god - 0.05 * final, 0.0),
            (0.16 * (1 - reach) - sway(3.0), 0.12 * (1 - reach)),
            (0.10 * (1 - reach) - sway(4.5), 0.0),
        ]

    def curl(self, t, reach):
        moved, turned, tips = self.points.copy(), self.normals.copy(), self.fingertips.copy()
        fingers = zip(self.finger_points, self.finger_pose(t, reach), strict=True)
        for i, ((idx, w, knuckle), (a, b)) in enumerate(fingers):
            moved[idx] = bend(self.points[idx] - knuckle, a * w, b * w) + knuckle
            turned[idx] = bend(self.normals[idx], a * w, b * w)
            if i in POINTERS:
                side = POINTERS.index(i)
                tips[side] = bend(self.fingertips[side] - knuckle, a, b) + knuckle
        return moved, turned, tips

    @staticmethod
    def spark_level(t):
        build = float(smooth(REACH_TIME, REACH_TIME + 2.5, t)) * (0.45 + 0.2 * math.sin(t * 7.3) * math.sin(t * 3.1))
        flare = 2.5 * float(smooth(TOUCH + 0.3, BLAST, t))
        return (build + flare) * (1 - float(smooth(BLAST, BLAST + 0.8, t)))

    @staticmethod
    def orbit(t):
        yaw = -0.4 * (1 - float(smooth(1.0, 6.0, t))) + 0.28 * math.sin(2 * math.pi * (t - 6) / 16) * float(
            smooth(5.0, 7.5, t)
        )
        pitch = 0.10 * math.sin(t * 0.23)
        return rotx(pitch) @ roty(yaw)

    def scene(self, t):
        total, hand_count = self.total, self.hand_count
        reach = float(smooth(2.4, REACH_TIME, t))
        slide = 4.5 * (1 - float(smooth(1.0, ARRIVAL, t)))
        close = 0.22 * float(smooth(TOUCH, TOUCH + 0.9, t))
        moves = [
            (-0.05 * (1 - reach) + 0.010 * math.sin(t * 0.9), [-slide + close, 0.02 * math.sin(t * 1.1), 0]),
            (0.04 * (1 - reach) + 0.008 * math.sin(t * 0.8 + 1), [slide - close, 0.02 * math.sin(t + 2), 0]),
        ]
        moved, turned, bent_tips = self.curl(t, reach)
        pos, nrm, tips = np.empty((total, 3)), np.empty((total, 3)), np.empty((2, 3))
        for side, (angle, shift) in enumerate(moves):
            rotation, part, pivot = rotz(angle), self.sides[side], self.pivots[side]
            pos[part] = (moved[part] - pivot) @ rotation.T + (pivot + shift)
            nrm[part] = turned[part] @ rotation.T
            tips[side] = (bent_tips[side] - pivot) @ rotation.T + pivot + shift
        centre = tips.mean(0)
        level = self.spark_level(t)
        size = 0.07 * (1 + 6 * float(smooth(TOUCH + 0.3, BLAST, t)) + 14 * float(smooth(BLAST, BLAST + 0.8, t)))
        twinkle = np.random.default_rng(int(t * 24)).random(SPARKS)
        pos[hand_count:] = centre + self.spark_dirs * (self.spark_radii * twinkle * size)[:, None]
        nrm[hand_count:] = self.spark_normals

        fade = np.full(total, float(smooth(1.0, 1.6, t)))
        flying = np.zeros(total, bool)
        if t > BLAST:
            delay = BLAST + 0.10 * np.abs(pos[:, 0] - centre[0])
            tau = np.maximum(0.0, t - delay)
            split = np.maximum(0.0, tau - 0.08)
            out = np.stack([np.sign(pos[:, 0] - centre[0]), np.full(total, 0.3), np.full(total, 0.35)], -1)
            pos = pos + out * (tau**2)[:, None] * 1.4 + self.jitter * (split**1.4 * 0.6)[:, None]
            fade = np.clip(1 - tau / 1.4, 0, 1) * ((split == 0) | (self.tags % 5 == 0))
            flying = split > 0
        fade[-SPARKS:] = np.clip(level * 3, 0, 1)
        flying[-SPARKS:] = True

        rotation = self.orbit(t)
        zoom = 1 + 0.10 * float(smooth(REACH_TIME, BLAST, t))
        return ((pos - centre) * zoom) @ rotation.T, nrm @ rotation.T, fade, flying, level, zoom

    # ---------------------------------------------------------------- rendering
    def rasterize(self, t, g):
        pos, nrm, fade, flying, level, zoom = self.scene(t)
        depth = pos[:, 2]
        k = CAMERA_DISTANCE / np.maximum(CAMERA_DISTANCE - depth, 0.1)
        c, r, inside = project(pos[:, 0] * k, pos[:, 1] * k, g)
        ok = (nrm[:, 2] > -0.05) & (fade > 0) & (depth < CAMERA_DISTANCE - 0.3) & inside
        idx = np.nonzero(ok)[0]
        used, win = pick_front(r[idx] * g.columns + c[idx], depth[idx], g.rows * g.columns)
        winners = idx[win]

        p, nrm, fade, depth = pos[winners], nrm[winners], fade[winners], depth[winners]
        facing = np.abs(nrm[:, 2])
        radius = np.linalg.norm(p, axis=1)
        spot = 1 / (1 + (radius / 3.2) ** 4)
        glow = level * 0.9 / (1 + (radius / zoom / 0.25) ** 2)
        glow[winners >= self.hand_count] = level * 1.4
        key = np.clip((nrm @ self.beam + 0.3) / 1.3, 0, 1)
        spec = np.maximum(nrm @ self.halfway, 0) ** 30
        rim = (1 - facing) ** 3
        s = (self.brightness[winners] * (0.55 + 0.85 * key) + 0.25 * rim + 0.2 * spec) * spot + glow
        base = SKIN[self.who[winners], (np.clip(s, 0, 1) * 255).astype(int)]
        rgb = (base + np.clip(s - 1, 0, 1)[:, None] * HOT) * fade[:, None]
        light = np.clip(s, 0, 1) * fade
        return scatter(g, used, light, rgb, depth, flying[winners], self.tags[winners])


def main(argv=None):
    args = parse_args(NAME, WIDTH, HEIGHT, argv)
    try:  # build the point cloud first: a bad picture must not leave an empty window behind
        hands = Hands(find_image())
    except (OSError, ValueError, pygame.error) as e:
        sys.exit(f"error: {e}")
    renderer = Renderer(
        args,
        STYLE,
        title=NAME,
        base_size=(WIDTH, HEIGHT),
        font_size=FONT_SIZE,
        scale=SCALE,
        center_y=CENTER_Y,
        duration=DURATION,
        folder="frames_hand",
        credit="renderer from art by @t91a60",
    )
    renderer.run(lambda t: hands.rasterize(t, renderer.grid))


if __name__ == "__main__":
    main()
