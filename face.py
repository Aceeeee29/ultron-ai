"""AEGIS face, drawn from real images with Braille dots (2x4 dots per terminal cell).

Two styles (config.FACE_STYLE, or /face in the app):
  orb   assets/aegis_orb.webp   a blue energy core. Idle: slow breathing. Thinking: radar sweep and flowing rings,
                                 crackles. Speaking: it pulsates with the voice.
  head  assets/aegis_head.png   the robot's head, built the same way as Zola's face (image -> dots).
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
ORB_SRC = os.path.join(HERE, "assets", "aegis_orb.webp")
HEAD_SRC = os.path.join(HERE, "assets", "aegis_head.png")
STYLES = ("hud", "orb", "head")

STATUS = {"idle": "DORMANT", "thinking": "CALCULATING", "listening": "LISTENING",
          "speaking": "SPEAKING", "error": "CORRUPTED"}
MOODS = tuple(STATUS)

# colour of the lit dots per mood (the brightest levels wash toward white)
BASE = {
    "hud":  {"idle": (30, 170, 255), "thinking": (70, 225, 255), "speaking": (50, 200, 255),
             "listening": (255, 176, 0), "error": (255, 70, 60)},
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
        if style == "hud":
            _cache[style] = {}
        elif style == "orb":
            _cache[style] = {"v": _load_orb()}
        else:
            v, red = _load_head()
            _cache[style] = {"v": v, "red": red}
    return _cache[style]


_state = {"style": config.FACE_STYLE if getattr(config, "FACE_STYLE", "hud") in STYLES else "hud",
          "env": 0.0, "env_t": 0.0, "jaw": 0, "jaw_t": 0, "rot": [0.0] * 4, "orot": [0.0] * 4}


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
_DX, _DY = XX - W / 2, YY - H / 2
RAD = np.hypot(_DX, _DY) / (min(W, H) / 2)          # 0 at the centre, ~1 at the rim
THETA = np.arctan2(_DY, _DX)


def _sweep(tick, speed, width):
    """A bright wedge that circles the core like a radar arm. Only brightness moves, never the picture."""
    d = (THETA - tick * speed + math.pi) % (2 * math.pi) - math.pi      # signed angle behind the arm
    return np.exp(-np.clip(-d, 0, None) / width) * (d <= 0)             # sharp leading edge, soft tail


def _ripple(tick, speed, count=2.0, inward=False):
    """Rings of light travelling outward (or inward) through the core."""
    t = tick * speed
    return 0.5 + 0.5 * np.cos((RAD * count - (-t if inward else t)) * 2 * math.pi)


def _orb_field(mood, tick, env):
    """The plasma ball, kept circular: three concentric layers turn at different speeds (blended
    smoothly), everything is masked to a disc, and a thin rim ring turns around it."""
    v = _data("orb")["v"]
    spd = {"idle": 1.0, "thinking": 7.0, "speaking": 2.0, "listening": 0.6, "error": 0.0}[mood]
    rot = _state["orot"]
    for i, sp in enumerate((0.030, -0.018, 0.010)):          # inner, middle, outer layer
        rot[i] += sp * spd
    rot[3] += 0.014 * (3.0 if mood == "thinking" else 1.0)     # rim ring

    if mood == "speaking":
        zoom, mod = 1.0 + 0.07 * env, 0.75 + 0.55 * env
    elif mood == "thinking":
        zoom, mod = 1.0 + 0.015 * math.sin(tick * 0.4), 0.85 + 0.35 * _sweep(tick, 0.22, 0.9)
    elif mood == "listening":
        zoom, mod = 1.0 + 0.03 * env, 0.85 + 0.2 * env
    elif mood == "error":
        zoom, mod = 1.0 + random.uniform(-0.04, 0.04), random.choice((0.4, 1.2))
    else:
        zoom, mod = 1.0 + 0.02 * math.sin(tick * 0.09), 0.88 + 0.10 * math.sin(tick * 0.09)

    wa = np.clip((0.45 - RAD) / 0.2, 0, 1)
    wc = np.clip((RAD - 0.60) / 0.2, 0, 1)
    weights = (wa, np.clip(1 - wa - wc, 0, 1), wc)
    out = np.zeros((H, W))
    for ang, w in zip(rot[:3], weights):
        c, s_ = math.cos(ang), math.sin(ang)
        sx = (W / 2 + (_DX * c - _DY * s_) / zoom).astype(int)
        sy = (H / 2 + (_DX * s_ + _DY * c) / zoom).astype(int)
        ok = (sx >= 0) & (sx < W) & (sy >= 0) & (sy < H)
        out += w * np.where(ok, v[np.clip(sy, 0, H - 1), np.clip(sx, 0, W - 1)], 0.0)

    disc = np.clip((0.93 - RAD) / 0.14, 0, 1)                      # soft round edge: no corners, no flat sides
    f = np.clip(out * mod, 0, 1) * disc
    rim = np.zeros((H, W))
    _put(rim, 0.975 * RP, 1.6, _arcs(rot[3], [(0.0, 2.2), (2.45, 1.4), (4.1, 1.9), (6.1, 0.18)]), 0.9)
    return np.clip(np.maximum(f, rim * (0.7 + 0.3 * mod)), 0, 1)


# ---------------------------------------------------------------- hud (drawn in code, crisp rings)
TAU = 2 * math.pi
RP = min(W, H) / 2                                   # radius in dots
DOTR = RAD * RP                                      # every dot's distance from the centre, in dots


def _band(r0, width):
    """Soft-edged ring of the given width (dots) at radius r0 (dots) -> (core 0..1, glow 0..1)."""
    d = np.abs(DOTR - r0)
    return np.clip(width / 2 + 0.7 - d, 0, 1), 0.28 * np.clip(1 - d / (width + 3), 0, 1)


def _arcs(rot, segs):
    a = (THETA - rot) % TAU
    m = np.zeros((H, W), bool)
    for start, length in segs:
        m |= (a >= start) & (a < start + length)
    return m


def _dashes(rot, n, duty):
    return (((THETA - rot) % TAU) / (TAU / n)) % 1 < duty


def _put(f, r0, width, mask, level):
    core, glow = _band(r0, width)
    shape = np.maximum(core, glow) if mask is None else np.maximum(core, glow) * mask
    np.maximum(f, shape * level, out=f)


def _hud_field(mood, tick, env):
    rot = _state["rot"]
    mult = {"idle": 1.0, "thinking": 5.0, "speaking": 1.8, "listening": 0.5, "error": 0.0}[mood]
    for i, sp in enumerate((0.022, -0.038, 0.032, 0.016)):
        rot[i] += sp * mult
    pulse = 1.6 * env if mood == "speaking" else 0.0           # the outer ring swells with the voice
    f = np.zeros((H, W))

    _put(f, 0.985 * RP, 1.0, _dashes(-rot[1], 72, 0.45), 0.45)                         # fine outer tick ring
    _put(f, 0.93 * RP + pulse, 4.2, _arcs(rot[0], [(0.0, 2.7), (2.95, 1.8), (4.95, 0.9), (5.95, 0.25)]), 1.0)
    _put(f, 0.80 * RP, 1.6, _dashes(rot[1], 40, 0.55), 0.8)                              # dashed ring
    _put(f, 0.68 * RP, 3.6, _arcs(rot[2], [(0.2, 1.7), (2.2, 2.3), (4.8, 1.2)]), 0.95)   # broken ring
    _put(f, 0.57 * RP, 2.2, None, 0.70)                                                  # full ring

    # wheel: eight spokes and short ticks between them, turning together
    rim = (DOTR > 0.31 * RP) & (DOTR < 0.55 * RP)
    ang = (THETA - rot[3]) % (TAU / 8)
    spoke = np.minimum(ang, TAU / 8 - ang) * DOTR < 1.2                                  # <= ~2.4 dots wide
    f = np.maximum(f, np.where(rim & spoke, 0.9, 0.0))
    tang = (THETA - rot[3] + TAU / 16) % (TAU / 8)
    tick_ = np.abs(tang - TAU / 16) * DOTR < 0.7
    f = np.maximum(f, np.where((DOTR > 0.37 * RP) & (DOTR < 0.47 * RP) & tick_, 0.85, 0.0))
    _put(f, 0.27 * RP, 2.6, None, 1.0)                                                   # hub ring

    if mood == "thinking":
        bright = 0.65 + 0.5 * _sweep(tick, 0.22, 0.9)
    elif mood == "speaking":
        bright = 0.75 + 0.5 * env
    elif mood == "listening":
        bright = 0.80 + 0.20 * math.sin(tick * 0.35)
    elif mood == "error":
        bright = random.choice((0.3, 1.1))
    else:
        bright = 0.9 + 0.1 * math.sin(tick * 0.09)
    return np.clip(f * bright, 0, 1)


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
    if sty == "hud":
        field = _hud_field(mood, tick, env)
        bits = field > 0.45                                                                # crisp lines; glow is dithered
        bits |= (field > 0.05) & (field <= 0.45) & (field * 1.6 > THR)
    elif sty == "orb":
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
