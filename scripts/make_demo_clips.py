"""Generate the procedural demo clips used for the README hero animation and the GUI screenshots.

Original work released under CC0 -- no third-party footage. Usage:
    python scripts/make_demo_clips.py [OUT_DIR]      # writes plasma/sphere/mandelbrot/waves/orbits .mp4
"""

import subprocess
import sys

import imageio_ffmpeg
import numpy as np

OUT = sys.argv[1] if len(sys.argv) > 1 else "clips"
W, H, FPS, N = 480, 270, 24, 96


def enc(name, gen):
    p = subprocess.Popen(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{W}x{H}",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "20",
            f"{OUT}/{name}.mp4",
        ],
        stdin=subprocess.PIPE,
    )
    for i in range(N):
        p.stdin.write(np.clip(gen(i / N), 0, 255).astype(np.uint8).tobytes())
    p.stdin.close()
    p.wait()


y, x = np.mgrid[0:H, 0:W].astype(np.float32)
u, v = (x - W / 2) / H, (y - H / 2) / H


def plasma(t):
    a = 2 * np.pi * t
    s = np.sin(u * 9 + a) + np.sin(v * 11 - a) + np.sin((u + v) * 7 + 2 * a) + np.sin(np.hypot(u, v) * 14 - 2 * a)
    r = 128 + 127 * np.sin(s * 1.2)
    g = 128 + 127 * np.sin(s * 1.2 + 2.1)
    b = 128 + 127 * np.sin(s * 1.2 + 4.2)
    return np.dstack([r, g, b])


def sphere(t):
    a = 2 * np.pi * t
    bg = np.dstack([4 + 10 * (1 - y / H), 6 + 14 * (1 - y / H), 14 + 40 * (1 - y / H)])
    R = 0.46
    r2 = u * u + v * v
    m = r2 < R * R
    z = np.sqrt(np.maximum(R * R - r2, 0))
    nx, ny, nz = u / R, v / R, z / R
    # rotate around vertical axis for checker pattern
    c, s = np.cos(a), np.sin(a)
    px, pz = nx * c + nz * s, -nx * s + nz * c
    lon = np.arctan2(px, pz)
    lat = np.arcsin(np.clip(ny, -1, 1))
    chk = (np.floor(lon * 4 / np.pi) + np.floor(lat * 4 / np.pi)) % 2
    base = np.where(chk[..., None] > 0, np.array([255, 200, 50]), np.array([40, 120, 255]))
    light = np.clip(nx * -0.5 + ny * -0.6 + nz * 0.65, 0, 1) * 0.85 + 0.15
    spec = np.clip(nx * -0.35 + ny * -0.45 + nz * 0.8, 0, 1) ** 24 * 160
    col = base * light[..., None] + spec[..., None]
    sh = np.exp(-(((u - 0.1) / 0.42) ** 2 + ((v - 0.37) / 0.06) ** 2)) * 60
    out = bg - sh[..., None]
    return np.where(m[..., None], col, out)


def mandel(t):
    zoom = 1.6 * np.exp(-t * np.log(1.6 / 0.06))
    cx, cy = -0.7453, 0.1127
    c = (cx + u * zoom * 2) + 1j * (cy + v * zoom * 2)
    z = np.zeros_like(c)
    it = np.zeros(c.shape, np.float32)
    for k in range(160):
        z = z * z + c
        esc = (np.abs(z) > 2) & (it == 0)
        it[esc] = k + 1 - np.log2(np.log(np.abs(z[esc]) + 1e-9) + 1e-9)
        z[np.abs(z) > 2] = 2
    h = (it * 0.045 + t * 3) % 1
    f = it > 0
    return np.dstack(
        [
            f * (128 + 127 * np.sin(6.28 * h)),
            f * (128 + 127 * np.sin(6.28 * h + 2.1)),
            f * (128 + 127 * np.sin(6.28 * h + 4.2)),
        ]
    )


def waves(t):
    a = 2 * np.pi * t
    out = 0
    for cx, cy in [(-0.5, -0.1), (0.45, 0.15), (0, 0.35)]:
        out = out + np.sin(np.hypot(u - cx * 0.9, v - cy * 0.9) * 38 - a * 3)
    out = out / 3
    return np.dstack([20 + 40 * np.clip(out, 0, 1), 60 + 120 * (out * 0.5 + 0.5), 120 + 120 * (out * 0.5 + 0.5)])


def orbits(t):
    a = 2 * np.pi * t
    img = np.zeros((H, W, 3), np.float32)
    for k in range(14):
        ph = k / 14 * 2 * np.pi
        rr = 0.12 + 0.28 * ((k % 5) / 4)
        px = rr * np.cos(a * (1 + k % 3) + ph) * 1.2
        py = rr * np.sin(a * (1 + k % 3) + ph) * 0.8
        d2 = (u - px) ** 2 + (v - py) ** 2
        w = np.exp(-d2 / 0.0007)
        hue = np.array([1.0, 0.5 + 0.5 * np.sin(ph), 0.3 + 0.7 * np.cos(ph) ** 2])
        img += w[..., None] * hue * 255
    glow = np.exp(-(u * u + v * v) / 0.02) * 120
    return img + glow[..., None] * np.array([1, 0.6, 0.2])


if __name__ == "__main__":
    import os

    os.makedirs(OUT, exist_ok=True)
    for n, f in [("plasma", plasma), ("sphere", sphere), ("mandelbrot", mandel), ("waves", waves), ("orbits", orbits)]:
        enc(n, f)
        print(n)
