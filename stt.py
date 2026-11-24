"""Voice input: microphone -> silence detection -> whisper.cpp (local) -> text.

listen_once() blocks until you have said something (or it is cancelled / times out)
and returns the transcript, or None. Run it from a worker thread.
"""
import os
import re
import subprocess
import tempfile
import threading
import wave

import numpy as np
import sounddevice as sd

import config

ROOT = os.path.dirname(os.path.abspath(__file__))
WHISPER_EXE = os.path.join(ROOT, "whisper", "Release", "whisper-cli.exe")
WHISPER_MODEL = os.path.join(ROOT, "whisper", config.STT_MODEL)
NOWINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RATE = 16000
BLOCK = 1600                                    # 100 ms

# things Whisper "hears" in silence or noise
JUNK = re.compile(r"^\W*(\[.*?\]|\(.*?\)|\*.*?\*|thanks? for watching|thank you\.?|you|bye\.?|\.+)\W*$", re.I)


def available() -> bool:
    return os.path.isfile(WHISPER_EXE) and os.path.isfile(WHISPER_MODEL)


def _transcribe(samples: np.ndarray) -> str:
    path = os.path.join(tempfile.gettempdir(), f"ultron_stt_{os.getpid()}.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(samples.astype(np.int16).tobytes())
    try:
        out = subprocess.run(
            [WHISPER_EXE, "-m", WHISPER_MODEL, "-f", path, "-nt", "-np", "-l", "en",
             "-t", str(config.STT_THREADS)],
            capture_output=True, text=True, timeout=60, creationflags=NOWINDOW,
            encoding="utf-8", errors="replace")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    text = " ".join(out.stdout.split())
    return "" if JUNK.match(text) else text


def listen_once(cancel: threading.Event, on_level=None, on_state=None, wait_s: float | None = None):
    """Record one utterance and return its transcript (or None).

    cancel   - set it to abort
    on_level - called ~10x/s with mic level 0..1
    on_state - called with "waiting" / "hearing" / "transcribing"
    wait_s   - give up if nobody speaks within this many seconds (None = wait forever)
    """
    if not available():
        raise RuntimeError("Speech recognition files are missing (whisper/ folder).")

    def state(s):
        if on_state:
            on_state(s)

    frames, speech, silent, waited, noise = [], 0, 0, 0.0, None
    pre = []                                      # rolling 0.4 s so the first syllable isn't clipped
    state("waiting")
    try:
        stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK)
    except Exception as e:
        raise RuntimeError(f"Cannot open the microphone: {e}") from e
    with stream:
        while not cancel.is_set():
            data, _ = stream.read(BLOCK)
            block = data[:, 0].astype(np.float32)
            rms = float(np.sqrt(np.mean(block ** 2)))
            if noise is None:
                noise = rms                       # first 100 ms calibrates the room
            if on_level:
                on_level(min(1.0, rms / 6000))
            threshold = max(config.STT_MIN_LEVEL, noise * 3.0)
            loud = rms > threshold

            if not speech:
                pre.append(block)
                pre = pre[-4:]
                if loud:
                    speech, silent = 1, 0
                    frames = pre[:]
                    state("hearing")
                else:
                    noise = 0.95 * noise + 0.05 * rms   # track slow background changes
                    waited += BLOCK / RATE
                    if wait_s is not None and waited > wait_s:
                        return None
            else:
                frames.append(block)
                speech += 1
                silent = 0 if loud else silent + 1
                if silent * BLOCK / RATE >= config.STT_SILENCE or speech * BLOCK / RATE >= config.STT_MAX_SECONDS:
                    break
    if cancel.is_set() or not frames or speech * BLOCK / RATE < 0.35:
        return None
    state("transcribing")
    text = _transcribe(np.concatenate(frames))
    return text or None
