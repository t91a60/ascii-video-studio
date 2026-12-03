"""Turn a video or GIF into an ASCII-art animation and export it as GIF (and optionally MP4).

    python ascii_video.py clip.mp4                  -> clip_ascii.gif next to the clip
    python ascii_video.py anim.gif --preview        -> live window, Esc = quit, Space = restart
    python ascii_video.py clip.mp4 --out art.gif --mp4 --columns 160 --color green

Accepted input (detected from the file content, not the extension): MP4/MOV/M4V, WebM/MKV, GIF, WebP, PNG, JPEG.
Every frame is shrunk to one pixel per character cell and handed to the same Renderer the 3D scenes use
(character ramp, depth-jump edges, colours, bloom), so the look matches butterfly/flower/hand.

Safety: inputs must be regular local files below a size limit; video is decoded by the ffmpeg binary bundled with
imageio-ffmpeg (argument list, never a shell) with a forced demuxer and only the "file" protocol allowed, so a file
cannot make ffmpeg open URLs, playlists or other files. Decoding is streamed: only one source frame is in memory.
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import re
import sys
import tempfile
import threading
import warnings
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, fields
from fractions import Fraction
from typing import Callable

import numpy as np
import PIL
from PIL import Image, ImageSequence

from asciirender import MAX_FONT_SIZE, Frame, Renderer, State, Style, load_font

# isort: split
# pygame must be imported after asciirender, which silences the pygame start-up banner
import pygame

NAME = "ascii_video.py"

# ----------------------------------------------------------------------------- limits
DEFAULT_MAX_FILE_MB, HARD_MAX_FILE_MB = 500, 4096
DEFAULT_MAX_SECONDS, HARD_MAX_SECONDS = 15.0, 120.0
DEFAULT_FPS, MAX_FPS = 15, 50  # GIF delays are in 1/100 s and browsers slow down anything faster than 50 fps
DEFAULT_COLUMNS, MIN_COLUMNS, MAX_COLUMNS = 120, 40, 400
DEFAULT_FONT_SIZE = 10
MAX_OUTPUT_SIDE = 3840  # px, width or height of the rendered frames
MAX_SOURCE_PIXELS = 8192 * 8192  # decoded size of one GIF/WebP/PNG/JPEG frame
MAX_GIF_BYTES = 1_500_000_000  # palette frames kept in memory until the GIF is written (1 byte per pixel)

LUMA = np.array([0.2126, 0.7152, 0.0722])
SUB = 4  # source pixels sampled per character cell side: thin bright details (sparks, lines) survive the shrink
GLITCH = "01<>{}[]#$%&*+=?!ABXZ"
CHARSETS = {
    "classic": ".:;=+*xo%#&@",  # the ramp of butterfly.py / flower.py
    "simple": ".:-=+*#%@",
    "dense": ".'`^\\\",:;Il!i><~+_-?][}{1)(|/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B$@",
    "blocks": "\u2591\u2592\u2593\u2588",
    "binary": "01",
    "dots": ".\u00b7:\u2022oO0@",
}
COLORS = {  # "source" keeps the colours of the clip, everything else is a single tint
    "mono": (0.92, 0.95, 1.0),
    "green": (0.35, 1.0, 0.45),
    "amber": (1.0, 0.72, 0.25),
    "cyan": (0.35, 0.85, 1.0),
    "pink": (1.0, 0.45, 0.75),
}

FFMPEG_DEMUXERS = {"mov": "MP4/MOV", "matroska": "WebM/MKV"}
PIL_FORMATS = ("GIF", "WEBP", "PNG", "JPEG")


class MediaError(Exception):
    """A problem with an input or output file; shown to the user as one line."""


@dataclass
class Media:
    path: str  # absolute path of a regular file
    decoder: str  # "ffmpeg" or "pillow"
    fmt: str  # ffmpeg demuxer or Pillow format
    width: int
    height: int
    fps: float | None = None
    duration: float | None = None
    length: float | None = None  # GIF/WebP length in seconds, filled in lazily by source_seconds()


# ----------------------------------------------------------------------------- input
def sniff(head: bytes) -> tuple[str, str]:
    """(decoder, format) from the first bytes of a file. The extension is never trusted."""
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "pillow", "GIF"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "pillow", "PNG"
    if head[:3] == b"\xff\xd8\xff":
        return "pillow", "JPEG"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "pillow", "WEBP"
    if head[4:8] == b"ftyp":
        return "ffmpeg", "mov"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "ffmpeg", "matroska"
    raise MediaError("unsupported file type (expected MP4/MOV, WebM/MKV, GIF, WebP, PNG or JPEG)")


def check_input(path: str, max_mb: float) -> str:
    full = os.path.abspath(path)
    if not os.path.isfile(full):  # also rejects URLs, ffmpeg protocols ("concat:", "http:"), devices and folders
        raise MediaError(f"'{path}' is not an existing file")
    size = os.path.getsize(full)
    if size == 0:
        raise MediaError(f"'{path}' is empty")
    if size > max_mb * 1024 * 1024:
        raise MediaError(f"'{path}' is {size / 2**20:.0f} MB, the limit is {max_mb:g} MB (see --max-file-mb)")
    return full


def ffmpeg_url(full: str) -> str:
    # "file:" pins the protocol: a name such as "concat:a|b" or "C:" is never read as something else
    return "file:" + full


def ffmpeg_input_params(media: Media, max_seconds: float, start: float = 0.0) -> list[str]:
    seek = ["-ss", f"{start:g}"] if start > 0 else []
    return ["-f", media.fmt, "-protocol_whitelist", "file", *seek, "-t", f"{max_seconds:g}"]


def probe(path: str, max_mb: float = DEFAULT_MAX_FILE_MB, max_seconds: float = DEFAULT_MAX_SECONDS) -> Media:
    full = check_input(path, max_mb)
    with open(full, "rb") as f:
        decoder, fmt = sniff(f.read(16))
    if decoder == "pillow":
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(full, formats=[fmt]) as im:
                    w, h = im.size
        except (OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as e:
            raise MediaError(f"cannot read '{path}': {e}") from e
        media = Media(full, decoder, fmt, w, h)
    else:
        import imageio_ffmpeg

        media = Media(full, decoder, fmt, 0, 0)
        gen = imageio_ffmpeg.read_frames(ffmpeg_url(full), input_params=ffmpeg_input_params(media, max_seconds))
        try:
            meta = next(gen)
        except (RuntimeError, OSError, StopIteration) as e:
            raise MediaError(f"cannot read '{path}' as {FFMPEG_DEMUXERS[fmt]}: {str(e).strip()[:400]}") from e
        finally:
            gen.close()
        w, h = meta.get("size") or (0, 0)  # size of the decoded stream, i.e. after ffmpeg's auto-rotation
        media.width, media.height = int(w), int(h)
        media.fps = float(meta["fps"]) if meta.get("fps") else None
        media.duration = float(meta["duration"]) if meta.get("duration") else None
    if media.width <= 0 or media.height <= 0:
        raise MediaError(f"'{path}' has no picture")
    if media.width * media.height > MAX_SOURCE_PIXELS:
        raise MediaError(f"'{path}' is {media.width}x{media.height}, too large to decode safely")
    return media


def cell_frames(
    media: Media, columns: int, rows: int, fps: Fraction, max_seconds: float, start: float = 0.0
) -> Iterator[np.ndarray]:
    """Yield the clip from `start` s resampled to `fps` as (rows*SUB, columns*SUB, 3) uint8 frames."""
    return scaled_frames(media, columns * SUB, rows * SUB, fps, max_seconds, start)


def scaled_frames(
    media: Media, w: int, h: int, fps: Fraction, max_seconds: float, start: float = 0.0
) -> Iterator[np.ndarray]:
    """Yield the clip from `start` s resampled to `fps` as (h, w, 3) uint8 frames (streamed, one at a time)."""
    max_frames = max(1, math.ceil(max_seconds * fps))
    if media.decoder == "ffmpeg":
        import imageio_ffmpeg

        logging.getLogger("imageio_ffmpeg").setLevel(logging.ERROR)  # we scale on purpose; no size warning
        out = ["-an", "-sn", "-dn", "-vf", f"fps={fps},scale={w}:{h}:flags=area", "-frames:v", str(max_frames)]
        gen = imageio_ffmpeg.read_frames(
            ffmpeg_url(media.path), input_params=ffmpeg_input_params(media, max_seconds, start), output_params=out
        )
        try:
            next(gen)  # metadata
            for raw in gen:
                yield np.frombuffer(raw, np.uint8).reshape(h, w, 3)
        except (RuntimeError, OSError) as e:
            raise MediaError(f"decoding '{media.path}' failed: {str(e).strip()[:400]}") from e
        finally:
            gen.close()
        return

    with Image.open(media.path, formats=[media.fmt]) as im:
        animated = getattr(im, "is_animated", False)
        k, clock = 0, 0.0
        for frame in ImageSequence.Iterator(im):
            cells = shrink(frame, w, h)
            if not animated:
                yield cells
                return
            delay = frame.info.get("duration") or 100
            delay = 100 if delay < 20 else delay  # what browsers do with 0/10 ms GIF delays
            clock += delay / 1000
            if clock <= start + 1e-9:
                continue  # before --start
            while k < max_frames and start + k / fps < clock - 1e-9:  # every output instant shown by this frame
                yield cells
                k += 1
            if k >= max_frames:
                return


def shrink(frame: Image.Image, w: int, h: int) -> np.ndarray:
    rgba = frame.convert("RGBA")
    black = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
    rgb = Image.alpha_composite(black, rgba).convert("RGB")  # transparent pixels become background
    return np.asarray(rgb.resize((w, h), Image.Resampling.BOX))


# ----------------------------------------------------------------------------- look
@dataclass
class Look:
    color: str = "source"
    saturation: float = 1.25
    brightness: float = 1.0
    gamma: float = 0.9
    black: float = 0.06  # luminance treated as empty background
    invert: bool = False
    edges: bool = False
    edge_strength: float = 1.6
    detail: float = 0.4  # 0 = plain average of each cell, 1 = its brightest sub-pixel


HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def tint(color: str) -> tuple[float, float, float]:
    """RGB multipliers (0-1) of a named tint or a #RRGGBB colour."""
    if color in COLORS:
        return COLORS[color]
    if HEX_COLOR.fullmatch(color):
        r, g, b = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
        return (r, g, b)
    raise ValueError(f"unknown colour {color!r}")


