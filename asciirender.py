"""Shared ASCII 3D renderer used by butterfly.py, flower.py and hand.py.

Each art script only describes its scene (points, normals, colours); everything
else lives here: CLI, window/font setup, z-buffering, edge detection, glitch
effects, glyph cache, bloom, live loop and frame recording.

Importing this module opens no window and writes no files (its only side effect is
setting PYGAME_HIDE_SUPPORT_PROMPT=1 so pygame does not print its banner). The window
is created when a Renderer is instantiated.
"""

from __future__ import annotations

import argparse
import glob
import os
import sys
import time
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Callable, Optional

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import numpy as np  # noqa: E402
import pygame  # noqa: E402

EDGE_CHARS = "-/|\\"
MONO_FONTS = "consolas,menlo,dejavusansmono,liberationmono,couriernew"
GLYPH_CACHE_MAX = 8192
LIVE_FPS_CAP = 60
TYPE_START = 0.3  # seconds before the "typed" intro text starts
MAX_SIZE = 8192  # largest accepted window side (px); bigger values only exhaust memory
MAX_FPS = 1000  # largest accepted --fps for --record
MAX_FONT_SIZE = 128
MIN_COLUMNS, MIN_ROWS = 16, 8  # smaller character grids cannot show the scenes (e.g. a huge --font-size)
FRAME_GLOB = "f_*.png"

# What a scene's rasterize(t) returns: (light, rgb, depth, flying, pid) grids, or None for an empty frame.
Frame = tuple  # of np.ndarray
Rasterizer = Callable[[float], Optional[Frame]]


def smooth(a: float, b: float, x):
    """Smoothstep from 0 (x <= a) to 1 (x >= b)."""
    k = np.clip((x - a) / (b - a), 0.0, 1.0)
    return k * k * (3 - 2 * k)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def parse_args(name: str, width: int, height: int, argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog=name, description=f"{name}: animated 3D scene rendered as ASCII.")
    p.add_argument(
        "--record", action="store_true", help="render one loop to numbered PNG frames instead of opening a live window"
    )
    p.add_argument(
        "--fps",
        type=int,
        default=60,
        help=f"frame rate used by --record (1-{MAX_FPS}, default: 60; the original scripts used 1000)",
    )
    p.add_argument(
        "--size", default=f"{width}x{height}", metavar="WxH", help=f"window size (default: {width}x{height})"
    )
    p.add_argument("--font-size", type=int, default=None, help="glyph size in px (smaller = denser)")
    p.add_argument("--font", default=None, metavar="TTF", help="path to a monospaced .ttf (bold is applied)")
    p.add_argument("--out", default=None, metavar="DIR", help="output folder for --record")
    p.add_argument("--force", action="store_true", help="allow --record to overwrite frames in an existing folder")
    p.add_argument("--no-bloom", action="store_true", help="disable the glow pass (faster)")
    p.add_argument(
        "--selftest",
        action="store_true",
        help="render a few frames off-screen and exit with status 0 if everything works",
    )
    args = p.parse_args(argv)
    try:
        w, h = (int(v) for v in args.size.lower().split("x"))
    except ValueError:
        p.error("--size must look like 960x760")
    if w < 200 or h < 200:
        p.error("--size must be at least 200x200")
    if w > MAX_SIZE or h > MAX_SIZE:
        p.error(f"--size must be at most {MAX_SIZE}x{MAX_SIZE}")
    if not 1 <= args.fps <= MAX_FPS:
        p.error(f"--fps must be between 1 and {MAX_FPS}")
    if args.font_size is not None and not 4 <= args.font_size <= MAX_FONT_SIZE:
        p.error(f"--font-size must be between 4 and {MAX_FONT_SIZE}")
    args.width, args.height = w, h
    return args


# --------------------------------------------------------------------------- #
# Display helpers
# --------------------------------------------------------------------------- #
def enable_dpi_awareness() -> None:
    """Stop Windows from bitmap-scaling (blurring) the window on HiDPI screens."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    except (ImportError, AttributeError, OSError):  # best effort: a missing API must never stop the show
        pass


def load_font(size: int, path: str | None = None) -> pygame.font.Font:
    if path:
        font = pygame.font.Font(path, size)
        font.set_bold(True)
    else:
        font = pygame.font.SysFont(MONO_FONTS, size, bold=True)
    advances = {m[4] for m in font.metrics("Mi.W@") if m}  # per-glyph advance; equal for monospaced fonts
    if len(advances) > 1:
        print(
            "warning: the selected font is not monospaced, the glyph grid will look uneven. "
            "Install Consolas/DejaVu Sans Mono or pass --font path/to/mono.ttf",
            file=sys.stderr,
        )
    return font


@dataclass
class Grid:
    """Character grid + projection parameters handed to every scene's rasterize()."""

    width: int
    height: int
    cell_w: int
    cell_h: int
    columns: int
    rows: int
    scale: float
    center_y: float


