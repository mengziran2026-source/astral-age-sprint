#!/usr/bin/env python3
"""Astral Age — original 80s New Age space-magic fantasy pilot generator.

Renders a vertical 1080x1920 MP4 with original characters, visuals and a
synthesized synth-pad score. No third-party footage, art, music or samples.
"""
from __future__ import annotations

import math
import os
import random
import struct
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
W, H = 1080, 1920
FPS = 24
SHOT_SEC = 8.0
N_SHOTS = 8
DURATION = SHOT_SEC * N_SHOTS  # 64 seconds
N_FRAMES = int(DURATION * FPS)

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
FRAMES = BUILD / "frames_v2"
AUDIO_PATH = BUILD / "score.wav"
VIDEO_PATH = ROOT / "video.mp4"

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/sand-box/google/Cormorant Garamond/CormorantGaramond-Bold.ttf",
    "/usr/share/fonts/truetype/sand-box/google/Syne/Syne-VariableFont_wght.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def load_font(size: int) -> ImageFont.FreeTypeFont:
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


# ---------------------------------------------------------------------------
# Color helpers
# ---------------------------------------------------------------------------
def hex_rgb(s: str) -> np.ndarray:
    s = s.lstrip("#")
    return np.array([int(s[i : i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)


# 80s New Age airbrush palette
C_VOID = hex_rgb("#07041a")
C_DEEP = hex_rgb("#140a38")
C_VIOLET = hex_rgb("#5b1f9e")
C_MAGENTA = hex_rgb("#d63a9a")
C_ROSE = hex_rgb("#ff7eb3")
C_CYAN = hex_rgb("#2de2e6")
C_ICE = hex_rgb("#9af7ff")
C_GOLD = hex_rgb("#f5c542")
C_AMBER = hex_rgb("#ff9f43")
C_TEAL = hex_rgb("#148f9c")
C_SILVER = hex_rgb("#c8d4e8")
C_INK = hex_rgb("#0b0624")


def lerp(a: np.ndarray, b: np.ndarray, t) -> np.ndarray:
    return a * (1.0 - t) + b * t


def smoothstep(e0: float, e1: float, x):
    t = np.clip((x - e0) / max(e1 - e0, 1e-6), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def clamp01(x):
    return np.clip(x, 0.0, 1.0)


# ---------------------------------------------------------------------------
# Noise / field generators
# ---------------------------------------------------------------------------
def value_noise(h: int, w: int, cells: int, rng: np.random.Generator) -> np.ndarray:
    gy = max(2, cells)
    gx = max(2, int(cells * w / h))
    grid = rng.random((gy, gx)).astype(np.float32)
    img = Image.fromarray((grid * 255).astype(np.uint8), mode="L")
    img = img.resize((w, h), Image.BICUBIC)
    return np.asarray(img, dtype=np.float32) / 255.0


def fbm(h: int, w: int, rng: np.random.Generator, octaves: int = 5, base: int = 3) -> np.ndarray:
    out = np.zeros((h, w), dtype=np.float32)
    amp = 1.0
    total = 0.0
    for o in range(octaves):
        out += amp * value_noise(h, w, base * (2**o), rng)
        total += amp
        amp *= 0.55
    return out / total


def radial_gradient(h: int, w: int, cx: float, cy: float, radius: float) -> np.ndarray:
    ys = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    xs = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    d = np.sqrt((xs - cx) ** 2 + ((ys - cy) * h / w) ** 2)
    return clamp01(1.0 - d / max(radius, 1e-6))


# ---------------------------------------------------------------------------
# Drawing primitives (PIL overlay -> float composite)
# ---------------------------------------------------------------------------
def pil_layer(w: int, h: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img, "RGBA")


def layer_to_np(img: Image.Image) -> np.ndarray:
    return np.asarray(img, dtype=np.float32) / 255.0


def composite(base: np.ndarray, layer: np.ndarray) -> np.ndarray:
    """layer is RGBA float; alpha-composite onto base RGB float."""
    a = layer[..., 3:4]
    rgb = layer[..., :3]
    return base * (1.0 - a) + rgb * a


def gaussian_blur_np(arr: np.ndarray, radius: float) -> np.ndarray:
    if arr.ndim == 2:
        img = Image.fromarray(np.clip(arr * 255, 0, 255).astype(np.uint8), mode="L")
        img = img.filter(ImageFilter.GaussianBlur(radius))
        return np.asarray(img, dtype=np.float32) / 255.0
    img = Image.fromarray(np.clip(arr * 255, 0, 255).astype(np.uint8), mode="RGB")
    img = img.filter(ImageFilter.GaussianBlur(radius))
    return np.asarray(img, dtype=np.float32) / 255.0


def bloom(rgb: np.ndarray, threshold: float = 0.62, radius: float = 14, strength: float = 0.55) -> np.ndarray:
    lum = rgb.mean(axis=2, keepdims=True)
    bright = rgb * np.clip((lum - threshold) / max(1e-5, 1 - threshold), 0, 1)
    blurred = np.stack([gaussian_blur_np(bright[..., i], radius) for i in range(3)], axis=2)
    return clamp01(rgb + blurred * strength)


def glow_disc(draw: ImageDraw.ImageDraw, x, y, r, color, alpha=255):
    for k, a in ((1.0, 40), (0.72, 80), (0.48, 140), (0.28, 210)):
        rr = r * (1.0 + (1 - k) * 1.6)
        col = tuple(int(c * 255) for c in color) + (int(alpha * a / 255),)
        draw.ellipse([x - rr, y - rr, x + rr, y + rr], fill=col)
    core = tuple(int(c * 255) for c in color) + (alpha,)
    draw.ellipse([x - r * 0.35, y - r * 0.35, x + r * 0.35, y + r * 0.35], fill=core)


# ---------------------------------------------------------------------------
# Scene elements
# ---------------------------------------------------------------------------
def paint_nebula(rng: np.random.Generator, t: float = 0.0) -> np.ndarray:
    """Deep space + multi-hue nebula clouds."""
    base = np.zeros((H, W, 3), dtype=np.float32)
    # vertical void gradient
    ys = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    base += lerp(C_VOID, C_DEEP, clamp01(ys * 1.2))

    n1 = fbm(H, W, rng, octaves=5, base=2)
    n2 = fbm(H, W, rng, octaves=4, base=4)
    n3 = fbm(H, W, rng, octaves=3, base=7)

    # magenta / violet cloud
    m1 = clamp01((n1 - 0.35) * 2.2)[..., None]
    base += C_MAGENTA * (m1 * 0.45)
    base += C_VIOLET * (clamp01((n2 - 0.4) * 2.0)[..., None] * 0.35)

    # cyan filaments
    m2 = (clamp01((n3 - 0.48) * 3.0) * clamp01(n1 * 1.2))[..., None]
    base += C_CYAN * (m2 * 0.32)

    # warm gold heart
    heart = radial_gradient(H, W, 0.55 + 0.03 * math.sin(t * 0.15), 0.38, 0.55)[..., None]
    base += C_AMBER * (heart * 0.22)
    base += C_GOLD * (heart * heart * 0.18)

    # subtle vertical light shafts
    xs = np.linspace(0, 1, W, dtype=np.float32)[None, :, None]
    shaft = np.sin(xs * 28 + t * 0.2) * 0.5 + 0.5
    shaft = shaft * clamp01(n2 * 1.1)[..., None] * 0.06
    base += C_ICE * shaft

    return clamp01(base)


def paint_stars(rng: np.random.Generator, t: float, n: int = 320) -> np.ndarray:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    for i in range(n):
        x = rng.random() * W
        y = rng.random() * H
        tw = 0.55 + 0.45 * math.sin(t * (1.2 + rng.random() * 2.4) + rng.random() * 10)
        mag = rng.random()
        if mag > 0.92:
            r = 3.2 + mag * 3.5
            col = C_ICE if rng.random() > 0.5 else C_GOLD
        elif mag > 0.7:
            r = 1.8 + mag * 1.8
            col = C_SILVER
        else:
            r = 0.7 + mag * 1.2
            col = C_ICE if rng.random() > 0.7 else C_SILVER
        a = int(255 * tw * (0.35 + 0.65 * mag))
        glow_disc(draw, x, y, r, col, alpha=a)
        if mag > 0.95:
            # star flare
            L = r * 7
            draw.line([x - L, y, x + L, y], fill=tuple(int(c * 255) for c in col) + (int(a * 0.35),), width=1)
            draw.line([x, y - L, x, y + L], fill=tuple(int(c * 255) for c in col) + (int(a * 0.35),), width=1)
    return layer_to_np(layer)


def paint_sigil(
    cx: float,
    cy: float,
    radius: float,
    rot: float,
    hue: np.ndarray,
    secondary: np.ndarray,
    t: float,
) -> np.ndarray:
    """Glowing sacred-geometry sigil / spell circle."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    def col(c, a):
        return (int(c[0] * 255), int(c[1] * 255), int(c[2] * 255), int(a))

    # outer glow ring
    for k, a in ((1.12, 18), (1.05, 35), (1.0, 90)):
        r = radius * k
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col(hue, a), width=max(2, int(radius * 0.012)))

    # main rings
    for rr, w, c, a in (
        (1.0, 6, hue, 210),
        (0.86, 3, secondary, 180),
        (0.72, 2, hue, 150),
        (0.55, 2, secondary, 130),
    ):
        r = radius * rr
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col(c, a), width=w)

    # rotating inner polygons
    for sides, rr, speed, c, a in (
        (3, 0.48, 0.18, secondary, 160),
        (6, 0.38, -0.12, hue, 180),
        (4, 0.28, 0.22, secondary, 140),
    ):
        r = radius * rr
        ang0 = rot * speed + t * speed * 0.6
        pts = []
        for i in range(sides):
            ang = ang0 + i * 2 * math.pi / sides
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        if len(pts) >= 3:
            draw.polygon(pts, outline=col(c, a), fill=col(c, int(a * 0.12)))
            draw.line(pts + [pts[0]], fill=col(c, a), width=3)

    # radial ticks / runes
    n_ticks = 24
    for i in range(n_ticks):
        ang = rot * 0.35 + i * 2 * math.pi / n_ticks
        r0 = radius * 0.90
        r1 = radius * (1.0 if i % 3 else 1.06)
        x0 = cx + r0 * math.cos(ang)
        y0 = cy + r0 * math.sin(ang)
        x1 = cx + r1 * math.cos(ang)
        y1 = cy + r1 * math.sin(ang)
        draw.line([x0, y0, x1, y1], fill=col(secondary, 170), width=3)
        if i % 6 == 0:
            glow_disc(draw, x1, y1, radius * 0.018, secondary, alpha=200)

    # orbiting sparks
    for i in range(8):
        ang = rot * 0.8 + i * math.pi / 4 + t * 0.4
        r = radius * (1.12 + 0.04 * math.sin(t + i))
        x = cx + r * math.cos(ang)
        y = cy + r * math.sin(ang)
        glow_disc(draw, x, y, radius * 0.022, hue if i % 2 == 0 else secondary, alpha=220)

    # inner star
    pts = []
    for i in range(10):
        ang = rot * 0.5 + i * math.pi / 5
        rr = radius * (0.22 if i % 2 == 0 else 0.10)
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    draw.polygon(pts, fill=col(hue, 90), outline=col(hue, 200))
    glow_disc(draw, cx, cy, radius * 0.06, C_GOLD, alpha=230)

    return layer_to_np(layer)


def paint_crystals(t: float, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    def crystal(x, y, hgt, wid, tilt, c_main, c_edge, alpha=220):
        """Faceted hexagonal crystal shard with highlights and glow."""
        tipx = x + tilt * hgt * 0.18
        tipy = y - hgt
        # body points
        p_top = (tipx, tipy)
        p_l = (x - wid, y - hgt * 0.55)
        p_r = (x + wid, y - hgt * 0.55)
        p_bl = (x - wid * 0.85, y)
        p_br = (x + wid * 0.85, y)
        # left facet
        draw.polygon([p_top, p_l, p_bl, (x, y + hgt * 0.04)],
                     fill=tuple(int(c * 255) for c in (c_main * 0.75)) + (alpha,))
        # right facet
        draw.polygon([p_top, p_r, p_br, (x, y + hgt * 0.04)],
                     fill=tuple(int(c * 255) for c in c_main) + (alpha,))
        # bright center ridge
        draw.polygon([p_top, (x - wid * 0.15, y - hgt * 0.5), (x + wid * 0.15, y - hgt * 0.5)],
                     fill=tuple(int(c * 255) for c in (c_main * 0.55 + c_edge * 0.55)) + (min(255, alpha),))
        # edges
        for a, b in ((p_top, p_l), (p_top, p_r), (p_l, p_bl), (p_r, p_br), (p_bl, p_br)):
            draw.line([a, b], fill=tuple(int(c * 255) for c in c_edge) + (220,), width=3)
        # specular streak
        draw.line([p_top, (x + wid * 0.05, y - hgt * 0.25)],
                  fill=tuple(int(c * 255) for c in (c_edge * 0.5 + np.array([0.5, 0.5, 0.5]) * 0.5)) + (180,),
                  width=max(2, int(wid * 0.12)))
        # base glow
        glow_disc(draw, x, y - hgt * 0.15, wid * 1.4, c_edge, alpha=55)

    # background shards
    for i in range(6):
        x = rng.uniform(0.05, 0.95) * W
        y = H * rng.uniform(0.58, 0.95)
        crystal(x, y, H * rng.uniform(0.10, 0.22), W * rng.uniform(0.028, 0.06),
                rng.uniform(-1, 1), C_VIOLET * 0.7 + C_TEAL * 0.3, C_CYAN, alpha=150)

    # hero crystals
    crystal(W * 0.18, H * 0.94, H * 0.42, W * 0.105, -0.35, C_VIOLET, C_ICE, alpha=235)
    crystal(W * 0.50, H * 0.98, H * 0.55, W * 0.13, 0.10, C_MAGENTA * 0.65 + C_VIOLET * 0.35, C_ROSE, alpha=245)
    crystal(W * 0.80, H * 0.92, H * 0.36, W * 0.085, 0.45, C_TEAL, C_CYAN, alpha=225)

    # floating crystal motes
    for i in range(18):
        x = (rng.random() * 1.2 - 0.1) * W
        y = H * (0.25 + 0.55 * rng.random()) + 12 * math.sin(t * 0.8 + i)
        s = 4 + rng.random() * 10
        glow_disc(draw, x, y, s, C_ICE if i % 2 else C_GOLD, alpha=180)
    return layer_to_np(layer)


def paint_traveller(
    cx: float,
    base_y: float,
    scale: float,
    t: float,
    glow_boost: float = 1.0,
    facing: int = 1,
) -> np.ndarray:
    """Original hooded star-mage character. Not a real person; not any known IP.

    Built from simple stacked shapes so the silhouette always reads clearly:
    wide trapezoid cloak, rounded hood on top, star eyes in the hood void.
    """
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    def c(color, a):
        return (int(color[0] * 255), int(color[1] * 255), int(color[2] * 255), int(a))

    s = scale
    sway = 6 * s * math.sin(t * 0.8)

    # ---- cloak: clean trapezoid (shoulders -> wide hem) ----
    shoulder_y = base_y - 430 * s
    hem_y = base_y
    top_half = 72 * s
    bot_half = 150 * s
    cloak = [
        (cx - top_half + sway * 0.3, shoulder_y),
        (cx + top_half + sway * 0.3, shoulder_y),
        (cx + bot_half + sway, hem_y),
        (cx - bot_half + sway, hem_y),
    ]
    draw.polygon(cloak, fill=c(C_INK, 252))
    # violet sheen on right side
    draw.polygon([
        (cx + 8 * s, shoulder_y),
        (cx + top_half, shoulder_y),
        (cx + bot_half + sway, hem_y),
        (cx + 10 * s, hem_y),
    ], fill=c(C_VIOLET, 55))
    # dark fold on left
    draw.polygon([
        (cx - top_half, shoulder_y),
        (cx - 12 * s, shoulder_y),
        (cx - 16 * s, hem_y),
        (cx - bot_half + sway, hem_y),
    ], fill=c(C_VOID, 110))

    # ---- hood: rounded cap sitting on shoulders ----
    hood_cy = shoulder_y - 70 * s
    hood_w = 78 * s
    hood_h = 120 * s
    draw.ellipse(
        [cx - hood_w, hood_cy - hood_h, cx + hood_w, hood_cy + hood_h * 0.55],
        fill=c(C_INK, 255),
    )
    # extend hood sides down to shoulders
    draw.rectangle(
        [cx - hood_w * 0.92, hood_cy, cx + hood_w * 0.92, shoulder_y + 4],
        fill=c(C_INK, 255),
    )

    # ---- face void inside hood ----
    face_cx = cx + 8 * s * facing
    face_cy = hood_cy + 10 * s
    face_rx, face_ry = 36 * s, 52 * s
    draw.ellipse(
        [face_cx - face_rx, face_cy - face_ry, face_cx + face_rx, face_cy + face_ry],
        fill=c(C_VOID, 255),
    )
    # faint inner face glow (not skin, just starlight)
    draw.ellipse(
        [face_cx - face_rx * 0.7, face_cy - face_ry * 0.7,
         face_cx + face_rx * 0.7, face_cy + face_ry * 0.7],
        fill=c(C_DEEP, 200),
    )

    # ---- star eyes ----
    for side in (-1, 1):
        ex = face_cx + side * 13 * s
        ey = face_cy - 4 * s
        pulse = 0.78 + 0.22 * math.sin(t * 2.0 + side)
        glow_disc(draw, ex, ey, 10 * s * pulse * glow_boost, C_ICE, alpha=255)
        glow_disc(draw, ex, ey, 5 * s * pulse, C_GOLD, alpha=255)
        glow_disc(draw, ex, ey, 2.0 * s, C_SILVER, alpha=255)
        L = 15 * s * pulse * glow_boost
        draw.line([ex - L, ey, ex + L, ey], fill=c(C_ICE, 150), width=max(1, int(2 * s)))
        draw.line([ex, ey - L, ex, ey + L], fill=c(C_ICE, 150), width=max(1, int(2 * s)))

    # constellation freckles
    for fx, fy in ((-10, 12), (2, 20), (14, 8), (-2, -16)):
        glow_disc(draw, face_cx + fx * s, face_cy + fy * s, 1.6 * s, C_ICE, alpha=150)

    # ---- neon trim ----
    trim = C_CYAN if glow_boost < 1.4 else C_GOLD
    # hood rim arc
    draw.arc(
        [face_cx - face_rx - 10 * s, face_cy - face_ry - 12 * s,
         face_cx + face_rx + 10 * s, face_cy + face_ry + 12 * s],
        start=160, end=380, fill=c(trim, 220), width=max(2, int(3.5 * s)),
    )
    # shoulder edges
    draw.line([(cx - top_half, shoulder_y), (cx - hood_w * 0.9, hood_cy + 20 * s)],
              fill=c(trim, 180), width=max(2, int(3 * s)))
    draw.line([(cx + top_half, shoulder_y), (cx + hood_w * 0.9, hood_cy + 20 * s)],
              fill=c(trim, 180), width=max(2, int(3 * s)))
    # center seam
    draw.line([(cx, hood_cy - hood_h * 0.3), (cx, hem_y)],
              fill=c(trim, 90), width=max(1, int(1.5 * s)))
    # hem glow (soft, not a hard bar)
    for i in range(7):
        hx = cx + (-bot_half * 0.85 + i * bot_half * 1.7 / 6) + sway
        glow_disc(draw, hx, hem_y, 8 * s, C_GOLD, alpha=120)

    # ---- chest amulet sigil ----
    ax, ay = cx, shoulder_y + 70 * s
    glow_disc(draw, ax, ay, 16 * s, C_MAGENTA, alpha=190)
    for ang in range(0, 360, 72):
        a0 = math.radians(ang + t * 25)
        glow_disc(draw, ax + math.cos(a0) * 11 * s, ay + math.sin(a0) * 11 * s, 2.4 * s, C_GOLD, alpha=210)

    # ---- crystal staff (held at the side, subtle shaft) ----
    sx = cx + 105 * s * facing
    staff_top = hood_cy - 55 * s
    staff_bot = hem_y - 80 * s
    # dark violet shaft (not a bright white pole)
    draw.line([(sx, staff_bot), (sx, staff_top)], fill=c(C_VIOLET, 210), width=max(6, int(9 * s)))
    draw.line([(sx, staff_bot), (sx, staff_top)], fill=c(C_INK, 160), width=max(3, int(5 * s)))
    # gold grip rings
    for k in range(3):
        ry = staff_bot + (staff_top - staff_bot) * (0.28 + k * 0.20)
        draw.line([(sx - 8 * s, ry), (sx + 8 * s, ry)], fill=c(C_GOLD, 160), width=max(2, int(2.5 * s)))
    # crystal head (diamond)
    oy = staff_top - 35 * s
    draw.polygon([
        (sx, oy - 42 * s), (sx + 28 * s, oy),
        (sx, oy + 38 * s), (sx - 28 * s, oy),
    ], fill=c(C_TEAL, 240))
    draw.polygon([
        (sx, oy - 42 * s), (sx + 11 * s, oy), (sx, oy + 22 * s),
    ], fill=c(C_ICE, 130))
    glow_disc(draw, sx, oy, 32 * s, C_GOLD, alpha=110)
    glow_disc(draw, sx, oy, 14 * s, C_ICE, alpha=190)

    # ---- floating rune orbs ----
    for i in range(5):
        ang = t * 0.7 + i * 2.2
        r = (130 + 16 * math.sin(t + i)) * s
        ox = cx + r * math.cos(ang)
        oy = shoulder_y + 80 * s + r * 0.55 * math.sin(ang)
        glow_disc(draw, ox, oy, 5 * s, C_ROSE if i % 2 else C_CYAN, alpha=185)

    return layer_to_np(layer)


def paint_chrome_geometry(t: float) -> np.ndarray:
    """Chrome wireframe polyhedra / neon monoliths."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    def c(color, a):
        return (int(color[0] * 255), int(color[1] * 255), int(color[2] * 255), int(a))

    # ground plane grid (perspective)
    horizon = H * 0.62
    for i in range(12):
        y = horizon + (i**1.7) * 28
        if y > H:
            break
        draw.line([0, y, W, y], fill=c(C_TEAL, 40 + i * 6), width=1 + i // 4)
    for i in range(15):
        x0 = W * 0.5 + (i - 7) * 30
        x1 = W * 0.5 + (i - 7) * 220
        draw.line([x0, horizon, x1, H], fill=c(C_CYAN, 50), width=2)

    # monoliths
    mono_data = [
        (0.18, 0.38, 0.07, 0.42, C_SILVER, C_CYAN),
        (0.38, 0.30, 0.09, 0.52, C_SILVER, C_MAGENTA),
        (0.62, 0.34, 0.08, 0.48, C_SILVER, C_GOLD),
        (0.84, 0.42, 0.06, 0.38, C_SILVER, C_ICE),
    ]
    for fx, fy, fw, fh, body, edge in mono_data:
        x = fx * W
        y = fy * H
        w = fw * W
        h = fh * H
        # prism
        pts = [(x - w, y), (x + w, y), (x + w, y + h), (x - w, y + h)]
        draw.polygon(pts, fill=c(C_INK, 200))
        draw.rectangle([x - w, y, x + w, y + h], outline=c(edge, 200), width=3)
        # face split
        draw.line([(x, y), (x, y + h)], fill=c(body, 120), width=2)
        draw.line([(x - w, y), (x, y - h * 0.12), (x + w, y)], fill=c(edge, 220), width=3)
        # neon inlay
        for k in range(5):
            yy = y + h * (k + 1) / 6
            glow = 80 + 60 * math.sin(t * 1.3 + k + fx * 8)
            draw.line([(x - w * 0.7, yy), (x + w * 0.7, yy)], fill=c(edge, int(glow)), width=2)
        glow_disc(draw, x, y + h * 0.2, w * 0.35, edge, alpha=50)

    # floating chrome torus (as glowing rings)
    cx, cy = W * 0.5, H * 0.28
    for i, rr in enumerate((90, 70, 50)):
        ang = t * (0.4 + i * 0.15)
        # ellipse as tilted ring
        rx, ry = rr, rr * 0.35
        bbox = [cx - rx, cy - ry + i * 8, cx + rx, cy + ry + i * 8]
        draw.ellipse(bbox, outline=c(C_ICE if i % 2 == 0 else C_ROSE, 180), width=3)
        # highlight
        hx = cx + rx * math.cos(ang)
        hy = cy + ry * math.sin(ang) + i * 8
        glow_disc(draw, hx, hy, 6, C_GOLD, alpha=220)

    return layer_to_np(layer)


def paint_portal(t: float) -> np.ndarray:
    """Star tunnel / astral gate."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    def c(color, a):
        return (int(color[0] * 255), int(color[1] * 255), int(color[2] * 255), int(a))

    cx, cy = W * 0.5, H * 0.48
    # concentric speed rings
    for i in range(14):
        r = 40 + i * 55 + 18 * math.sin(t * 2 + i * 0.5)
        a = int(max(20, 180 - i * 12))
        col = C_CYAN if i % 2 == 0 else C_MAGENTA
        draw.ellipse([cx - r, cy - r * 1.15, cx + r, cy + r * 1.15], outline=c(col, a), width=max(2, 6 - i // 3))

    # radial streaks
    for i in range(36):
        ang = i * math.pi / 18 + t * 0.25
        r0 = 80 + 30 * math.sin(t * 3 + i)
        r1 = 380 + 120 * math.sin(t + i * 0.3)
        x0 = cx + r0 * math.cos(ang)
        y0 = cy + r0 * math.sin(ang) * 1.15
        x1 = cx + r1 * math.cos(ang)
        y1 = cy + r1 * math.sin(ang) * 1.15
        draw.line([x0, y0, x1, y1], fill=c(C_ICE if i % 3 else C_GOLD, 90), width=2)

    # blazing core
    glow_disc(draw, cx, cy, 70, C_GOLD, alpha=230)
    glow_disc(draw, cx, cy, 40, C_ICE, alpha=255)
    glow_disc(draw, cx, cy, 18, C_SILVER, alpha=255)

    return layer_to_np(layer)


def paint_rune_circle(t: float, cx: float, cy: float, r: float) -> np.ndarray:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    def c(color, a):
        return (int(color[0] * 255), int(color[1] * 255), int(color[2] * 255), int(a))

    # large floor circle (perspective)
    draw.ellipse([cx - r, cy - r * 0.32, cx + r, cy + r * 0.32], outline=c(C_CYAN, 200), width=5)
    draw.ellipse([cx - r * 0.75, cy - r * 0.24, cx + r * 0.75, cy + r * 0.24], outline=c(C_MAGENTA, 170), width=3)
    draw.ellipse([cx - r * 0.45, cy - r * 0.15, cx + r * 0.45, cy + r * 0.15], outline=c(C_GOLD, 190), width=3)

    # rune marks around ellipse
    for i in range(16):
        ang = t * 0.25 + i * math.pi / 8
        x = cx + r * math.cos(ang)
        y = cy + r * 0.32 * math.sin(ang)
        glow_disc(draw, x, y, 10, C_GOLD if i % 2 else C_ICE, alpha=200)
        # small glyph bar
        draw.line([x - 8, y, x + 8, y], fill=c(C_SILVER, 180), width=2)
        if i % 4 == 0:
            draw.line([x, y - 10, x, y + 10], fill=c(C_SILVER, 180), width=2)

    # rising energy columns
    for i in range(5):
        ang = i * 2.3 + t * 0.3
        x = cx + r * 0.55 * math.cos(ang)
        y = cy + r * 0.18 * math.sin(ang)
        for k in range(8):
            yy = y - k * 28 - 20 * math.sin(t * 2 + k)
            glow_disc(draw, x + 8 * math.sin(t * 1.5 + k), yy, 7 - k * 0.5,
                      C_ROSE if i % 2 else C_CYAN, alpha=int(200 - k * 18))
    return layer_to_np(layer)


def paint_title_card(t: float) -> np.ndarray:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    font_big = load_font(128)
    font_sub = load_font(48)

    def c(color, a):
        return (int(color[0] * 255), int(color[1] * 255), int(color[2] * 255), int(a))

    # decorative line
    y0 = H * 0.18
    draw.line([W * 0.2, y0, W * 0.8, y0], fill=c(C_GOLD, 200), width=3)
    glow_disc(draw, W * 0.5, y0, 10, C_GOLD, alpha=220)

    title = "ASTRAL AGE"
    # glow behind text
    for dx, dy, a in ((0, 0, 80), (4, 4, 50), (-4, -4, 50)):
        draw.text((W * 0.5 + dx, y0 + 70 + dy), title, font=font_big, fill=c(C_CYAN, a), anchor="mm")
    draw.text((W * 0.5, y0 + 70), title, font=font_big, fill=c(C_SILVER, 255), anchor="mm")

    sub = "PILOT · STARWEAVER CHRONICLES"
    draw.text((W * 0.5, y0 + 170), sub, font=font_sub, fill=c(C_ROSE, 230), anchor="mm")

    draw.line([W * 0.25, y0 + 230, W * 0.75, y0 + 230], fill=c(C_CYAN, 160), width=2)
    return layer_to_np(layer)


def paint_lights(t: float) -> np.ndarray:
    """Lens flares / light rays / vignette-ish atmosphere."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    # soft diagonal rays
    for i in range(5):
        x = W * (0.15 + 0.18 * i) + 30 * math.sin(t * 0.3 + i)
        draw.polygon(
            [(x - 40, 0), (x + 40, 0), (x + 120, H), (x - 120, H)],
            fill=(255, 220, 180, 12),
        )
    # floating dust
    rng = np.random.default_rng(99)
    for i in range(40):
        x = (rng.random() + 0.02 * math.sin(t + i)) * W
        y = (rng.random() + 0.01 * math.cos(t * 0.7 + i)) * H
        glow_disc(draw, x, y, 2 + rng.random() * 4, C_GOLD if i % 3 == 0 else C_ICE, alpha=90)
    return layer_to_np(layer)


# ---------------------------------------------------------------------------
# Shot compositions (each is a continuous animation)
# ---------------------------------------------------------------------------
def render_frame(shot: int, local_t: float, rng: np.random.Generator) -> np.ndarray:
    """local_t is seconds within the shot [0, SHOT_SEC)."""
    t = shot * SHOT_SEC + local_t  # global time
    # shared animated nebula (seeded per shot for stable look)
    if not hasattr(render_frame, "_neb"):
        render_frame._neb = {}
    if shot not in render_frame._neb:
        render_frame._neb[shot] = paint_nebula(np.random.default_rng(1000 + shot), t)
    base = render_frame._neb[shot].copy()

    stars = paint_stars(np.random.default_rng(2000 + shot), t, n=280)
    base = composite(base, stars)

    if shot == 0:
        # OPENING: giant sigil sky + hooded traveller approaching
        sig = paint_sigil(W * 0.5, H * 0.34, W * 0.42, rot=t * 0.15, hue=C_CYAN, secondary=C_GOLD, t=t)
        base = composite(base, sig)
        trav = paint_traveller(W * 0.52, H * 0.92, 1.35, t, glow_boost=1.3, facing=-1)
        base = composite(base, trav)
        lights = paint_lights(t)
        base = composite(base, lights)

    elif shot == 1:
        # CRYSTAL VISTA
        cry = paint_crystals(t, seed=7)
        base = composite(base, cry)
        sig = paint_sigil(W * 0.72, H * 0.22, W * 0.22, rot=-t * 0.2, hue=C_ROSE, secondary=C_CYAN, t=t)
        base = composite(base, sig)
        trav = paint_traveller(W * 0.30, H * 0.88, 1.05, t, glow_boost=1.0, facing=1)
        base = composite(base, trav)

    elif shot == 2:
        # CHARACTER CLOSE-UP
        trav = paint_traveller(W * 0.5, H * 1.05, 2.15, t, glow_boost=1.5, facing=1)
        base = composite(base, trav)
        sig = paint_sigil(W * 0.5, H * 0.28, W * 0.55, rot=t * 0.12, hue=C_MAGENTA, secondary=C_ICE, t=t)
        base = composite(base, sig)
        lights = paint_lights(t)
        base = composite(base, lights)

    elif shot == 3:
        # SPELL CASTING / RUNE CIRCLE
        runes = paint_rune_circle(t, W * 0.5, H * 0.62, W * 0.42)
        base = composite(base, runes)
        trav = paint_traveller(W * 0.5, H * 0.78, 1.45, t, glow_boost=1.6, facing=1)
        base = composite(base, trav)
        sig = paint_sigil(W * 0.5, H * 0.30, W * 0.28, rot=t * 0.4, hue=C_GOLD, secondary=C_CYAN, t=t)
        base = composite(base, sig)

    elif shot == 4:
        # PORTAL / STAR TUNNEL
        portal = paint_portal(t)
        base = composite(base, portal)
        trav = paint_traveller(W * 0.5, H * 1.02, 1.25, t, glow_boost=1.4, facing=-1)
        base = composite(base, trav)

    elif shot == 5:
        # CHROME TEMPLE
        geo = paint_chrome_geometry(t)
        base = composite(base, geo)
        trav = paint_traveller(W * 0.68, H * 0.86, 1.15, t, glow_boost=1.1, facing=-1)
        base = composite(base, trav)
        sig = paint_sigil(W * 0.30, H * 0.26, W * 0.24, rot=t * 0.25, hue=C_ICE, secondary=C_GOLD, t=t)
        base = composite(base, sig)

    elif shot == 6:
        # CLIMAX: casting toward a starburst
        burst_x, burst_y = W * 0.5, H * 0.30
        sig = paint_sigil(burst_x, burst_y, W * 0.50, rot=t * 0.35, hue=C_GOLD, secondary=C_MAGENTA, t=t)
        base = composite(base, sig)
        # extra radial burst
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer, "RGBA")
        for i in range(28):
            ang = i * math.pi / 14 + t * 0.1
            r1 = 120 + 280 * abs(math.sin(t * 1.2 + i * 0.4))
            x1 = burst_x + r1 * math.cos(ang)
            y1 = burst_y + r1 * math.sin(ang)
            draw.line([burst_x, burst_y, x1, y1], fill=(255, 220, 120, 50), width=3)
        base = composite(base, layer_to_np(layer))
        trav = paint_traveller(W * 0.5, H * 0.95, 1.55, t, glow_boost=1.8, facing=1)
        base = composite(base, trav)

    else:
        # CLOSING: silhouette remembered + title
        sig = paint_sigil(W * 0.5, H * 0.42, W * 0.38, rot=t * 0.1, hue=C_ROSE, secondary=C_GOLD, t=t)
        base = composite(base, sig)
        trav = paint_traveller(W * 0.5, H * 0.88, 1.25, t, glow_boost=1.2, facing=1)
        base = composite(base, trav)
        title = paint_title_card(t)
        base = composite(base, title)
        lights = paint_lights(t)
        base = composite(base, lights)

    base = bloom(base, threshold=0.58, radius=12, strength=0.5)
    # gentle filmic contrast
    base = clamp01(base * 1.05 - 0.01)
    # vignette
    yy = np.linspace(-1, 1, H, dtype=np.float32)[:, None]
    xx = np.linspace(-1, 1, W, dtype=np.float32)[None, :]
    vig = 1.0 - 0.28 * (xx**2 + yy**2)
    base = clamp01(base * vig[..., None])
    return base


def save_frame(rgb: np.ndarray, path: Path) -> None:
    img = Image.fromarray((clamp01(rgb) * 255).astype(np.uint8), mode="RGB")
    img.save(path, format="JPEG", quality=92, subsampling=0)


# ---------------------------------------------------------------------------
# Original synth score (pure numpy oscillators — no samples)
# ---------------------------------------------------------------------------
def adsr(n, sr, a, d, s, r):
    env = np.zeros(n, dtype=np.float32)
    a_n, d_n, r_n = int(a * sr), int(d * sr), int(r * sr)
    s_n = max(0, n - a_n - d_n - r_n)
    idx = 0
    if a_n:
        env[:a_n] = np.linspace(0, 1, a_n)
        idx = a_n
    if d_n:
        env[idx : idx + d_n] = np.linspace(1, s, d_n)
        idx += d_n
    if s_n:
        env[idx : idx + s_n] = s
        idx += s_n
    if r_n and idx < n:
        env[idx:] = np.linspace(env[idx - 1] if idx else s, 0, n - idx)
    return env


def synth_pad(freq, dur, sr=44100, detune=0.008, amp=0.18):
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    # detuned saw-ish stack
    sig = np.zeros(n, dtype=np.float32)
    for dt, a in ((0.0, 1.0), (detune, 0.7), (-detune * 1.3, 0.7), (2 * detune, 0.4)):
        f = freq * (1 + dt)
        # band-limited-ish saw via harmonic sum
        for h in range(1, 10):
            sig += (a / h) * np.sin(2 * np.pi * f * h * t + h * 0.3)
    sig /= 8.0
    # slow filter movement via simple one-pole
    y = np.zeros_like(sig)
    alpha = 0.02 + 0.015 * np.sin(2 * np.pi * 0.07 * t)
    acc = 0.0
    for i in range(n):
        acc += alpha[i] * (sig[i] - acc)
        y[i] = acc
    env = adsr(n, sr, 1.2, 0.8, 0.7, 1.5)
    return y * env * amp


def synth_bell(freq, dur, sr=44100, amp=0.22):
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    # FM bell
    mod = np.sin(2 * np.pi * freq * 1.41 * t) * np.exp(-t * 3.5) * 3.5
    sig = np.sin(2 * np.pi * freq * t + mod)
    sig += 0.4 * np.sin(2 * np.pi * freq * 2.02 * t) * np.exp(-t * 5)
    env = np.exp(-t * 2.2)
    return sig * env * amp


def synth_sub(freq, dur, sr=44100, amp=0.20):
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    sig = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(2 * np.pi * freq * 2 * t)
    env = adsr(n, sr, 0.4, 0.3, 0.85, 1.2)
    return sig * env * amp


def reverb(sig, sr=44100):
    out = sig.copy()
    for delay_ms, gain in ((47, 0.28), (83, 0.22), (127, 0.16), (211, 0.12), (293, 0.08)):
        d = int(sr * delay_ms / 1000)
        out[d:] += sig[:-d] * gain
    return out


def build_score(path: Path, duration: float = DURATION, sr: int = 44100):
    n = int(duration * sr)
    mix = np.zeros(n, dtype=np.float32)

    # Chord progression: Am - F - C - G  (open, hopeful New Age)
    # Frequencies (A minor / aeolian-ish with lifts)
    A2, C3, E3, F2, G2 = 110.0, 130.81, 164.81, 87.31, 98.0
    chords = [
        [A2, C3, E3, 220.0],
        [F2, A2, C3, 174.61],
        [C3, E3, G2 * 2, 261.63],
        [G2, C3, E3 * 0.9, 196.0],
    ]

    # pads every 8 seconds
    for i in range(int(duration // 8) + 1):
        ch = chords[i % len(chords)]
        start = int(i * 8 * sr)
        seg_dur = 9.5
        for j, f in enumerate(ch):
            voice = synth_pad(f * (1.0 if j < 3 else 1.0), seg_dur, sr, amp=0.10 if j else 0.14)
            end = min(n, start + len(voice))
            if start < n:
                mix[start:end] += voice[: end - start]

    # crystalline bell motif (every 4s, pentatonic)
    scale = [440.0, 493.88, 554.37, 659.25, 739.99, 880.0]
    for i in range(int(duration // 2)):
        if i % 2 == 0:
            f = scale[i % len(scale)]
            start = int((i * 2 + 0.5) * sr)
            bell = synth_bell(f, 2.5, sr, amp=0.12)
            end = min(n, start + len(bell))
            if start < n:
                mix[start:end] += bell[: end - start]

    # sub pulses on the downbeats
    for i in range(int(duration // 4)):
        start = int(i * 4 * sr)
        sub = synth_sub([A2, F2, C3 / 2, G2][i % 4], 3.5, sr, amp=0.16)
        end = min(n, start + len(sub))
        if start < n:
            mix[start:end] += sub[: end - start]

    # noise whoosh at shot boundaries
    rng = np.random.default_rng(42)
    for i in range(1, N_SHOTS):
        start = int((i * SHOT_SEC - 0.6) * sr)
        length = int(1.4 * sr)
        if start < 0:
            continue
        noise = rng.normal(0, 1, length).astype(np.float32)
        # smooth envelope
        env = np.sin(np.linspace(0, math.pi, length, dtype=np.float32)) ** 2
        # band-ish: high-passed by differencing
        noise = np.diff(noise, prepend=0.0) * env * 0.08
        end = min(n, start + length)
        mix[start:end] += noise[: end - start]

    mix = reverb(mix, sr)
    # soft clip + normalize
    mix = np.tanh(mix * 1.4) * 0.85
    peak = np.max(np.abs(mix)) or 1.0
    mix = mix / peak * 0.92

    # stereo widen: slight delay on right
    left = mix
    right = np.concatenate([np.zeros(120, dtype=np.float32), mix[:-120]])
    stereo = np.stack([left, right], axis=1)

    # write WAV
    data = (np.clip(stereo, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "w") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())
    print(f"score -> {path} ({duration:.1f}s)")


# ---------------------------------------------------------------------------
# Main render + encode
# ---------------------------------------------------------------------------
def render_all() -> None:
    FRAMES.mkdir(parents=True, exist_ok=True)
    # overwrite in place (no bulk delete)
    total = N_FRAMES
    for fi in range(total):
        gt = fi / FPS
        shot = min(N_SHOTS - 1, int(gt // SHOT_SEC))
        local_t = gt - shot * SHOT_SEC
        rng = np.random.default_rng(shot * 10000 + fi)
        rgb = render_frame(shot, local_t, rng)
        path = FRAMES / f"f_{fi:05d}.jpg"
        save_frame(rgb, path)
        if fi % 48 == 0 or fi == total - 1:
            print(f"frame {fi+1}/{total}  t={gt:.2f}s  shot={shot+1}", flush=True)
    print(f"wrote {total} frames")


def encode_video() -> None:
    if not AUDIO_PATH.exists():
        build_score(AUDIO_PATH)
    cmd = [
        "ffmpeg", "-y",
        "-framerate", str(FPS),
        "-i", str(FRAMES / "f_%05d.jpg"),
        "-i", str(AUDIO_PATH),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-profile:v", "high",
        "-crf", "18",
        "-preset", "medium",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        "-movflags", "+faststart",
        str(VIDEO_PATH),
    ]
    print("encoding:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    # probe
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=codec_name,width,height",
         "-of", "json", str(VIDEO_PATH)],
        text=True,
    )
    print(out)
    size = VIDEO_PATH.stat().st_size
    print(f"video.mp4 size: {size/1e6:.2f} MB")
    if size > 100 * 1024 * 1024:
        print("WARNING: over 100 MiB", file=sys.stderr)


def preview_stills() -> None:
    """Write mid-shot stills for visual QA."""
    BUILD.mkdir(parents=True, exist_ok=True)
    for shot in range(N_SHOTS):
        local_t = SHOT_SEC * 0.5
        rgb = render_frame(shot, local_t, np.random.default_rng(shot))
        save_frame(rgb, BUILD / f"preview_shot{shot}.jpg")
        print(f"preview shot {shot+1}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "preview":
        preview_stills()
    elif mode == "audio":
        build_score(AUDIO_PATH)
    elif mode == "frames":
        render_all()
    elif mode == "encode":
        encode_video()
    else:
        build_score(AUDIO_PATH)
        render_all()
        encode_video()
        print("done:", VIDEO_PATH)