class AutoLevels:
    """Brightens dim clips: tracks the 99th luminance percentile with a slow average (no flicker) and returns
    the gain that lifts it to ~0.95. Never darkens and never boosts more than 4x."""

    def __init__(self, enabled: bool = True, speed: float = 0.1) -> None:
        self.enabled, self.speed, self.level = enabled, speed, None

    def __call__(self, lum: np.ndarray) -> float:
        if not self.enabled:
            return 1.0
        p = max(float(np.percentile(lum, 99)), 1e-3)
        self.level = p if self.level is None else self.level + self.speed * (p - self.level)
        return float(np.clip(0.95 / self.level, 1.0, 4.0))


def cells_to_frame(pixels: np.ndarray, look: Look, sub: int = SUB, levels: AutoLevels | None = None) -> Frame:
    """(rows*sub, columns*sub, 3) image -> the (light, rgb, depth, flying, pid) grids Renderer.draw() expects."""
    h, w = pixels.shape[:2]
    rows, columns = h // sub, w // sub
    px = pixels[: rows * sub, : columns * sub].reshape(rows, sub, columns, sub, 3).astype(float) / 255.0
    if look.invert:
        px = 1.0 - px
    lum_px = px @ LUMA
    mean, peak = lum_px.mean(axis=(1, 3)), lum_px.max(axis=(1, 3))
    lum = mean + look.detail * (peak - mean)
    if levels is not None:
        lum = lum * levels(lum)
    weight = lum_px**2 + 1e-4  # the colour of a cell is the colour of its bright parts, not muddy grey
    rgb = (px * weight[..., None]).sum(axis=(1, 3)) / weight.sum(axis=(1, 3))[..., None]
    light = np.clip((lum - look.black) / (1.0 - look.black) * look.brightness, 0.0, 1.0) ** look.gamma
    if look.color == "source":
        grey = (rgb @ LUMA)[..., None]
        col = np.clip(grey + (rgb - grey) * look.saturation, 0.0, 1.0)
        # faint cells keep their hue but stay readable; bright ones get a slight boost
        col = np.clip(col / np.maximum(grey, 0.08) ** 0.35 * 0.95, 0.0, 1.0)
        col *= (0.35 + 0.65 * light)[..., None]
    else:
        col = (0.3 + 0.8 * light)[..., None] * np.asarray(tint(look.color))
    depth = light * look.edge_strength if look.edges else np.zeros_like(light)
    shape = light.shape
    return light, col, depth, np.zeros(shape, bool), np.zeros(shape, int)