@dataclass
class Style:
    ramp: str  # light -> dark character ramp
    glitch: str  # characters used by the glitch effect
    message: str  # text tiled over the brightest cells; also used for flying letters
    typed: str  # intro text typed in the middle of the screen
    msg_threshold: float  # brightness above which the message replaces the ramp
    edge_jump: tuple[float, float]  # (min depth jump for an edge, jump that is always an edge)
    edge_gain: float  # edge colour = colour * gain + edge_add
    edge_add: float | Sequence[float]
    glitch_until: float  # new cells glitch until this time (s)
    text_color: tuple[int, int, int]
    glitch_tint: tuple[float, float, float]  # colour multipliers of the dissolving intro text
    type_end: float
    type_span: float
    glitch_end: float
    blink_from: float  # trailing cursor starts blinking at this time
    blend: float = 0.0  # temporal smoothing kept per 1/60 s (0 = off)
    bloom_wide: int = 1  # weight of the wide glow layer; 2 reproduces the stronger cascaded
    # bloom of the original butterfly/flower scripts
    intro_text: bool = True  # draw the typed/glitching intro text and the blinking cursor
    frame_edges: bool = True  # treat the window border as empty space (filled cells there get edge glyphs)
    empty_depth: float = -3.0  # depth of empty cells; far away (-3) outlines every silhouette


class State:
    """Per-loop mutable state; recreated whenever the animation wraps around."""

    def __init__(self, rows: int, columns: int) -> None:
        self.gen = np.random.default_rng(5)
        self.first_on = np.full((rows, columns), np.inf)
        self.prev_light = np.zeros((rows, columns))
        self.prev_color = np.zeros((rows, columns, 3))


# --------------------------------------------------------------------------- #
# Projection / z-buffer helpers used by the scenes
# --------------------------------------------------------------------------- #
def project(sx, sy, g: Grid):
    """Screen-space (already perspective-divided) coordinates -> cell column/row."""
    # nan_to_num: a NaN/inf coordinate must be dropped quietly instead of raising a cast warning
    c = np.floor(np.nan_to_num((g.width / 2 + np.asarray(sx) * g.scale) / g.cell_w, nan=-1.0, posinf=1e9, neginf=-1e9))
    r = np.floor(np.nan_to_num((g.center_y - np.asarray(sy) * g.scale) / g.cell_h, nan=-1.0, posinf=1e9, neginf=-1e9))
    c = np.clip(c, -1, g.columns).astype(int)
    r = np.clip(r, -1, g.rows).astype(int)
    return c, r, (c >= 0) & (c < g.columns) & (r >= 0) & (r < g.rows)


def pick_front(cell_ids, depth, ncells: int):
    """For every occupied cell return the point with the greatest depth.

    Returns (cells, local_indices). np.maximum.at is ~20x faster than the
    argsort + unique approach on numpy >= 1.25 and gives identical winners.
    """
    zbuf = np.full(ncells, -np.inf)
    np.maximum.at(zbuf, cell_ids, depth)
    front = depth >= zbuf[cell_ids]
    cell = np.full(ncells, -1)
    cell[cell_ids[front]] = np.nonzero(front)[0]
    used = np.nonzero(cell >= 0)[0]
    return used, cell[used]


def scatter(g: Grid, used, light, rgb, depth, flying, pid) -> Frame:
    """Write the winning points into full-grid buffers."""
    n = g.rows * g.columns
    lg, cg, dg = np.zeros(n), np.zeros((n, 3)), np.full(n, -3.0)
    fg, pg = np.zeros(n, bool), np.zeros(n, int)
    lg[used], cg[used], dg[used], fg[used], pg[used] = light, rgb, depth, flying, pid
    shape = (g.rows, g.columns)
    return lg.reshape(shape), cg.reshape(shape + (3,)), dg.reshape(shape), fg.reshape(shape), pg.reshape(shape)


def _existing_frames(folder: str) -> list[str]:
    """Frames a previous --record left in folder (glob.escape: '[' or '*' in the folder name is literal)."""
    return glob.glob(os.path.join(glob.escape(folder), FRAME_GLOB))


