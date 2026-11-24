"""Local document search. Drop text files into ./docs and Ultron can search them.

Plain keyword scoring over paragraph chunks: no embeddings, no downloads.
Supported: .txt .md .py .json .csv .log .ini .yaml .yml .toml .html
"""
import os
import re

ROOT = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR = os.path.join(ROOT, "docs")
EXTS = {".txt", ".md", ".py", ".json", ".csv", ".log", ".ini", ".yaml", ".yml", ".toml", ".html"}
MAX_FILES, MAX_BYTES, CHUNK = 300, 2_000_000, 700
STOP = set("the a an and or of to in on for is are was be it this that with as at by from what who how do you i me my "
           "about tell find does did can could please".split())

_cache = {"sig": None, "chunks": []}


def _files():
    if not os.path.isdir(DOCS_DIR):
        return []
    out = []
    for base, _, names in os.walk(DOCS_DIR):
        for n in names:
            p = os.path.join(base, n)
            if os.path.splitext(n)[1].lower() in EXTS and os.path.getsize(p) <= MAX_BYTES:
                out.append(p)
    return sorted(out)[:MAX_FILES]


def list_files() -> list:
    return [os.path.relpath(p, DOCS_DIR) for p in _files()]


def _words(text: str) -> list:
    return [w for w in re.findall(r"[a-z0-9_]{2,}", text.lower()) if w not in STOP]


def _index():
    files = _files()
    sig = tuple((p, os.path.getmtime(p)) for p in files)
    if sig == _cache["sig"]:
        return _cache["chunks"]
    chunks = []
    for p in files:
        try:
            text = open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        rel, cur = os.path.relpath(p, DOCS_DIR), ""
        for para in re.split(r"\n\s*\n", text):
            para = para.strip()
            if not para:
                continue
            if cur and len(cur) + len(para) > CHUNK:
                chunks.append((rel, cur, set(_words(cur))))
                cur = ""
            cur = f"{cur}\n{para}".strip()
            while len(cur) > CHUNK * 2:                      # very long paragraph
                chunks.append((rel, cur[:CHUNK], set(_words(cur[:CHUNK]))))
                cur = cur[CHUNK:]
        if cur:
            chunks.append((rel, cur, set(_words(cur))))
    _cache["sig"], _cache["chunks"] = sig, chunks
    return chunks


def search(query: str, top: int = 3) -> str:
    q = set(_words(query))
    chunks = _index()
    if not chunks:
        return f"The document folder is empty. Add files to: {DOCS_DIR}"
    if not q:
        return "Give me some keywords to search for."
    df = {w: sum(1 for _, _, ws in chunks if w in ws) for w in q}
    scored = []
    for rel, text, ws in chunks:
        hit = q & ws
        if hit:
            score = sum(1 / (1 + df[w]) ** 0.5 for w in hit) * (1 + len(hit) / len(q))
            scored.append((score, rel, text))
    if not scored:
        return f"Nothing in the documents matches '{query}'."
    scored.sort(reverse=True)
    return "\n\n".join(f"[{rel}]\n{text[:CHUNK]}" for _, rel, text in scored[:top])