def make_style(ramp: str, look: Look, *, smooth: float, intro: float, message: str, message_level: float, bloom: str):
    return Style(
        ramp=ramp,
        glitch=GLITCH,
        message=message or "ascii ",
        typed="",
        msg_threshold=message_level if message else 2.0,  # > 1: the message never replaces the ramp
        edge_jump=(0.45, 1.8) if look.edges else (math.inf, math.inf),
        edge_gain=1.25,
        edge_add=0.05,
        glitch_until=intro,
        text_color=(220, 230, 255),
        glitch_tint=(1.0, 1.0, 1.0),
        type_end=0.0,
        type_span=1.0,
        glitch_end=0.0,
        blink_from=math.inf,
        blend=smooth,
        bloom_wide=2 if bloom == "strong" else 1,
        intro_text=False,
        frame_edges=False,
        empty_depth=0.0,  # dark background is not "far away": no outline around every bright speck
    )


# ----------------------------------------------------------------------------- output
def default_output(full_input: str, ext: str) -> str:
    stem = os.path.splitext(full_input)[0]
    return f"{stem}_ascii{ext}"


def check_output(path: str, ext: str, full_input: str, force: bool) -> str:
    full = os.path.abspath(path)
    if not full.lower().endswith(ext):
        raise MediaError(f"'{path}' must end with {ext}")
    if os.path.normcase(full) == os.path.normcase(full_input) or (
        os.path.exists(full) and os.path.samefile(full, full_input)
    ):
        raise MediaError("the output would overwrite the input")
    if not os.path.isdir(os.path.dirname(full)):
        raise MediaError(f"folder of '{path}' does not exist")
    if os.path.isdir(full):
        raise MediaError(f"'{path}' is a folder")
    if os.path.exists(full) and not force:
        raise MediaError(f"'{path}' already exists. Use --force to overwrite it.")
    return full


def gif_delay_cs(fps: float) -> int:
    """GIF frame delay in 1/100 s (the format's unit)."""
    return max(2, round(100 / fps))


def publish(tmp: str, path: str) -> None:
    """Move a finished temp file into place (atomic) with normal permissions (mkstemp creates it 0600)."""
    umask = os.umask(0)
    os.umask(umask)
    os.chmod(tmp, 0o666 & ~umask)
    os.replace(tmp, path)


class GifWriter:
    """Palette GIF with per-frame palettes and inter-frame transparency.

    Pixels that look the same as what the previous frames already show (within `tolerance` per channel) are
    written as the transparent index on top of the previous frame (disposal 1). Long runs of one index compress
    far better with LZW, typically 4-5x smaller files for ASCII video, while the error never exceeds `tolerance`
    because it is measured against the picture the viewer actually sees.
    """

    def __init__(self, path: str, delay_cs: int, colors: int, dither: bool, tolerance: int = 8) -> None:
        self.path, self.delay_ms, self.colors, self.tolerance = path, delay_cs * 10, colors, tolerance
        self.clear = colors - 1  # palette index reserved for "unchanged"
        self.dither = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
        self.frames: list[Image.Image] = []
        self.shown: np.ndarray | None = None
        self.bytes = 0

    def add(self, rgb: np.ndarray) -> None:
        self.bytes += rgb.shape[0] * rgb.shape[1]
        if self.bytes > MAX_GIF_BYTES:
            raise MediaError("the GIF would be too large; lower --columns, --font-size, --fps or --max-seconds")
        # per-frame palette (median cut): the black background, glyph colours and bloom get their own entries
        img = Image.fromarray(np.ascontiguousarray(rgb, dtype=np.uint8))
        q = img.quantize(self.clear, method=Image.Quantize.MEDIANCUT, dither=self.dither)
        palette = (q.getpalette() or [])[: 3 * self.clear]
        palette += [0] * (3 * self.clear - len(palette)) + [0, 0, 0]
        index = np.asarray(q, dtype=np.uint8)
        looks = np.asarray(q.convert("RGB"), dtype=np.int16)
        if self.shown is None:
            self.shown = looks
        else:
            same = np.abs(looks - self.shown).max(-1) <= self.tolerance
            index = np.where(same, self.clear, index).astype(np.uint8)
            self.shown = np.where(same[..., None], self.shown, looks)
        frame = Image.frombytes("P", (index.shape[1], index.shape[0]), np.ascontiguousarray(index).tobytes())
        frame.putpalette(palette)
        self.frames.append(frame)

    def close(self) -> None:
        if not self.frames:
            raise MediaError("no frames were decoded")
        fd, tmp = tempfile.mkstemp(suffix=".gif", dir=os.path.dirname(self.path))
        os.close(fd)
        try:
            first, rest = self.frames[0], self.frames[1:]
            first.save(
                tmp,
                save_all=True,
                append_images=rest,
                duration=self.delay_ms,
                loop=0,
                disposal=1,  # keep the previous frame under the transparent pixels
                transparency=self.clear,
                optimize=False,
            )
            publish(tmp, self.path)  # never leaves a half-written GIF behind
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


