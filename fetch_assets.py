"""Download the speech engines and voice models that are too big to keep in git.

Run automatically by setup.bat; safe to run again (anything already present is skipped).
Every download is checked against a SHA-256 hash before it is used.

    python fetch_assets.py            fetch what is missing
    python fetch_assets.py --check    only report what is missing
"""
import hashlib
import os
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

PIPER_URL = "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip"
WHISPER_URL = "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip"
VOICE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/{path}"

# name, url, destination (relative to this folder), size in bytes, sha256, [folder to unzip into, file proving it worked]
COMMON = [
    ("Piper speech engine", PIPER_URL, "piper/piper_windows_amd64.zip", 22477236,
     "f3c58906402b24f3a96d92145f58acba6d86c9b5db896d207f78dc80811efcea", ("piper", "piper/piper/piper.exe")),
    ("Whisper speech recognition engine", WHISPER_URL, "whisper/whisper-bin-x64.zip", 9168428,
     "ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b", ("whisper", "whisper/Release/whisper-cli.exe")),
    ("Whisper model (base.en)", "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin",
     "whisper/ggml-base.en.bin", 147964211, "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002", None),
]
VOICES = {
    "en_GB-alan-medium": [
        ("Piper voice en_GB-alan-medium", VOICE_URL.format(path="en/en_GB/alan/medium/en_GB-alan-medium.onnx"),
         "piper/en_GB-alan-medium.onnx", 63201294, "0a309668932205e762801f1efc2736cd4b0120329622adf62be09e56339d3330", None),
        ("Piper voice settings", VOICE_URL.format(path="en/en_GB/alan/medium/en_GB-alan-medium.onnx.json"),
         "piper/en_GB-alan-medium.onnx.json", 4888, "c0f0d124e5895c00e7c03b35dcc8287f319a6998a365b182deb5c8e752ee8c1e", None)],
    "en_US-ryan-high": [
        ("Piper voice en_US-ryan-high", VOICE_URL.format(path="en/en_US/ryan/high/en_US-ryan-high.onnx"),
         "piper/en_US-ryan-high.onnx", 120786792, "b3990d7606e183ec8dbfba70a4607074f162de1a0c412e0180d1ff60bb154eca", None),
        ("Piper voice settings", VOICE_URL.format(path="en/en_US/ryan/high/en_US-ryan-high.onnx.json"),
         "piper/en_US-ryan-high.onnx.json", 4166, "c6d3b98f08315cb4bebf0d49d50fc4ff491b503c64b940cd3d5ca28543b48011", None)],
}


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def wanted() -> list:
    try:
        import config
        voice = config.VOICE_FALLBACK
    except Exception:
        voice = "en_GB-alan-medium"
    return COMMON + VOICES.get(voice, VOICES["en_GB-alan-medium"])


def present(item) -> bool:
    _, _, dest, _, _, unzip = item
    return os.path.isfile(os.path.join(ROOT, unzip[1] if unzip else dest))


def download(item) -> bool:
    name, url, dest, size, digest, unzip = item
    path = os.path.join(ROOT, dest)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    print(f"  downloading {name} ({size / 2 ** 20:.0f} MB) ...", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "assistant-setup"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            done = 0
            while chunk := r.read(1 << 20):
                f.write(chunk)
                done += len(chunk)
                print(f"\r    {done / 2 ** 20:6.1f} / {size / 2 ** 20:.1f} MB", end="", flush=True)
        print()
    except OSError as e:
        print(f"\n  FAILED: {e}")
        if os.path.exists(tmp):
            os.remove(tmp)
        return False
    if sha256(tmp) != digest:
        print("  FAILED: the file does not match its expected hash, so it was discarded.")
        os.remove(tmp)
        return False
    os.replace(tmp, path)
    if unzip:
        target = os.path.join(ROOT, unzip[0])
        with zipfile.ZipFile(path) as z:
            for member in z.namelist():                                   # refuse paths that escape the folder
                if not os.path.realpath(os.path.join(target, member)).startswith(os.path.realpath(target) + os.sep):
                    print("  FAILED: unsafe path inside the archive.")
                    return False
            z.extractall(target)
        os.remove(path)
    return True


def main() -> int:
    check_only = "--check" in sys.argv
    missing = [i for i in wanted() if not present(i)]
    if not missing:
        print("Speech engines and voice models: all present.")
        return 0
    if check_only:
        for i in missing:
            print("  missing:", i[0])
        return 1
    print(f"Downloading {len(missing)} item(s) from their official sources (about "
          f"{sum(i[3] for i in missing) / 2 ** 20:.0f} MB) ...")
    ok = all(download(i) for i in missing)
    print("Done." if ok else "Some downloads failed. Run setup again when you are online; ZOLA still works without voice.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
