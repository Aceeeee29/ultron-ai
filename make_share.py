"""Build the zips you send to friends (never includes personal data).

  python make_share.py            full package  -> dist/ULTRON-share.zip   (first install, ~200 MB)
  python make_share.py --update   code only     -> dist/ULTRON-update.zip  (updates, ~1 MB)

An update zip is unzipped over an existing install. It never touches the friend's data/ (chats,
memories), config_local.py (their settings), docs/, scripts/ or the voice engines.

Excluded: your chat database (data/), .venv, caches, IDE files, installer zips, dev leftovers.
"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
UPDATE = "--update" in sys.argv
OUT = os.path.join(ROOT, "dist", "ULTRON-update.zip" if UPDATE else "ULTRON-share.zip")
SKIP_DIRS = {".venv", ".idea", "__pycache__", "data", "dist", ".git"}
SKIP_FILES = {"make_share.py", "cli.py", "face_data.py", "img2face.py", "config_local.py"}
UPDATE_ONLY = {".py", ".bat", ".txt", ".webp"}      # what an update may contain
UPDATE_DIRS = {"", "assets"}                          # ...and only from these folders
SKIP_EXT = {".zip", ".pyc", ".db", ".png", ".txt~"}


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    n = size = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for f in files:
                p = os.path.join(base, f)
                rel = os.path.relpath(p, ROOT)
                if f in SKIP_FILES and os.path.dirname(rel) == "":
                    continue
                if os.path.splitext(f)[1].lower() in SKIP_EXT and not rel.startswith("assets"):
                    continue
                if rel.startswith("assets") and not f.endswith(".webp"):
                    continue
                if UPDATE and (os.path.dirname(rel) not in UPDATE_DIRS
                               or os.path.splitext(f)[1].lower() not in UPDATE_ONLY):
                    continue
                z.write(p, os.path.join("ULTRON", rel))
                n += 1
                size += os.path.getsize(p)
        if not UPDATE:
            z.writestr("ULTRON/data/.keep", "")
    print(f"{n} files, {size / 2**20:.0f} MB -> {OUT} ({os.path.getsize(OUT) / 2**20:.0f} MB zipped)")


if __name__ == "__main__":
    main()