class Mp4Writer:
    def __init__(self, path: str, size: tuple[int, int], fps: float) -> None:
        import imageio_ffmpeg

        self.path = path
        self.size = (size[0] + size[0] % 2, size[1] + size[1] % 2)  # yuv420p needs even sides
        fd, self.tmp = tempfile.mkstemp(suffix=".mp4", dir=os.path.dirname(path))
        os.close(fd)
        self.gen = imageio_ffmpeg.write_frames(
            ffmpeg_url(self.tmp),
            self.size,
            fps=float(fps),
            codec="libx264",
            quality=7,
            macro_block_size=2,
            output_params=["-movflags", "+faststart"],
        )
        self.gen.send(None)

    def add(self, rgb: np.ndarray) -> None:
        h, w = rgb.shape[:2]
        pad = ((0, self.size[1] - h), (0, self.size[0] - w), (0, 0))
        self.gen.send(np.ascontiguousarray(np.pad(rgb, pad)))

    def close(self) -> None:
        try:
            self.gen.close()
            publish(self.tmp, self.path)
        finally:
            if os.path.exists(self.tmp):
                os.remove(self.tmp)

    def abort(self) -> None:
        try:
            self.gen.close()
        finally:
            if os.path.exists(self.tmp):
                os.remove(self.tmp)


# ----------------------------------------------------------------------------- settings (shared by CLI and GUI)
BLOOMS = ("off", "soft", "strong")
RENDER_LOCK = threading.RLock()  # pygame font/surface calls are serialised: a GUI preview and an export may overlap


class Stop(Exception):
    """Esc / window closed during export or preview."""


class Cancelled(Stop):
    """The caller's cancel() callback asked an export or a preview to stop."""


class SettingsError(ValueError):
    """An option outside its accepted range; `name` is the Settings field, the message names the CLI flag."""

    def __init__(self, name: str, message: str) -> None:
        super().__init__(message)
        self.name = name


@dataclass
class Settings:
    """Every conversion option; the defaults are the CLI defaults. Field names match the --long-options."""

    columns: int = DEFAULT_COLUMNS
    font_size: int = DEFAULT_FONT_SIZE
    font: str | None = None
    fps: float = DEFAULT_FPS
    max_seconds: float = DEFAULT_MAX_SECONDS
    start: float = 0.0
    max_file_mb: float = DEFAULT_MAX_FILE_MB
    charset: str = "classic"
    color: str = "source"
    saturation: float = 1.25
    brightness: float = 1.0
    gamma: float = 0.9
    black: float = 0.06
    detail: float = 0.4
    auto_levels: bool = True
    invert: bool = False
    edges: bool = False
    bloom: str = "soft"
    smooth: float = 0.25
    intro: float = 0.0
    message: str = ""
    message_level: float = 0.9
    colors: int = 256
    dither: bool = False
    gif_tolerance: int = 8
    poster_at: float = 1.0

    @property
    def ramp(self) -> str:
        return CHARSETS.get(self.charset, self.charset)

    def look(self) -> Look:
        return Look(
            color=self.color,
            saturation=self.saturation,
            brightness=self.brightness,
            gamma=self.gamma,
            black=self.black,
            invert=self.invert,
            edges=self.edges,
            detail=self.detail,
        )

    def style(self) -> Style:
        return make_style(
            self.ramp,
            self.look(),
            smooth=self.smooth,
            intro=self.intro,
            message=self.message,
            message_level=self.message_level,
            bloom=self.bloom,
        )

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict, base: Settings | None = None) -> Settings:
        """Build validated settings from untrusted data (a preset file): unknown keys and wrong types are refused."""
        if not isinstance(data, dict):
            raise SettingsError("", "settings must be a JSON object")
        kinds = {f.name: f.type for f in fields(cls)}
        values = (base or cls()).to_dict()
        for key, value in data.items():
            if key not in kinds:
                raise SettingsError(key, f"unknown setting {key!r}")
            kind = kinds[key]
            if "bool" in kind:
                ok = isinstance(value, bool)
            elif kind == "int":
                ok = isinstance(value, int) and not isinstance(value, bool)
            elif kind == "float":
                ok = isinstance(value, (int, float)) and not isinstance(value, bool)
                value = float(value) if ok else value
            else:  # str or "str | None"
                ok = isinstance(value, str) or (value is None and "None" in kind)
                ok = ok and (value is None or len(value) <= 1024)
            if not ok:
                raise SettingsError(key, f"{key} has the wrong type ({type(value).__name__})")
            values[key] = value
        return check_settings(cls(**values))


