"""Subtle 'old mechanical computer' processing for Ultron's voice (numpy only).

Layers, all kept light so the human voice stays audible:
  pitch/formant lift   - resample slightly up (thinner, more nasal)
  nasal EQ             - gentle boost around 1.1 kHz, trim of the low boom
  band limit           - small old speaker: ~170 Hz .. 6.5 kHz
  metallic resonance   - very short echo, like a casing
  carrier buzz         - faint low-frequency ring modulation
"""
import wave

import numpy as np

import config


def _bandpass(x, sr, lo, hi):
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / sr)
    g = 1 / (1 + (lo / np.maximum(f, 1)) ** 4) / (1 + (f / hi) ** 4)
    return np.fft.irfft(X * g, len(x))


def _sub_octave(x, sr):
    """A tone one octave below the voice, following its pitch and loudness.

    Low-pass the voice, flip a switch at every rising zero crossing (that divides the frequency by
    two), then shape the result with the voice's own envelope and band-limit it to the low end."""
    lp = _bandpass(x, sr, 60, 260)
    rising = (lp[:-1] < 0) & (lp[1:] >= 0)
    flip = np.concatenate([[0], np.cumsum(rising) % 2]) * 2.0 - 1.0
    env = _bandpass(np.abs(lp), sr, 1, 25)                  # smooth loudness follower
    env = np.clip(env, 0, None)
    sub = _bandpass(flip * env, sr, 50, 150)
    rms_sub = float(np.sqrt(np.mean(sub ** 2))) or 1.0
    return sub / rms_sub * float(np.sqrt(np.mean(lp ** 2)))


def use_style(name: str) -> bool:
    """Apply a voice preset from config.VOICE_PRESETS (changes take effect on the next sentence)."""
    preset = config.VOICE_PRESETS.get(name)
    if not preset:
        return False
    for key, value in preset.items():
        setattr(config, key, value)
    config.VOICE_STYLE = name
    return True


def _cinematic(y, sr, mix):
    """Metallic 'chassis' chain: two comb filters (the second phase-inverted), a sub-octave underlay
    that follows the voice, then tanh saturation, blended with the dry voice."""
    peak = float(np.max(np.abs(y))) or 1.0
    dry = y / peak * 0.9
    d1, d2 = int(sr * 0.0085), int(sr * 0.0132)
    wet = dry.copy()
    wet[d1:] += config.VOICE_WARP_COMB1 * dry[:-d1]
    wet[d2:] -= config.VOICE_WARP_COMB2 * dry[:-d2]
    wet += config.VOICE_WARP_SUB * _sub_octave(dry, sr)
    drive = config.VOICE_WARP_DRIVE
    sat = np.tanh(wet * drive) / drive
    return (1 - mix) * dry + mix * sat


def process(path: str, sharp: bool = False, lift: float | None = None) -> None:
    amt = float(config.VOICE_FX)
    warp = float(config.VOICE_WARP)
    if amt <= 0 and warp <= 0:
        return
    with wave.open(path, "rb") as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        if w.getsampwidth() != 2 or ch != 1:
            return
        x = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float64) / 32768

    # pitch / formant lift (speed is compensated by VOICE_SPEED in voice.py)
    lift = config.VOICE_PITCH_LIFT if lift is None else lift
    if lift != 1.0:
        x = np.interp(np.arange(0, len(x) - 1, lift), np.arange(len(x)), x)

    # EQ in the frequency domain
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / sr)
    gain = np.ones_like(f)
    gain *= 1 + 0.55 * config.VOICE_NASAL * np.exp(-((f - 1100) / 450) ** 2)   # nasal bump
    gain *= 1 - 0.5 * config.VOICE_BOOM_CUT * np.exp(-((f - 120) / 90) ** 2)  # trim boom
    gain *= 1 + config.VOICE_WARMTH * np.exp(-((f - 180) / 120) ** 2)                # chest warmth
    gain *= 1 / (1 + (config.VOICE_HP / np.maximum(f, 1)) ** 4)           # high-pass
    gain *= 1 / (1 + (f / 6500) ** 4)                                  # low-pass ~6.5 kHz
    if sharp and config.VOICE_SHARP > 0:                                        # irritated: more bite, still controlled
        gain *= 1 + 0.5 * config.VOICE_SHARP * np.exp(-((f - 2800) / 900) ** 2)
    x = np.fft.irfft(X * gain, len(x))

    # sub-octave underlay (kept below the voice, never a rumble)
    if config.VOICE_SUB > 0:
        x = x + config.VOICE_SUB * _sub_octave(x, sr)

    # metallic casing: two comb filters, the second one phase-inverted
    y = x.copy()
    d1 = int(sr * 0.0085)
    y[d1:] += config.VOICE_RESONANCE * amt * x[:-d1]
    if config.VOICE_COMB2 > 0:
        d2 = int(sr * 0.0132)
        y[d2:] -= config.VOICE_COMB2 * amt * x[:-d2]
    # faint carrier buzz
    t = np.arange(len(y)) / sr
    y *= 1 - 0.07 * amt + 0.07 * amt * np.sin(2 * np.pi * 48 * t)

    if warp > 0:
        y = _cinematic(y, sr, warp)

    # gravelly texture: soft saturation adds harmonics (grit) while keeping the voice natural
    grit = float(config.VOICE_GRIT) * (1 + config.VOICE_SHARP if sharp else 1)
    if grit > 0:
        drive = 1 + 5 * grit
        peak0 = np.max(np.abs(y)) or 1
        sat = np.tanh(y / peak0 * drive) / np.tanh(drive) * peak0
        y = (1 - 0.6 * grit) * y + 0.6 * grit * sat

    # keep loudness consistent
    peak = np.max(np.abs(y)) or 1
    y = y / peak * 0.89
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((y * 32767).astype(np.int16).tobytes())


use_style(config.VOICE_STYLE)
