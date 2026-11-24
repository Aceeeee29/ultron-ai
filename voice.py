"""Text-to-speech, fully local.

Engine 1 - Piper (neural, natural-sounding): piper/piper/piper.exe + a .onnx voice in ./piper
Engine 2 - Windows System.Speech (fallback, robotic): used if Piper is missing or fails

VOICE_NAME in config.py is either "piper:<model>" or a Windows voice name.
Long replies are split into chunks: the next chunk is synthesised while the
previous one plays, so speech starts quickly.
"""
import asyncio
import glob
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
import wave
import winsound
from xml.sax.saxutils import escape

import config
import voicefx

ROOT = os.path.dirname(os.path.abspath(__file__))
PIPER_DIR = os.path.join(ROOT, "piper")
PIPER_EXE = os.path.join(PIPER_DIR, "piper", "piper.exe")
NOWINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------------------------------------------------------------- text prep
def _clean(text: str) -> str:
    text = re.sub(r"```.*?```", " (code omitted) ", text, flags=re.S)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[*_`#>]+", "", text)
    return " ".join(text.split())


def _chunks(text: str, limit: int = 260) -> list:
    """Split at sentence ends into pieces of roughly `limit` characters."""
    out, cur = [], ""
    for s in re.split(r"(?<=[.!?])\s+", text):
        if cur and len(cur) + len(s) > limit:
            out.append(cur)
            cur = ""
        cur = f"{cur} {s}".strip()
    if cur:
        out.append(cur)
    return out


# ---------------------------------------------------------------- delivery shaping
_SHARP = re.compile(r"\b(no|enough|wrong|listen|stop|never|ridiculous|pathetic|useless|absurd|foolish|"
                    r"incorrect|careful|once)\b", re.I)


def _pace(chunk: str):
    """(tempo multiplier, sharp?) for one clip. >1 = slower. Gives the delivery a natural shape:
    drawn-out and thoughtful on ellipses, questions and short remarks; brisk and sharp when irritated."""
    if not config.VOICE_PACING:
        return 1.0, False
    words = len(chunk.split())
    sharp = bool(_SHARP.search(chunk)) and ("." in chunk or "," in chunk) and words <= 22
    if sharp:
        return 0.92, True
    mult = 1.0
    if "..." in chunk or "\u2026" in chunk or " - " in chunk or "\u2014" in chunk:
        mult *= 1.10                      # lingering, thoughtful
    if chunk.rstrip().endswith("?"):
        mult *= 1.05                      # a deliberate, probing question
    if words <= 6:
        mult *= 1.06                      # short remarks land slowly
    elif words >= 24:
        mult *= 0.97                      # long thoughts keep moving
    return mult, False


# ---------------------------------------------------------------- online Edge voice
EDGE_VOICES = ["en-US-ChristopherNeural", "en-US-GuyNeural", "en-US-AndrewNeural", "en-GB-RyanNeural"]


def edge_available() -> bool:
    try:
        import edge_tts  # noqa: F401
        import miniaudio  # noqa: F401
        return True
    except Exception:
        return False


def _edge_wav(text: str, wav: str, pace: float) -> bool:
    """Synthesise with the Microsoft Edge neural voice and write a 16-bit wav. False on any failure."""
    import edge_tts
    import miniaudio
    voice_name = config.VOICE_NAME.split(":", 1)[1]
    pct = round((1 / pace - 1) * 100) + int(config.VOICE_EDGE_RATE)

    async def go():
        comm = edge_tts.Communicate(text, voice_name, rate=f"{pct:+d}%", pitch=config.VOICE_EDGE_PITCH)
        data = bytearray()
        async for part in comm.stream():
            if part["type"] == "audio":
                data += part["data"]
        return bytes(data)

    data = asyncio.run(asyncio.wait_for(go(), timeout=config.VOICE_EDGE_TIMEOUT))
    if len(data) < 500:
        return False
    d = miniaudio.decode(data, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1)
    with wave.open(wav, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(d.sample_rate)
        w.writeframes(bytes(d.samples))
    return True


# ---------------------------------------------------------------- discovery
def piper_models() -> list:
    return sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(PIPER_DIR, "*.onnx")))


def piper_ready() -> bool:
    return os.path.isfile(PIPER_EXE) and bool(piper_models())


def _sapi_voices() -> list:
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer)"
             ".GetInstalledVoices() | % { $_.VoiceInfo.Name + ' (' + $_.VoiceInfo.Culture + ')' }"],
            capture_output=True, text=True, timeout=15, creationflags=NOWINDOW)
        return [l.strip() for l in out.stdout.splitlines() if l.strip()]
    except Exception:
        return []


def list_voices() -> list:
    edge = [f"edge:{v} (online)" for v in EDGE_VOICES] if edge_available() else []
    return edge + [f"piper:{m} (offline)" for m in piper_models()] + _sapi_voices()


# ---------------------------------------------------------------- SAPI fallback
_SAPI_PS = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$n = $env:ULTRON_VOICE
if ($n) { try { $s.SelectVoice($n) } catch {} }
$s.Volume = [int]$env:ULTRON_VOL
$s.SpeakSsml([Console]::In.ReadToEnd())
"""


def _ssml(text: str) -> str:
    body = escape(text)
    body = re.sub(r"([.!?])\s+", r'\1 <break time="280ms"/> ', body)
    return ('<speak version="1.0" xml:lang="en-US" xmlns="http://www.w3.org/2001/10/synthesis">'
            f'<prosody pitch="{config.VOICE_PITCH}" rate="{config.VOICE_RATE}">{body}</prosody></speak>')


class Voice:
    def __init__(self):
        self.enabled = config.VOICE
        self._gen = 0                       # bumped by stop(): stale threads abandon work
        self._procs = set()
        self._lock = threading.Lock()
        self._active = 0
        self._textq = None
        self._buf = ""
        self._edge_down_until = 0.0
        self._tmp = tempfile.mkdtemp(prefix="ultron_voice_")

    # ---- public ----
    @property
    def speaking(self) -> bool:
        return self._active > 0

    @property
    def engine(self) -> str:
        name = config.VOICE_NAME
        if name.startswith("edge:") and edge_available():
            return "edge"
        if name.startswith("piper:") and piper_ready() and name[6:] in piper_models():
            return "piper"
        if piper_ready() and config.VOICE_FALLBACK in piper_models():
            return "piper"
        return "sapi"

    def say(self, text: str, on_done=None) -> None:
        """Speak a finished piece of text."""
        self.start(on_done)
        self.feed(text)
        self.finish()

    # streaming API: start() -> feed(chunk)... -> finish(). Speech begins after the
    # first complete sentence, while the model is still writing the rest.
    def start(self, on_done=None) -> None:
        self.stop()
        if not self.enabled:
            if on_done:
                on_done()
            return
        q: queue.Queue = queue.Queue()
        with self._lock:
            gen = self._gen
            self._active += 1
            self._textq, self._buf = q, ""
        target = self._speak_piper if self.engine in ("piper", "edge") else self._speak_sapi
        threading.Thread(target=self._guard, args=(target, q, gen, on_done), daemon=True).start()

    def feed(self, chunk: str) -> None:
        q = self._textq
        if q is None:
            return
        self._buf += chunk
        ends = list(re.finditer(r"[.!?][\"')\]]*\s", self._buf))
        if ends and ends[-1].end() >= 60:           # enough text to be worth a clip
            q.put(self._buf[:ends[-1].end()])
            self._buf = self._buf[ends[-1].end():]

    def finish(self) -> None:
        q, self._textq = self._textq, None
        if q is None:
            return
        if self._buf.strip():
            q.put(self._buf)
        self._buf = ""
        q.put(None)

    def stop(self) -> None:
        q, self._textq = self._textq, None
        if q is not None:
            q.put(None)                             # unblock the session thread
        with self._lock:
            self._gen += 1
            procs, self._procs = list(self._procs), set()
        for p in procs:
            try:
                p.kill()
            except Exception:
                pass
        winsound.PlaySound(None, winsound.SND_PURGE)

    # ---- internals ----
    def _guard(self, target, textq, gen, on_done):
        try:
            target(textq, gen)
        except Exception:
            pass
        finally:
            with self._lock:
                self._active -= 1
            if on_done:
                on_done()

    def _alive(self, gen) -> bool:
        return gen == self._gen

    def _track(self, proc):
        with self._lock:
            self._procs.add(proc)

    def _speak_sapi(self, textq, gen):
        parts = []
        while True:                                   # the fallback voice speaks once, at the end
            item = textq.get()
            if item is None:
                break
            parts.append(item)
        text = _clean(" ".join(parts))
        if not text or not self._alive(gen):
            return
        env = {**os.environ, "ULTRON_VOICE": config.VOICE_NAME if not config.VOICE_NAME.startswith("piper:") else "",
               "ULTRON_VOL": str(config.VOICE_VOLUME)}
        p = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SAPI_PS],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             env=env, creationflags=NOWINDOW)
        self._track(p)
        p.communicate(_ssml(text).encode("utf-8"), timeout=300)

    def _speak_piper(self, textq, gen):
        name = config.VOICE_NAME[6:] if config.VOICE_NAME.startswith("piper:") else config.VOICE_FALLBACK
        model = os.path.join(PIPER_DIR, name + ".onnx")
        q: queue.Queue = queue.Queue()

        def pieces():
            while True:
                item = textq.get()
                if item is None or not self._alive(gen):
                    return
                yield from _chunks(_clean(item))

        def producer():
            for i, chunk in enumerate(pieces()):
                pace, sharp = _pace(chunk)
                wav = os.path.join(self._tmp, f"{gen}_{i}.wav")
                if self.engine == "edge" and time.time() >= self._edge_down_until:
                    try:
                        if _edge_wav(chunk, wav, pace):
                            try:
                                voicefx.process(wav, sharp=sharp, lift=1.0)   # the service already lowered the pitch
                            except Exception:
                                pass
                            q.put(wav)
                            continue
                    except Exception:
                        self._edge_down_until = time.time() + 60            # offline: use Piper for a minute
                p = subprocess.Popen(
                    [PIPER_EXE, "--model", model, "--output_file", wav,
                     "--length_scale", str(round(config.VOICE_SPEED * config.VOICE_PITCH_LIFT * pace, 3)),
                     "--noise_scale", str(config.VOICE_NOISE), "--noise_w", str(config.VOICE_NOISE_W),
                     "--sentence_silence", str(config.VOICE_PAUSE), "--quiet"],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=NOWINDOW)
                self._track(p)
                p.communicate(chunk.encode("utf-8"), timeout=120)
                if p.returncode != 0 or not os.path.isfile(wav):
                    q.put(None)
                    return
                try:
                    voicefx.process(wav, sharp=sharp)
                except Exception:
                    pass                      # unprocessed audio is still fine
                q.put(wav)
            q.put(None)

        threading.Thread(target=producer, daemon=True).start()
        while True:
            wav = q.get()
            if wav is None or not self._alive(gen):
                break
            winsound.PlaySound(wav, winsound.SND_FILENAME)      # blocks until finished or purged
            try:
                os.remove(wav)
            except OSError:
                pass
        if self._alive(gen):
            for f in glob.glob(os.path.join(self._tmp, f"{gen}_*.wav")):
                try:
                    os.remove(f)
                except OSError:
                    pass