def check_settings(s: Settings) -> Settings:
    """Raise SettingsError for the first option outside the limits the CLI enforces; returns `s` unchanged."""

    def need(ok: bool, name: str, msg: str) -> None:
        if not ok:
            raise SettingsError(name, msg)

    for f in fields(s):
        value = getattr(s, f.name)
        if isinstance(value, float):
            need(math.isfinite(value), f.name, f"--{f.name.replace('_', '-')} must be a finite number")
    need(
        MIN_COLUMNS <= s.columns <= MAX_COLUMNS,
        "columns",
        f"--columns must be between {MIN_COLUMNS} and {MAX_COLUMNS}",
    )
    need(4 <= s.font_size <= min(MAX_FONT_SIZE, 64), "font_size", "--font-size must be between 4 and 64")
    need(1 <= s.fps <= MAX_FPS, "fps", f"--fps must be between 1 and {MAX_FPS}")
    need(
        0 < s.max_seconds <= HARD_MAX_SECONDS,
        "max_seconds",
        f"--max-seconds must be between 0 and {HARD_MAX_SECONDS:g}",
    )
    need(0 <= s.start <= 24 * 3600, "start", "--start must be between 0 and 86400 seconds")
    limit = f"--max-file-mb must be between 0 and {HARD_MAX_FILE_MB}"
    need(0 < s.max_file_mb <= HARD_MAX_FILE_MB, "max_file_mb", limit)
    ramp = s.ramp
    need(2 <= len(ramp) <= 128 and ramp.isprintable(), "charset", "--charset needs 2-128 printable characters")
    need(0 <= s.smooth <= 0.9, "smooth", "--smooth must be between 0 and 0.9")
    need(0 <= s.detail <= 1, "detail", "--detail must be between 0 and 1")
    need(0 <= s.black <= 0.9, "black", "--black must be between 0 and 0.9")
    need(
        s.gamma > 0 and s.brightness > 0 and s.saturation >= 0,
        "gamma" if s.gamma <= 0 else "brightness" if s.brightness <= 0 else "saturation",
        "--gamma and --brightness must be > 0, --saturation >= 0",
    )
    need(0 <= s.gif_tolerance <= 64, "gif_tolerance", "--gif-tolerance must be between 0 and 64")
    need(2 <= s.colors <= 256, "colors", "--colors must be between 2 and 256")
    need(not s.message or bool(s.message.strip()), "message", "--message must contain visible characters")
    need(
        len(s.message) <= 256 and s.message.isprintable(),
        "message",
        "--message must be at most 256 printable characters",
    )
    need(
        s.color == "source" or s.color in COLORS or bool(HEX_COLOR.fullmatch(s.color)),
        "color",
        f"--color must be source, {', '.join(COLORS)} or a #RRGGBB colour",
    )
    need(s.bloom in BLOOMS, "bloom", f"--bloom must be one of {', '.join(BLOOMS)}")
    need(0 <= s.intro <= HARD_MAX_SECONDS, "intro", f"--intro must be between 0 and {HARD_MAX_SECONDS:g}")
    need(0 <= s.message_level <= 1.5, "message_level", "--message-level must be between 0 and 1.5")
    need(0 <= s.poster_at <= 24 * 3600, "poster_at", "--poster-at must be between 0 and 86400 seconds")
    need(s.font is None or (0 < len(s.font) <= 1024), "font", "--font must be a file path")
    return s


def settings_from_args(a: argparse.Namespace) -> Settings:
    return Settings(
        columns=a.columns,
        font_size=a.font_size,
        font=a.font,
        fps=float(a.fps),
        max_seconds=float(a.max_seconds),
        start=float(a.start),
        max_file_mb=float(a.max_file_mb),
        charset=a.charset,
        color=a.color,
        saturation=float(a.saturation),
        brightness=float(a.brightness),
        gamma=float(a.gamma),
        black=float(a.black),
        detail=float(a.detail),
        auto_levels=not a.no_auto_levels,
        invert=a.invert,
        edges=a.edges,
        bloom=a.bloom,
        smooth=float(a.smooth),
        intro=float(a.intro),
        message=a.message,
        message_level=float(a.message_level),
        colors=a.colors,
        dither=a.dither,
        gif_tolerance=a.gif_tolerance,
        poster_at=float(a.poster_at),
    )


# ----------------------------------------------------------------------------- pipeline (importable)
def source_seconds(media: Media) -> float | None:
    """Length of the clip in seconds (0 for a still image, None if unknown). Reads GIF/WebP frame delays."""
    if media.decoder == "ffmpeg":
        return media.duration
    if media.length is None:
        total = 0.0
        with Image.open(media.path, formats=[media.fmt]) as im:
            if getattr(im, "is_animated", False):
                for k in range(min(getattr(im, "n_frames", 1), 20000)):
                    im.seek(k)
                    delay = im.info.get("duration") or 100
                    total += (100 if delay < 20 else delay) / 1000
        media.length = total
    return media.length


@dataclass
class Plan:
    """Everything known about one conversion before the first frame is rendered."""

    media: Media
    settings: Settings
    columns: int
    rows: int
    cell: tuple[int, int]  # glyph size in px
    delay: int  # GIF delay, 1/100 s
    fps: Fraction  # exact playback rate of the GIF

    @property
    def source_seconds(self) -> float | None:
        """Clip length (0 = still image, None = unknown); read lazily, cached on the Media."""
        return source_seconds(self.media)

    @property
    def width(self) -> int:
        return self.columns * self.cell[0]

    @property
    def height(self) -> int:
        return self.rows * self.cell[1]

    @property
    def still(self) -> bool:
        return self.source_seconds == 0

    @property
    def seconds(self) -> float:
        """Seconds that will be converted (an upper bound when the clip length is unknown)."""
        s = self.settings
        if self.still:
            return 0.0
        return min(s.max_seconds, max(0.0, (self.source_seconds or math.inf) - s.start))

    @property
    def frames(self) -> int:
        """Expected number of output frames (exact for stills, +-1 for clips)."""
        if self.still:
            return 1
        return max(0, math.ceil(self.seconds * self.fps - 1e-9))

    @property
    def gif_memory(self) -> int:
        return self.width * self.height * self.frames


def plan_conversion(media: Media, s: Settings) -> Plan:
    """Geometry and timing of a conversion; raises MediaError like the CLI (bad font, too wide, too large)."""
    check_settings(s)
    delay = gif_delay_cs(s.fps)
    fps = Fraction(100, delay)  # exactly what the GIF will play at (15 -> 100/7 = 14.3 fps)
    with RENDER_LOCK:
        pygame.font.init()
        try:
            font = load_font(s.font_size, s.font)
            cw, ch = font.size("M")
        except (OSError, pygame.error) as e:
            raise MediaError(f"cannot use font {s.font or 'default'!r}: {e}") from e
    columns = s.columns
    rows = max(1, round(columns * media.height / media.width * cw / ch))
    width, height = columns * cw, rows * ch
    if rows < 8:
        raise MediaError(f"the clip is too wide for {columns} columns ({rows} rows); use more --columns")
    if max(width, height) > MAX_OUTPUT_SIDE:
        raise MediaError(f"output would be {width}x{height} px (max {MAX_OUTPUT_SIDE}); lower --columns/--font-size")
    return Plan(media, s, columns, rows, (cw, ch), delay, fps)


