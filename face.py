"""Ultron's face, drawn from real images with Braille dots (2x4 dots per terminal cell).

Two styles (config.FACE_STYLE, or /face in the app):
  orb   assets/ultron_orb.webp   a blue energy core. Idle: slow breathing. Thinking: it spins and
                                 crackles. Speaking: it pulsates with the voice.
  head  assets/ultron_head.png   the robot's head, built the same way as Zola's face (image -> dots).
                                 Speaking: the jaw drops and the red eyes and accents pulse.

Needs a terminal with truecolor and Braille glyphs (Windows Terminal is fine).
render(mood, tick, blink, offset) -> rich.text.Text      moods: idle thinking speaking listening error
"""
import math
import os
import random

import numpy as np
from PIL import Image, ImageFilter
from rich.text import Text

import config

COLS, ROWS = 56, 27                 # terminal cells
W, H = COLS * 2, ROWS * 4           # dots
HERE = os.path.dirname(os.path.abspath(__file__))
ORB_SRC = os.path.join(HERE, "assets", "ultron_orb.webp")
HEAD_SRC = os.path.join(HERE, "assets", "ultron_head.png")
STYLES = ("orb", "head")

STATUS = {"idle": "DORMANT", "thinking": "CALCULATING", "listening": "LISTENING",
          "speaking": "SPEAKING", "error": "CORRUPTED"}
MOODS = tuple(STATUS)

# colour of the lit dots per mood (the brightest levels wash toward white)
BASE = {
    "orb":  {"idle": (45, 150, 255), "thinking": (110, 215, 255), "speaking": (70, 190, 255),
             "listening": (255, 176, 0), "error": (255, 70, 60)},
    "head": {"idle": (178, 190, 206), "thinking": (150, 205, 255), "speaking": (206, 216, 230),
             "listening": (255, 190, 70), "error": (255, 255, 255)},
}
RED = {"idle": (255, 55, 45), "thinking": (255, 105, 60), "speaking": (255, 70, 55),
       "listening": (255, 140, 40), "error": (255, 255, 255)}      # head: eyes and glowing accents

BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) + 0.5) / 16
THR = np.tile(BAYER, (H // 4, W // 4))
WEIGHTS = np.array([[0x01, 0x08], [0x02, 0x10], [0x04, 0x20], [0x40, 0x80]])   # braille dot bits
YY, XX = np.mgrid[0:H, 0:W]


# ---------------------------------------------------------------- image prep
def _crop_resize(path, box):
    im = Image.open(path).convert("RGB").crop(box)
    return im.resize((W * 2, H * 2), Image.LANCZOS)


def _pool(a):
    p = a.reshape(H, 2, W, 2)
    return 0.55 * p.mean(axis=(1, 3)) + 0.45 * p.max(axis=(1, 3))


def _sharpen(v, sigma, amount):
    blur = np.asarray(Image.fromarray((np.clip(v, 0, 1) * 255).astype("uint8"), "L")
                      .filter(ImageFilter.GaussianBlur(sigma))) / 255
    return np.clip(v + amount * (v - blur), 0, 1)


def _blur(a, sigma):
    return np.asarray(Image.fromarray((np.clip(a, 0, 1) * 255).astype("uint8"), "L")
                      .filter(ImageFilter.GaussianBlur(sigma))) / 255


def _load_orb():
    rgb = np.asarray(_crop_resize(ORB_SRC, (28, 114, 488, 556))).astype(float) / 255
    lum = 0.25 * rgb[..., 0] + 0.35 * rgb[..., 1] + 0.40 * rgb[..., 2]
    v = np.clip((lum - 0.30) / 0.70, 0, 1)
    v = _pool(v)
    v = np.clip(v / max(np.percentile(v, 99.7), 1e-6), 0, 1)
    return _sharpen(v, 2.5, 1.2) ** 1.25


def _load_head():
    """Returns (field, red) in dot resolution. The head is separated from the grey backdrop by its
    surface detail (the backdrop is smooth), then shaded by luminance."""
    rgb = np.asarray(_crop_resize(HEAD_SRC, (20, 10, 455, 428))).astype(float) / 255
    lum = rgb @ np.array([0.299, 0.587, 0.114])
    gx = np.abs(np.diff(lum, axis=1, prepend=lum[:, :1]))
    gy = np.abs(np.diff(lum, axis=0, prepend=lum[:1, :]))
    detail = _blur(np.clip((gx + gy) * 6, 0, 1), 5)
    mask = _blur((detail > 0.16).astype(float), 5)
    mask = np.clip(mask * 1.6 - 0.1, 0, 1)
    v = np.clip((lum - 0.16) / 0.84, 0, 1) * mask
    v = _pool(v)
    v = np.clip(v / max(np.percentile(v, 99.5), 1e-6), 0, 1)
    v = _sharpen(v, 2.0, 0.9) ** 0.9
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    red = np.clip((r - 1.35 * np.maximum(g, b) - 0.04) * 3.0, 0, 1) * (r > 0.38)
    red = np.clip(_pool(_blur(red, 1.5)) * 2.2, 0, 1)
    return v, red


# feature boxes as fractions of the (cropped) head picture
EYES = [(0.38, 0.31, 0.49, 0.38), (0.68, 0.335, 0.78, 0.41)]
JAW = (0.51, 0.636, 0.703, 0.70)    # the lower lip along the mouth seam: this thin strip drops while speaking
MAX_JAW = 3                          # dots


def _box(b):
    return int(b[0] * W), int(b[1] * H), int(b[2] * W), int(b[3] * H)


_cache = {}


def _data(style):
    if style not in _cache:
        if style == "orb":
            _cache[style] = {"v": _load_orb()}
        else:
            v, red = _load_head()
            _cache[style] = {"v": v, "red": red}
    return _cache[style]


_state = {"style": config.FACE_STYLE if getattr(config, "FACE_STYLE", "head") in STYLES else "head",
          "env": 0.0, "env_t": 0.0, "jaw": 0, "jaw_t": 0}


def style() -> str:
    return _state["style"]


def set_style(name: str) -> bool:
    if name not in STYLES:
        return False
    _state["style"] = name
    _data(name)
    return True


def _palette(rgb):
    r, g, b = rgb
    out = []
    for lvl in range(10):
        k = 0.14 + 0.86 * (lvl / 9) ** 1.15
        rr, gg, bb = int(r * k), int(g * k), int(b * k)
        if lvl >= 8:                       # hot core: wash toward white
            m = (lvl - 7) * 0.2
            rr, gg, bb = (int(c + (255 - c) * m) for c in (rr, gg, bb))
        out.append(f"#{rr:02x}{gg:02x}{bb:02x}")
    return out


PAL = {s: {m: _palette(c) for m, c in BASE[s].items()} for s in STYLES}
RED_PAL = {m: _palette(c) for m, c in RED.items()}
BG = {s: {m: "#{:02x}{:02x}{:02x}".format(*(int(c * 0.15) for c in BASE[s][m])) for m in MOODS} for s in STYLES}


def _envelope(mood: str, tick: int) -> float:
    """A speech-like loudness curve 0..1: bursts with brief gaps, eased."""
    st = _state
    if mood == "speaking":
        if tick % 2 == 0:
            st["env_t"] = 0.0 if tick % 7 in (5, 6) else random.random() ** 0.8
        st["env"] += (st["env_t"] - st["env"]) * 0.6
    elif mood == "listening":
        st["env"] = 0.5 + 0.5 * math.sin(tick * 0.35)
    else:
        st["env"] *= 0.7
    return st["env"]


# ---------------------------------------------------------------- orb
def _orb_field(mood, tick, env):
    v = _data("orb")["v"]
    if mood == "thinking":
        ang, zoom, bright = tick * 0.16, 1.0 + 0.02 * math.sin(tick * 0.5), 1.0
    elif mood == "speaking":
        ang, zoom, bright = tick * 0.025, 1.0 + 0.10 * env, 0.80 + 0.55 * env
    elif mood == "listening":
        ang, zoom, bright = math.sin(tick * 0.08) * 0.05, 1.0 + 0.05 * env, 0.9 + 0.2 * env
    elif mood == "error":
        ang, zoom, bright = random.uniform(-0.2, 0.2), 1.0 + random.uniform(-0.05, 0.05), random.choice((0.5, 1.2))
    else:                                                                    # idle: slow breathing
        ang, zoom, bright = tick * 0.008, 1.0 + 0.02 * math.sin(tick * 0.09), 0.88 + 0.1 * math.sin(tick * 0.09)
    cx, cy = W / 2, H / 2
    dx, dy = XX - cx, YY - cy
    c, s = math.cos(ang), math.sin(ang)
    sx = cx + (dx * c - dy * s) / zoom
    sy = cy + (dx * s + dy * c) / zoom
    ix, iy = sx.astype(int), sy.astype(int)
    ok = (ix >= 0) & (ix < W) & (iy >= 0) & (iy < H)
    out = np.where(ok, v[np.clip(iy, 0, H - 1), np.clip(ix, 0, W - 1)], 0.0)
    return np.clip(out * bright, 0, 1)


# ---------------------------------------------------------------- head
def _head_field(mood, tick, blink, env):
    d = _data("head")
    v, red = d["v"].copy(), d["red"].copy()
    eyes = [_box(b) for b in EYES]

    # eyes: blink (idle), scanner (thinking), flicker (error)
    for k, (x0, y0, x1, y1) in enumerate(eyes):
        if mood == "error" and tick % 5 in (0, 1, 3):
            v[y0:y1 + 1, x0:x1 + 1] *= 0.0
            red[y0:y1 + 1, x0:x1 + 1] *= 0.0
        elif blink and mood in ("idle", "listening"):
            red[y0:y1 + 1, x0:x1 + 1] *= 0.25
        elif mood == "thinking":
            sx = x0 + (tick * 2 + k * 7) % (x1 - x0 + 6) - 3
            red[y0:y1 + 1, max(x0, sx):max(x0, min(x1 + 1, sx + 3))] *= 0.0

    # speaking: the jaw slab drops (same idea as Zola's mouth), eyes and accents pulse
    if mood == "speaking":
        if tick % 2 == 0:
            _state["jaw_t"] = random.choice((0, 1, 1, 2, 2, MAX_JAW)) if tick % 7 not in (5, 6) else 0
        _state["jaw"] += int(np.sign(_state["jaw_t"] - _state["jaw"]))
        n = _state["jaw"]
        if n:
            x0, y0, x1, y1 = _box(JAW)
            for arr in (v, red):
                slab = arr[y0:y1 - n, x0:x1].copy()
                arr[y0 + n:y1, x0:x1] = slab
                arr[y0:y0 + n, x0:x1] = 0.0
        red = np.clip(red * (0.75 + 0.7 * env), 0, 1)
        v = np.clip(v * (0.92 + 0.14 * env), 0, 1)
    elif mood == "listening":
        red = np.clip(red * (0.8 + 0.5 * env), 0, 1)
    elif mood == "idle":
        red = np.clip(red * (0.85 + 0.15 * math.sin(tick * 0.12)), 0, 1)
    else:
        _state["jaw"] = _state["jaw_t"] = 0
    return v, red


# ---------------------------------------------------------------- render
def render(mood: str = "idle", tick: int = 0, blink: bool = False, offset: int = 0,
           label: str | None = None) -> Text:
    sty = _state["style"]
    env = _envelope(mood, tick)
    red = None
    if sty == "orb":
        field = _orb_field(mood, tick, env)
        noise = np.random.random((H, W)) * 0.22 - 0.11                     # crackling shimmer
        bits = np.clip(field * 1.2, 0, 1) > np.clip(THR + noise, 0, 1)
    else:
        field, red = _head_field(mood, tick, blink, env)
        bits = np.clip(field * 1.15, 0, 1) > THR
        bits |= red > 0.25
    bits &= (field > 0.05) | (red > 0.25 if red is not None else False)

    cell = field.reshape(ROWS, 4, COLS, 2)
    lvl = np.clip((0.6 * cell.max(axis=(1, 3)) + 0.4 * cell.mean(axis=(1, 3)) * 2) * 9.99, 0, 9).astype(int)
    empty = cell.max(axis=(1, 3)) < 0.06
    red_cell = None
    if red is not None:
        rc = red.reshape(ROWS, 4, COLS, 2)
        red_cell = rc.max(axis=(1, 3)) > 0.25
        lvl = np.where(red_cell, np.maximum(lvl, np.clip((rc.max(axis=(1, 3)) * 9.99).astype(int), 0, 9)), lvl)
        empty &= ~red_cell

    # hologram scan band (always) and a faster one while thinking
    band = (tick // 2) % (ROWS + 30) - 4
    lvl[max(0, band):max(0, min(ROWS, band + 1)), :] += 2
    if mood == "thinking":
        b2 = (tick * 2) % (ROWS + 6) - 3
        lvl[max(0, b2):max(0, min(ROWS, b2 + 2)), :] += 3

    # CRT scanlines in the empty background
    sl = np.zeros((H, W), bool)
    sl[1::4, :] = True
    sl[3::4, :] = True
    bits |= sl & np.repeat(np.repeat(empty, 4, axis=0), 2, axis=1)

    # glitching
    glitch_p = 0.2 if mood == "error" else (0.02 if tick % 40 < 2 else 0.0)
    if glitch_p:
        for y in range(H):
            if random.random() < glitch_p / 3:
                bits[y] = np.roll(bits[y], random.choice((-8, -4, 4, 8)))

    lvl = np.clip(lvl, 0, 9)
    codes = (bits.reshape(ROWS, 4, COLS, 2) * WEIGHTS[None, :, None, :]).sum(axis=(1, 3))
    lit = bits.reshape(ROWS, 4, COLS, 2).any(axis=(1, 3))

    pal, bg = PAL[sty][mood], BG[sty][mood]
    rpal = RED_PAL[mood]
    out = Text(no_wrap=True)
    for y in range(ROWS):
        run, style_ = "", None
        for x in range(COLS):
            code = int(codes[y, x])
            ch = chr(0x2800 + code) if code else " "
            if not lit[y, x] or (empty[y, x] and lvl[y, x] < 4):
                st = bg
            elif red_cell is not None and red_cell[y, x]:
                st = rpal[int(lvl[y, x])]
            else:
                st = pal[int(lvl[y, x])]
            if st != style_ and run:
                out.append(run, style=style_)
                run = ""
            style_ = st
            run += ch
        out.append(run, style=style_)
        out.append("\n")

    beat = {"idle": 10, "thinking": 2, "speaking": 4, "error": 1, "listening": 3}[mood]
    light = "●" if (tick // beat) % 2 == 0 else "○"
    shown = (label or STATUS[mood])[:COLS - 8]            # what he is doing right now, e.g. SEARCHING THE WEB
    out.append(f"{light} [ {shown} ]".center(COLS), style=pal[9])
    return out