# --------------------------------------------------------------------------- #
# Renderer
# --------------------------------------------------------------------------- #
class Renderer:
    def __init__(
        self,
        args: argparse.Namespace,
        style: Style,
        *,
        title: str,
        base_size: tuple[int, int],
        font_size: int,
        scale: float,
        center_y: float,
        duration: float,
        folder: str,
        credit: str | None,
        headless: bool = False,
    ) -> None:
        self.args, self.style, self.title = args, style, title
        self.duration, self.folder = duration, folder
        if credit:
            print(credit, flush=True)
        self.record_folder = args.out or folder
        if args.record and not args.selftest:  # fail before any window is opened
            self._check_record_folder()

        self.headless = headless
        if headless:
            # draw into a plain surface: no display, no SDL video driver, no window. Several headless renderers
            # can coexist (e.g. a GUI preview and an export), and pygame.quit() is never needed afterwards.
            pygame.font.init()
            self.screen = pygame.Surface((args.width, args.height))
        else:
            if args.selftest:  # render off-screen, no window
                os.environ["SDL_VIDEODRIVER"] = "dummy"
            enable_dpi_awareness()
            pygame.display.init()  # audio is never used, so no pygame.init()
            pygame.font.init()
            self.screen = pygame.display.set_mode((args.width, args.height))
            pygame.display.set_caption(title)
        try:
            self.font = load_font(args.font_size or font_size, args.font)
            cw, ch = self.font.size("M")
        except (OSError, pygame.error) as e:  # missing file, not a font, unsupported format ...
            self._fail(f"cannot use font {args.font or 'default'!r}: {e}")
        columns, rows = args.width // cw, args.height // ch
        if columns < MIN_COLUMNS or rows < MIN_ROWS:
            self._fail(
                f"{args.width}x{args.height} with a {cw}x{ch}px glyph gives only {columns}x{rows} characters "
                f"(need at least {MIN_COLUMNS}x{MIN_ROWS}). Use a bigger --size or a smaller --font-size."
            )
        self.grid = Grid(
            args.width, args.height, cw, ch, columns, rows, scale * args.height / base_size[1], args.height * center_y
        )

        self.charset = sorted(set(style.ramp + style.glitch + style.message + EDGE_CHARS + " "))
        self.code = {c: i for i, c in enumerate(self.charset)}
        self.space = self.code[" "]
        self.ramp_codes = self.encode(style.ramp)
        self.glitch_codes = self.encode(style.glitch)
        self.edge_codes = self.encode(EDGE_CHARS)
        self.letter_codes = self.encode(style.message.replace(" ", ""))
        row_grid, col_grid = np.indices((rows, columns))
        self.message_grid = self.encode(style.message)[(row_grid * columns + col_grid) % len(style.message)]
        self.settle = 0.12 + np.random.default_rng(11).random((rows, columns)) * 0.5
        self.places = [(c * cw, r * ch) for r in range(rows) for c in range(columns)]
        self.glyphs = OrderedDict()
        self.text_glyphs = {}
        self.add_edge = np.asarray(style.edge_add, dtype=float)

    # ------------------------------------------------------------------ utils
    def _fail(self, message: str):
        """Scripts exit with the message; headless (library) use raises ValueError so the caller can show it."""
        if self.headless:
            raise ValueError(message)
        pygame.quit()
        sys.exit(message)

    def _check_record_folder(self) -> None:
        """Refuse to mix new frames into an existing clip unless --force was given."""
        folder = self.record_folder
        if _existing_frames(folder) and not self.args.force:
            sys.exit(f"'{folder}' already contains frames. Use --force to overwrite or --out to pick another folder.")

    def encode(self, s: str):
        return np.array([self.code[c] for c in s])

    def _paint(self, key):
        rgb = tuple((key >> shift & 31) * 255 // 31 for shift in (10, 5, 0))
        return self.font.render(self.charset[key >> 15], True, rgb)

    def _text_glyph(self, c, rgb):
        key = (c, rgb)
        s = self.text_glyphs.get(key)
        if s is None:
            if len(self.text_glyphs) > 1024:
                self.text_glyphs.clear()
            s = self.text_glyphs[key] = self.font.render(c, True, rgb)
        return s

    # ---------------------------------------------------------------- effects
    def _edges(self, filled, depths):
        lo, hi = self.style.edge_jump
        empty = self.style.empty_depth
        field = np.where(filled, depths, empty)
        # frame_edges=False (full-frame video): the window border is not a silhouette, so repeat the outer cells
        fp = np.pad(field, 1, constant_values=empty) if self.style.frame_edges else np.pad(field, 1, mode="edge")
        neighbors = [fp[1:-1, 2:], fp[1:-1, :-2], fp[2:, 1:-1], fp[:-2, 1:-1]]
        jump = np.max([np.abs(field - n) for n in neighbors], axis=0)
        edge = filled & (jump > lo) & ((jump > hi) | (field >= np.max(neighbors, axis=0)))
        gx = (fp[1:-1, 2:] - fp[1:-1, :-2]) / self.grid.cell_w
        gy = (fp[2:, 1:-1] - fp[:-2, 1:-1]) / self.grid.cell_h
        a = np.degrees(np.arctan2(-gx, -gy)) % 180
        slashes = np.select(
            [(a < 22.5) | (a >= 157.5), a < 67.5, a < 112.5], list(self.edge_codes[:3]), self.edge_codes[3]
        )
        return edge, slashes

    def _cells(self, t, dt, state, res):
        st = self.style
        lg, cg, dg, fg, pg = res
        filled = lg > 0.03
        if st.blend > 0:
            keep = st.blend ** (dt * 60.0)  # frame-rate independent smoothing
            steady = filled & ~fg & (state.prev_light > 0.03)
            lg = np.where(steady, (1 - keep) * lg + keep * state.prev_light, lg)
            cg = np.where(steady[..., None], (1 - keep) * cg + keep * state.prev_color, cg)
            state.prev_light, state.prev_color = lg, cg
        edge, slashes = self._edges(filled, dg)
        edge &= ~fg

        top = len(st.ramp) - 1
        chars = self.ramp_codes[np.clip((lg * top).astype(int), 0, top)]
        chars = np.where(lg > st.msg_threshold, self.message_grid, chars)
        chars = np.where(edge, slashes, chars)
        chars = np.where(fg, self.letter_codes[pg % len(self.letter_codes)], chars)
        hues = np.where(edge[..., None], cg * st.edge_gain + self.add_edge, cg)

        if t < st.glitch_until:
            state.first_on[filled & np.isinf(state.first_on)] = t
            state.first_on[~filled] = np.inf
            glitching = filled & ~fg & ((t - state.first_on) < self.settle)
            hues = np.where(glitching[..., None], hues * 0.5 + 0.45, hues)
            rnd = state.gen.integers(len(self.glitch_codes), size=chars.shape)
            chars = np.where(glitching, self.glitch_codes[rnd], chars)

        q = (np.clip(hues, 0, 1) * 31 + 0.5).astype(int)  # 5 bits/channel, reaches full 255
        keys = (chars << 15 | q[..., 0] << 10 | q[..., 1] << 5 | q[..., 2]).ravel()
        flat = np.nonzero((filled & (chars != self.space) & (q.sum(-1) > 0)).ravel())[0]
        wanted = keys[flat]

        cache = self.glyphs
        for k in np.unique(wanted).tolist():
            if k in cache:
                cache.move_to_end(k)
            else:
                cache[k] = self._paint(k)
        blits = [(cache[k], self.places[i]) for k, i in zip(wanted.tolist(), flat.tolist())]
        while len(cache) > GLYPH_CACHE_MAX:  # bounded memory (LRU)
            cache.popitem(last=False)
        return blits

    def _text(self, t, gen):
        st, g = self.style, self.grid
        row = int(g.center_y / g.cell_h)
        left = g.columns // 2 - len(st.typed) // 2
        blink = (t * 2.2) % 1 < 0.55
        out = []
        if t < TYPE_START:
            if blink:
                out.append(("_", g.columns // 2, row, st.text_color))
        elif t < st.type_end:
            n = int((t - TYPE_START) / st.type_span * len(st.typed)) + 1
            for i, c in enumerate(st.typed[:n] + "_"):
                out.append((c, left + i, row, st.text_color))
        elif t < st.glitch_end:
            f = 1 - (t - st.type_end) / (st.glitch_end - st.type_end)
            v = int(255 * f)
            tint = tuple(int(v * m) for m in st.glitch_tint)
            for i, c in enumerate(st.typed):
                if gen.random() < 0.6:
                    c = st.glitch[gen.integers(len(st.glitch))]
                if gen.random() < f:
                    out.append((c, left + i, row, tint))
        elif t > st.blink_from and blink:
            out.append(("_", g.columns // 2, row, st.text_color))
        return [(self._text_glyph(c, rgb), (x * g.cell_w, y * g.cell_h)) for c, x, y, rgb in out]

    def _bloom(self):
        w, h = self.grid.width, self.grid.height
        soft = pygame.transform.smoothscale(self.screen, (max(1, w // 5), max(1, h // 5)))
        wide = pygame.transform.smoothscale(soft, (max(1, w // 18), max(1, h // 18)))
        wide_up = pygame.transform.smoothscale(wide, soft.get_size())
        for _ in range(self.style.bloom_wide):
            soft.blit(wide_up, (0, 0), special_flags=pygame.BLEND_ADD)
        self.screen.blit(pygame.transform.smoothscale(soft, (w, h)), (0, 0), special_flags=pygame.BLEND_ADD)

    def draw(self, t, dt, state, res):
        self.screen.fill((0, 0, 0))
        blits = self._cells(t, dt, state, res) if res is not None else []
        if self.style.intro_text:
            blits += self._text(t, state.gen)
        self.screen.blits(blits, doreturn=False)
        if not self.args.no_bloom:
            self._bloom()

    def render_frame(self, t: float, dt: float, state: State, res: Frame | None) -> np.ndarray:
        """Draw one frame off the event loop and return it as an (height, width, 3) uint8 RGB array."""
        self.draw(t, dt, state, res)
        return pygame.surfarray.array3d(self.screen).swapaxes(0, 1).copy()

    # ------------------------------------------------------------------ loops
    def run(self, rasterize: Rasterizer) -> None:
        """Run the selected mode; Ctrl+C in the console ends it quietly."""
        try:
            self._run(rasterize)
        except KeyboardInterrupt:
            pygame.quit()
            print("Interrupted.", flush=True)

    def _run(self, rasterize: Rasterizer) -> None:
        """rasterize(t) -> (light, rgb, depth, flying, pid) grids, or None for an empty frame."""
        g = self.grid
        if self.args.selftest:
            self._selftest(rasterize)
            return

        record = self.args.record
        folder, total = "", 0
        if record:
            folder = self.record_folder
            try:
                os.makedirs(folder, exist_ok=True)
                for old in _existing_frames(folder):  # only reachable with --force: no stale frames in the new clip
                    os.remove(old)
            except OSError as e:
                pygame.quit()
                sys.exit(f"cannot prepare output folder '{folder}': {e}")
            total = int(self.duration * self.args.fps)
            print(f"Recording {total} frames ({self.duration:.1f}s at {self.args.fps} fps) to '{folder}/'", flush=True)

        state = State(g.rows, g.columns)
        clock = pygame.time.Clock()
        start = last = time.perf_counter()
        frame, previous = 0, 0.0
        while True:
            for e in pygame.event.get():
                if e.type == pygame.QUIT or (e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE):
                    pygame.quit()
                    if record:
                        print(f"Stopped after {frame} of {total} frames.", flush=True)
                    return
                if e.type == pygame.KEYDOWN and e.key == pygame.K_SPACE:
                    start = time.perf_counter()
            now = time.perf_counter()
            if record:
                t, dt = frame / self.args.fps, 1.0 / self.args.fps
            else:
                t = (now - start) % self.duration
                dt = min(max(now - last, 1 / 240), 0.25)
                last = now
            if t < previous:
                state = State(g.rows, g.columns)
            previous = t

            self.draw(t, dt, state, rasterize(t))
            pygame.display.flip()

            if record:
                pygame.image.save(self.screen, os.path.join(folder, f"f_{frame:05d}.png"))
                if frame % 200 == 0:
                    print(f"  frame {frame}/{total}", flush=True)
                if frame + 1 >= total:
                    pygame.quit()
                    print("Done.", flush=True)
                    return
            else:
                clock.tick(LIVE_FPS_CAP)
            frame += 1

    def _selftest(self, rasterize):
        g = self.grid
        state = State(g.rows, g.columns)
        lit = False
        for t in np.linspace(0.0, self.duration * 0.99, 8):
            self.draw(float(t), 1 / 60, state, rasterize(float(t)))
            pygame.display.flip()
            lit = lit or bool(pygame.surfarray.array3d(self.screen).any())
        pygame.quit()
        if not lit:
            raise RuntimeError(f"{self.title}: self-test rendered only black frames")
        print(f"{self.title}: self-test OK ({g.columns}x{g.rows} cells)", flush=True)