def make_renderer(plan: Plan, *, headless: bool = True, title: str | None = None) -> Renderer:
    s = plan.settings
    rargs = argparse.Namespace(
        width=plan.width, height=plan.height, font_size=s.font_size, font=s.font, no_bloom=s.bloom == "off",
        record=False, selftest=False, out=None, force=False,
    )  # fmt: skip
    with RENDER_LOCK:
        try:
            return Renderer(
                rargs, s.style(), title=title or f"{NAME} - {os.path.basename(plan.media.path)}",
                base_size=(plan.width, plan.height), font_size=s.font_size, scale=1.0, center_y=0.5,
                duration=s.max_seconds, folder="", credit=None, headless=headless,
            )  # fmt: skip
        except ValueError as e:  # headless renderers report font/grid problems instead of exiting
            raise MediaError(str(e)) from e


def render_frames(
    plan: Plan,
    renderer: Renderer,
    cells: Iterator[np.ndarray] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> Iterator[tuple[float, np.ndarray]]:
    """Yield (t, rgb) for every output frame. `cells` (e.g. cached decoded frames) defaults to decoding the clip."""
    s = plan.settings
    own = cells is None
    if cells is None:
        cells = cell_frames(plan.media, plan.columns, plan.rows, plan.fps, s.max_seconds, s.start)
    state = State(plan.rows, plan.columns)
    levels = AutoLevels(s.auto_levels)
    look = s.look()
    try:
        for k, px in enumerate(cells):
            if cancel is not None and cancel():
                raise Cancelled
            t = k / float(plan.fps)
            frame = cells_to_frame(px, look, levels=levels)
            with RENDER_LOCK:
                rgb = renderer.render_frame(t, 1 / float(plan.fps), state, frame)
            yield t, rgb
    finally:
        if own:
            cells.close()  # stops ffmpeg at once when the consumer gives up early


@dataclass
class Targets:
    """Output files of one conversion (absolute paths already checked with check_output, or None)."""

    gif: str | None = None
    mp4: str | None = None
    poster: str | None = None

    def paths(self) -> list[str]:
        return [p for p in (self.gif, self.mp4, self.poster) if p]


def save_png(rgb: np.ndarray, path: str) -> None:
    """Atomic PNG write: a crash or a full disk never leaves a truncated file at `path`."""
    fd, tmp = tempfile.mkstemp(suffix=".png", dir=os.path.dirname(path))
    os.close(fd)
    try:
        Image.fromarray(rgb).save(tmp, format="PNG")
        publish(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


Progress = Callable[[int, int, str], None]  # (frames done, frames expected, "render" | "save")


def export(
    plan: Plan,
    targets: Targets,
    *,
    renderer: Renderer | None = None,
    progress: Progress | None = None,
    cancel: Callable[[], bool] | None = None,
    log: Callable[[str], None] = print,
    on_frame: Callable[[int], None] | None = None,
) -> list[str]:
    """Render the clip once and feed every target; returns the written files. Cancelled/failed exports leave
    no partial files behind and never touch existing outputs (all writes are temp file + atomic rename)."""
    s = plan.settings
    renderer = renderer or make_renderer(plan)
    outputs = [(kind, p) for kind, p in (("gif", targets.gif), ("mp4", targets.mp4)) if p]
    written: list[str] = []
    sinks: list[GifWriter | Mp4Writer] = []
    try:
        for kind, out in outputs:
            if kind == "gif":
                sinks.append(GifWriter(out, plan.delay, s.colors, s.dither, s.gif_tolerance))
            else:
                sinks.append(Mp4Writer(out, (plan.width, plan.height), float(plan.fps)))
        n, poster_img, total = 0, None, plan.frames
        for t, rgb in render_frames(plan, renderer, cancel=cancel):
            for sink in sinks:
                sink.add(rgb)
            if targets.poster and (poster_img is None or t <= s.poster_at + 1e-9):
                poster_img = rgb
            n += 1
            if on_frame is not None:
                on_frame(n)
            if progress is not None:
                progress(n, max(total, n), "render")
            if n % 50 == 0:
                log(f"  {n} frames")
        if progress is not None:
            progress(n, n, "save")
        for sink, (_, out) in zip(sinks, outputs):
            if cancel is not None and cancel():
                raise Cancelled
            sink.close()
            written.append(out)
            log(f"saved {out} ({n} frames, {os.path.getsize(out) / 2**20:.1f} MB)")
        sinks = []
        if targets.poster and poster_img is not None:
            save_png(poster_img, targets.poster)
            written.append(targets.poster)
            log(f"saved {targets.poster}")
    finally:
        for sink in sinks:  # an error, Esc or cancel: drop temporary files, keep existing outputs untouched
            if isinstance(sink, Mp4Writer):
                sink.abort()
    return written


ESTIMATE_RUNS, ESTIMATE_RUN_LENGTH = 3, 12


def estimate_runs(count: int, runs: int = ESTIMATE_RUNS, length: int = ESTIMATE_RUN_LENGTH) -> list[range]:
    """Frame indices to sample for estimate_sizes: a few short runs spread over `count` rendered frames.

    Spreading matters: the first second of a clip is often calmer (or busier) than the rest, and GIF/MP4
    sizes depend on how much changes from frame to frame, so consecutive frames are kept together."""
    if count <= runs * length:
        return [range(count)] if count > 0 else []
    starts = sorted({round(i * (count - length) / (runs - 1)) for i in range(runs)})
    return [range(a, a + length) for a in starts]


def estimate_sizes(
    plan: Plan,
    frames: Sequence[np.ndarray] | Sequence[Sequence[np.ndarray]],
    kinds: Sequence[str] = ("gif", "mp4", "png"),
) -> dict:
    """Estimated output sizes in bytes ({kind: bytes}), by encoding a few already rendered frames.

    `frames` is either one run of consecutive frames or a list of such runs (see estimate_runs). Each run is
    encoded on its own; the first frame's size plus the average cost of every following frame, times the
    plan's frame count, is the estimate (within ~20% on real clips; tests/test_pipeline.py)."""
    out: dict[str, int] = {}
    runs = [list(r) for r in frames] if len(frames) and not isinstance(frames[0], np.ndarray) else [list(frames)]
    runs = [r for r in runs if r]
    if not runs:
        return out
    n = max(1, plan.frames)
    s = plan.settings
    with tempfile.TemporaryDirectory() as tmp:

        def gif_bytes(items: Sequence[np.ndarray]) -> int:
            path = os.path.join(tmp, "s.gif")
            w = GifWriter(path, plan.delay, s.colors, s.dither, s.gif_tolerance)
            for rgb in items:
                w.add(rgb)
            w.close()
            return os.path.getsize(path)

        def mp4_bytes(items: Sequence[np.ndarray]) -> int:
            path = os.path.join(tmp, "s.mp4")
            w = Mp4Writer(path, (plan.width, plan.height), float(plan.fps))
            for rgb in items:
                w.add(rgb)
            w.close()
            return os.path.getsize(path)

        def extrapolate(size: Callable[[Sequence[np.ndarray]], int]) -> int:
            first = size(runs[0][:1])
            per = [
                (size(r) - (first if i == 0 else size(r[:1]))) / (len(r) - 1) for i, r in enumerate(runs) if len(r) > 1
            ]
            return int(first + (sum(per) / len(per) if per else first) * (n - 1))

        if "gif" in kinds:
            out["gif"] = extrapolate(gif_bytes)
        if "mp4" in kinds:
            out["mp4"] = extrapolate(mp4_bytes)
        if "png" in kinds:
            flat = [f for r in runs for f in r]  # a typical frame; the poster frame itself is not sampled
            path = os.path.join(tmp, "s.png")
            Image.fromarray(flat[len(flat) // 2]).save(path)
            out["png"] = os.path.getsize(path)
    return out


# ----------------------------------------------------------------------------- CLI
def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog=NAME,
        description="Turn an MP4/GIF (also MOV, WebM, MKV, WebP, PNG, JPEG) into ASCII-art and save it as GIF/MP4.",
    )
    p.add_argument("inputs", nargs="*", metavar="INPUT", help="video or GIF file(s)")
    p.add_argument(
        "--selftest", action="store_true", help="convert a generated clip off-screen and exit (install check)"
    )
    p.add_argument("--out", metavar="GIF", help="output GIF (default: <input>_ascii.gif next to the input)")
    p.add_argument("--mp4", nargs="?", const="", metavar="MP4", help="also write an MP4 (default: <input>_ascii.mp4)")
    p.add_argument("--poster", metavar="PNG", help="also save one full-colour frame as PNG (see --poster-at)")
    p.add_argument("--poster-at", type=float, default=1.0, metavar="SEC", help="time of the --poster frame (default 1)")
    p.add_argument("--no-gif", action="store_true", help="do not write a GIF (e.g. with --mp4 or --preview)")
    p.add_argument("--preview", action="store_true", help="play the result in a window (Esc quit, Space restart)")
    p.add_argument("--force", action="store_true", help="overwrite existing output files")

    g = p.add_argument_group("size and timing")
    g.add_argument(
        "--columns", type=int, default=DEFAULT_COLUMNS, help=f"characters per line (default {DEFAULT_COLUMNS})"
    )
    g.add_argument("--font-size", type=int, default=DEFAULT_FONT_SIZE, help="glyph size in px (default 10)")
    g.add_argument("--font", metavar="TTF", help="monospaced .ttf to use")
    g.add_argument("--fps", type=float, default=DEFAULT_FPS, help=f"output frame rate (default {DEFAULT_FPS})")
    g.add_argument(
        "--max-seconds",
        type=float,
        default=DEFAULT_MAX_SECONDS,
        help=f"use at most this much (default {DEFAULT_MAX_SECONDS:g})",
    )
    g.add_argument("--start", type=float, default=0.0, metavar="SEC", help="skip the first SEC seconds")
    g.add_argument("--max-file-mb", type=float, default=DEFAULT_MAX_FILE_MB, help="largest accepted input (MB)")

    s = p.add_argument_group("look")
    s.add_argument("--charset", default="classic", help=f"{', '.join(CHARSETS)} or your own characters, dark to bright")
    s.add_argument(
        "--color", default="source", help=f"source (colours of the clip), {', '.join(COLORS)} or a #RRGGBB tint"
    )
    s.add_argument("--saturation", type=float, default=1.25)
    s.add_argument("--brightness", type=float, default=1.0)
    s.add_argument("--gamma", type=float, default=0.9, help="< 1 brightens mid-tones")
    s.add_argument("--black", type=float, default=0.06, help="luminance below which a cell stays empty (0-0.9)")
    s.add_argument("--detail", type=float, default=0.4, help="0 = average each cell, 1 = keep its brightest spot")
    s.add_argument("--no-auto-levels", action="store_true", help="do not brighten dim clips automatically")
    s.add_argument("--invert", action="store_true", help="for dark subjects on a bright background")
    s.add_argument("--edges", action="store_true", help="draw -/|\\ characters along strong brightness contours")
    s.add_argument("--bloom", choices=BLOOMS, default="soft")
    s.add_argument("--smooth", type=float, default=0.25, help="temporal smoothing 0-0.9 (less flicker)")
    s.add_argument("--intro", type=float, default=0.0, metavar="SEC", help="glitch-in effect for the first SEC seconds")
    s.add_argument("--message", default="", help="text written over the brightest cells")
    s.add_argument("--message-level", type=float, default=0.9, help="brightness above which --message shows")
    s.add_argument("--colors", type=int, default=256, help="GIF palette size per frame (2-256)")
    s.add_argument("--dither", action="store_true", help="dither the GIF palette (smoother glow, bigger file)")
    s.add_argument(
        "--gif-tolerance",
        type=int,
        default=8,
        help="colour change (0-64 per channel) below which a GIF pixel is reused from the previous frame; "
        "0 = exact, higher = smaller file (default 8)",
    )
    a = p.parse_args(argv)

    def bad(msg: str) -> None:
        p.error(msg)

    if not a.inputs and not a.selftest:
        bad("give at least one INPUT file")
    if len(a.inputs) > 1 and (a.out or a.mp4 or a.poster):
        bad("--out, --mp4 PATH and --poster work with a single input only")
    a.ramp = CHARSETS.get(a.charset, a.charset)
    try:
        check_settings(settings_from_args(a))
    except SettingsError as e:
        bad(str(e))
    if a.no_gif and a.out:
        bad("--no-gif contradicts --out")
    if a.no_gif and a.mp4 is None and not a.preview and not a.poster:
        bad("nothing to do: --no-gif without --mp4, --poster or --preview")
    return a


def poll(renderer: Renderer) -> str:
    for e in pygame.event.get():
        if e.type == pygame.QUIT or (e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE):
            return "quit"
        if e.type == pygame.KEYDOWN and e.key == pygame.K_SPACE:
            return "restart"
    return ""


def convert(path: str, a: argparse.Namespace, *, log: Callable[[str], None] = print) -> list[str]:
    """Convert one input; returns the written files."""
    settings = settings_from_args(a)
    media = probe(path, settings.max_file_mb, settings.max_seconds)
    plan = plan_conversion(media, settings)

    targets = Targets()
    if not a.no_gif:
        targets.gif = check_output(a.out or default_output(media.path, ".gif"), ".gif", media.path, a.force)
    if a.mp4 is not None:
        targets.mp4 = check_output(a.mp4 or default_output(media.path, ".mp4"), ".mp4", media.path, a.force)
    if a.poster:
        targets.poster = check_output(a.poster, ".png", media.path, a.force)

    renderer = make_renderer(plan, headless=not a.preview)
    seconds = min(a.max_seconds, max(0.0, (media.duration or math.inf) - a.start))
    log(
        f"{os.path.basename(media.path)}: {media.width}x{media.height}"
        + (f", {media.fps:.3g} fps, {media.duration:.1f}s" if media.duration else "")
        + f" -> {plan.columns}x{plan.rows} characters, {plan.width}x{plan.height} px, {float(plan.fps):.3g} fps,"
        f" up to {seconds:.1f}s"
    )

    def show(n: int) -> None:  # --preview while exporting
        pygame.display.flip()
        pygame.display.set_caption(f"exporting frame {n}")
        if poll(renderer) == "quit":
            raise Stop

    written: list[str] = []
    try:
        if targets.paths():
            written = export(plan, targets, renderer=renderer, log=log, on_frame=show if a.preview else None)
        if a.preview:
            preview(renderer, lambda: render_frames(plan, renderer), float(plan.fps))
    except Stop:
        log("stopped")
    finally:
        pygame.quit()
    return written


def preview(renderer: Renderer, frames: Callable[[], Iterator[tuple[float, np.ndarray]]], fps: float) -> None:
    clock = pygame.time.Clock()
    pygame.display.set_caption(f"{renderer.title}  (Esc quit, Space restart)")
    while True:  # loop the clip like a GIF, decoding it again each time (streaming, constant memory)
        shown = False
        for _ in frames():
            shown = True
            pygame.display.flip()
            action = poll(renderer)
            if action == "quit":
                return
            if action == "restart":
                break
            clock.tick(fps)
        if not shown:
            return


def synthetic_gif(path: str, frames: int = 12, size: tuple[int, int] = (160, 90), delay_ms: int = 50) -> str:
    """A small animated GIF (a glowing ball crossing a dark gradient); used by --selftest and the tests."""
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w]
    images = []
    for k in range(frames):
        cx, cy = w * (0.15 + 0.7 * k / max(1, frames - 1)), h * 0.5
        ball = np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * (h * 0.15) ** 2))
        rgb = np.stack([ball, 0.6 * ball + 0.2 * xx / w, 0.3 + 0.7 * ball], -1) * 255
        images.append(Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)))
    images[0].save(path, save_all=True, append_images=images[1:], duration=delay_ms, loop=0)
    return path


def selftest() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        clip = synthetic_gif(os.path.join(tmp, "clip.gif"))
        a = parse_args([clip, "--mp4", "--columns", "48", "--font-size", "6", "--fps", "20"])
        written = convert(clip, a, log=lambda _msg: None)
        with Image.open(written[0]) as gif:
            ok = getattr(gif, "n_frames", 1) == 12 and len(written) == 2 and os.path.getsize(written[1]) > 0
    if not ok:
        print(f"{NAME}: self-test FAILED", file=sys.stderr)
        return 1
    print(f"{NAME}: self-test OK (GIF + MP4 export)", flush=True)
    return 0


def pillow_warning() -> str:
    """Pillow < 13 has published security fixes it lacks (13 needs Python 3.11+)."""
    major = int(PIL.__version__.split(".")[0])
    if major >= 13:
        return ""
    return (
        f"warning: Pillow {PIL.__version__} has known security issues fixed in Pillow 13, which needs Python 3.11+. "
        "Only convert files you trust, or reinstall with a newer Python."
    )


def main(argv: Sequence[str] | None = None) -> int:
    a = parse_args(argv)
    if pillow_warning():
        print(pillow_warning(), file=sys.stderr, flush=True)
    if a.selftest:
        return selftest()
    failed = 0
    for path in a.inputs:
        try:
            convert(path, a)
        except MediaError as e:  # noqa: PERF203  (one input per iteration, not a hot loop)
            print(f"error: {e}", file=sys.stderr, flush=True)
            failed += 1
        except KeyboardInterrupt:
            print("Interrupted.", flush=True)
            return 130
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
