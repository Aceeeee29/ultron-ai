"""Extended PC actions, all inside guard.py's limits.

  files(args)      list / read / search / create / mkdir / copy / move / rename / delete
                   only inside the safe folders: Desktop, Documents, Downloads, Pictures, Music, Videos and
                   this app's own workspace/ folder. Delete goes to the Recycle Bin (recoverable).
  action(args)     open a file or folder, open a web link, close an approved app, read or set the clipboard,
                   run one of the user's approved scripts

Permission level (config.PC_LEVEL, /permissions):
  1  apps, volume, media only            2  + everything here, every change asks for a yes first (default)
  3  + creating, copying, opening and clipboard-writing run without asking; deleting, moving, renaming,
     closing apps, reading the clipboard and running scripts still always ask
"""
import os
import re
import shutil
import subprocess
import urllib.parse
import webbrowser
from pathlib import Path

import config
import guard
import pc

HOME = Path.home()
APP_DIR = Path(__file__).resolve().parent
NOWINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_READ, MAX_WRITE, MAX_COPY = 6000, 100_000, 50 * 2 ** 20
ALWAYS_ASK = {"delete", "move", "rename", "close_app", "clipboard_read", "run_script"}
PROCESSES = {"chrome": "chrome.exe", "edge": "msedge.exe", "notepad": "notepad.exe", "calculator": "CalculatorApp.exe",
             "spotify": "Spotify.exe", "vs code": "Code.exe", "paint": "mspaint.exe", "task manager": "Taskmgr.exe"}
# never closed: the file manager, the terminal hosting this app, and anything not on the approved list


class Denied(Exception):
    pass


def level() -> int:
    try:
        return max(1, min(3, int(config.PC_LEVEL)))
    except (TypeError, ValueError):
        return 2


# ---------------------------------------------------------------- where files may be
def roots() -> dict:
    names = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads",
             "pictures": "Pictures", "music": "Music", "videos": "Videos"}
    out = {k: HOME / v for k, v in names.items() if (HOME / v).is_dir()}
    ws = APP_DIR / "workspace"
    ws.mkdir(exist_ok=True)
    out["workspace"] = ws
    for name, path in (getattr(config, "PC_FILE_ROOTS", None) or {}).items():
        if Path(path).is_dir():
            out[name.lower()] = Path(path)
    return out


def _inside(p: Path, root: Path) -> bool:
    try:
        p.relative_to(root)
        return True
    except ValueError:
        return False


def _is_app_dir(d: Path) -> bool:
    return (d / "pc.py").exists() and (d / "brain.py").exists()


def resolve(location, path) -> tuple:
    """Turn what the model said into a real path, or raise Denied."""
    rts = roots()
    loc = (location or "").strip().lower()
    raw = (path or "").strip().strip('"')
    if loc and loc not in rts and not raw:
        raw, loc = location, ""                       # the model put the path in the location field
    base = rts.get(loc) or rts["workspace"]
    try:
        p = Path(raw).expanduser() if raw else Path(".")
        rp = (p if p.is_absolute() else base / p).resolve(strict=False)
    except (OSError, ValueError) as e:
        raise Denied(f"That path is not valid ({e}).")
    root = next((r for r in rts.values() if _inside(rp, r.resolve())), None)
    if root is None:
        raise Denied("That location is outside the folders I may use: " + ", ".join(sorted(rts)) + ".")
    for d in [rp, *rp.parents]:
        if _is_app_dir(d) and not _inside(rp, d / "workspace"):
            raise Denied("That is part of my own program folder, which I may not touch (only workspace/ is mine).")
        if d == root:
            break
    for part in rp.relative_to(root).parts:
        if part.lower() in (".git", ".ssh", "appdata") or guard.sensitive(part):
            raise Denied("That file is protected (it may hold secrets or keys).")
    return rp, root


def _existing(p: Path) -> Path:
    """'notes' -> 'notes.txt' when exactly one file starts with that name (people leave the extension off)."""
    if p.exists() or p.suffix or not p.parent.is_dir():
        return p
    found = [x for x in p.parent.glob(glob_escape(p.name) + ".*") if not guard.sensitive(x.name)]
    return found[0] if len(found) == 1 else p


def glob_escape(name: str) -> str:
    return "".join(f"[{c}]" if c in "*?[" else c for c in name)


def _show(p: Path) -> str:
    return str(p).replace(str(HOME), "~")


def _unique(p: Path) -> Path:
    if not p.exists():
        return p
    for i in range(1, 100):
        q = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not q.exists():
            return q
    raise Denied("Too many files with that name already exist.")


def _check_name(name: str) -> None:
    if guard.bad_extension(name):
        raise Denied("Runnable file types (.exe .bat .ps1 .reg ...) are blocked.")
    if guard.sensitive(name):
        raise Denied("That file name is protected.")
    if any(c in name for c in '<>:"|?*') or not name.strip(" ."):
        raise Denied("That is not a valid file name.")


# ---------------------------------------------------------------- confirmation
def _needs_confirm(kind: str) -> bool:
    return kind in ALWAYS_ASK or level() < 3


def _submit(kind, summary, label, tool, args, fn) -> str:
    if _needs_confirm(kind):
        return pc.set_pending(summary, label, tool, args, fn)
    return fn()


def _safe(fn):
    def run():
        try:
            return fn()
        except Denied as e:
            return f"Not done: {e}"
        except OSError as e:
            return f"Not done: {e.strerror or e}"
    return run


# ---------------------------------------------------------------- files
def files(args: dict) -> str:
    if level() < 2:
        return "File access is switched off at permission level 1. The user can raise it with /permissions 2."
    act = str(args.get("action", "")).lower().strip()
    try:
        return _files(act, args)
    except Denied as e:
        return f"Not done: {e}"
    except OSError as e:
        return f"Not done: {e.strerror or e}"


def _files(act: str, a: dict) -> str:
    loc, path = a.get("location"), a.get("path")
    if act == "list":
        p, _ = resolve(loc, path)
        if not p.is_dir():
            return f"{_show(p)} is not a folder."
        items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        lines = [("[dir]  " if x.is_dir() else f"{_size(x):>8}  ") + x.name for x in items
                 if not x.name.startswith(".") and not guard.sensitive(x.name)][:80]
        return f"{_show(p)} ({len(items)} items):\n" + ("\n".join(lines) or "(empty)")

    if act == "read":
        p, _ = resolve(loc, path)
        p = _existing(p)
        if not p.is_file():
            return f"{_show(p)} is not a file."
        if p.stat().st_size > 2 * 2 ** 20:
            return "That file is too large to read (over 2 MB)."
        data = p.read_bytes()
        if b"\x00" in data[:2048]:
            return "That looks like a binary file, not text."
        text = data.decode("utf-8", errors="replace")
        more = f"\n…(+{len(text) - MAX_READ} more characters)" if len(text) > MAX_READ else ""
        return f"{_show(p)}:\n{text[:MAX_READ]}{more}"

    if act == "search":
        query = str(a.get("query") or path or "").lower().split()
        if not query:
            return "Say what to search for."
        rts = roots()
        scope = [rts[loc.lower()]] if loc and loc.lower() in rts else list(rts.values())
        hits, seen = [], 0
        for root in scope:
            base = len(root.parts)
            for d, dirs, names in os.walk(root):
                dp = Path(d)
                dirs[:] = [x for x in dirs if not x.startswith(".") and x.lower() != "appdata"
                           and not _is_app_dir(dp / x) and len(dp.parts) - base < 4]
                for n in names + dirs:
                    seen += 1
                    if all(w in n.lower() for w in query) and not guard.sensitive(n):
                        hits.append(_show(dp / n))
                if seen > 20000 or len(hits) >= 20:
                    break
        return "\n".join(hits) if hits else "Nothing found."

    if act in ("create", "append"):
        p, _ = resolve(loc, path)
        content = str(a.get("content", ""))
        if len(content) > MAX_WRITE:
            return "That is too much text to write."
        _check_name(p.name)
        if act == "create":
            p = _unique(p)
        summary = (f"create the file {_show(p)} ({len(content)} characters)" if act == "create"
                   else f"add {len(content)} characters to the end of {_show(p)}")

        def do():
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a" if act == "append" else "w", encoding="utf-8") as f:
                f.write(content)
            return f"{'Created' if act == 'create' else 'Updated'} {_show(p)}."
        if act == "append" and not p.is_file():
            return f"{_show(p)} does not exist yet."
        return _submit("create", summary, "creating a file", "files", a, _safe(do))

    if act == "mkdir":
        p, _ = resolve(loc, path)
        _check_name(p.name)
        p = _unique(p)
        return _submit("create", f"create the folder {_show(p)}", "creating a folder", "files", a,
                       _safe(lambda: (p.mkdir(parents=True), f"Created the folder {_show(p)}.")[1]))

    if act in ("copy", "move", "rename"):
        src, _ = resolve(loc, path)
        src = _existing(src)
        if not src.exists():
            return f"{_show(src)} does not exist."
        if act == "rename":
            new = str(a.get("new_name") or "").strip()
            if not new or "/" in new or "\\" in new:
                return "Give a new name only (no folders)."
            _check_name(new)
            dst, _ = resolve(loc, str(src.with_name(new)))
        else:
            dst, _ = resolve(a.get("dest_location") or loc, a.get("dest_path") or "")
            if dst.is_dir():
                dst = dst / src.name
            _check_name(dst.name)
        if dst.exists():
            return f"{_show(dst)} already exists, so I will not overwrite it."
        if act == "copy" and (not src.is_file() or src.stat().st_size > MAX_COPY):
            return "I can copy single files up to 50 MB."
        if guard.bad_extension(src.name) and act != "rename":
            return "Not done: runnable file types are blocked."
        verb = {"copy": "copy", "move": "move", "rename": "rename"}[act]

        def do():
            dst.parent.mkdir(parents=True, exist_ok=True)
            if act == "copy":
                shutil.copy2(src, dst)
            else:
                shutil.move(str(src), str(dst))
            return f"{ {'copy': 'Copied', 'move': 'Moved', 'rename': 'Renamed'}[act] } {_show(src)} to {_show(dst)}."
        return _submit(act, f"{verb} {_show(src)} to {_show(dst)}", f"{verb} a file", "files", a, _safe(do))

    if act == "delete":
        p, root = resolve(loc, path)
        p = _existing(p)
        if p == root:
            return "I will not delete a whole safe folder."
        if not p.exists():
            return f"{_show(p)} does not exist."
        count = sum(1 for _ in p.rglob("*")) if p.is_dir() else 1
        if count > 200:
            return "That folder holds over 200 items. Please remove it yourself."
        summary = (f"move {_show(p)} and its {count} items to the Recycle Bin" if p.is_dir()
                   else f"move {_show(p)} to the Recycle Bin")
        return _submit("delete", summary, "recycling a file", "files", a, _safe(lambda: _recycle(p)))

    return "Unknown files action. Use: list, read, search, create, append, mkdir, copy, move, rename, delete."


def _size(p: Path) -> str:
    n = p.stat().st_size
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} KB" if n < 2 ** 20 else f"{n / 2 ** 20:.1f} MB"


def _recycle(p: Path) -> str:
    ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; $p = $env:ZPATH; "
          "if (Test-Path -LiteralPath $p -PathType Container) { [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory"
          "($p, 'OnlyErrorDialogs', 'SendToRecycleBin') } else { [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile"
          "($p, 'OnlyErrorDialogs', 'SendToRecycleBin') }")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                       timeout=30, creationflags=NOWINDOW, env={**os.environ, "ZPATH": str(p)})
    if r.returncode != 0 or p.exists():
        return f"Could not move it to the Recycle Bin. {r.stderr.strip()[:150]}"
    return f"Moved {_show(p)} to the Recycle Bin (the user can restore it from there)."


# ---------------------------------------------------------------- other actions
def action(args: dict) -> str:
    if level() < 2:
        return "This is switched off at permission level 1. The user can raise it with /permissions 2."
    act = str(args.get("action", "")).lower().strip()
    target = str(args.get("target") or args.get("path") or "").strip()
    try:
        return _action(act, target, args)
    except Denied as e:
        return f"Not done: {e}"
    except OSError as e:
        return f"Not done: {e.strerror or e}"


def _action(act: str, target: str, a: dict) -> str:
    if act == "open_path":
        p, _ = resolve(a.get("location"), target)
        p = _existing(p)
        if not p.exists():
            return f"{_show(p)} does not exist."
        if p.is_file() and (guard.bad_extension(p.name) or guard.sensitive(p.name)):
            return "Not done: runnable or protected files cannot be opened."
        return _submit("open_path", f"open {_show(p)}", "opening a file", "pc_action", a,
                       _safe(lambda: (os.startfile(str(p)), f"Opened {_show(p)}.")[1]))

    if act == "open_url":
        if not re.fullmatch(r"(?:https?://)?[A-Za-z0-9.-]+(?::\d+)?(?:[/?#]\S*)?", target) or len(target) > 500:
            return "Not done: only plain http or https web links can be opened."
        u = urllib.parse.urlparse(target if "://" in target else "https://" + target)
        if u.scheme not in ("http", "https") or not u.netloc or "@" in u.netloc:
            return "Not done: only plain http or https web links can be opened."
        url = u.geturl()
        return _submit("open_url", f"open the web link {url} in your browser", "opening a link", "pc_action", a,
                       _safe(lambda: (webbrowser.open(url), f"Opened {url} in the browser.")[1]))

    if act == "close_app":
        key = pc.resolve_app(target)
        exe = PROCESSES.get(key or "")
        if not exe:
            return f"I may only close these approved apps: {', '.join(sorted(PROCESSES))}."

        def do():
            r = subprocess.run(["taskkill", "/im", exe], capture_output=True, text=True, creationflags=NOWINDOW)
            return (f"Asked {key} to close (it may prompt about unsaved work)." if r.returncode == 0
                    else f"{key} does not seem to be running.")
        return _submit("close_app", f"close {key} (a polite close, not forced)", "closing " + key, "pc_action", a, _safe(do))

    if act == "clipboard_read":
        def do():
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard -Raw"],
                               capture_output=True, text=True, timeout=15, creationflags=NOWINDOW)
            t = (r.stdout or "").strip()
            return ("Clipboard: " + t[:2000]) if t else "The clipboard is empty or holds something that is not text."
        return _submit("clipboard_read", "read what is on your clipboard", "reading the clipboard", "pc_action", a, _safe(do))

    if act == "clipboard_write":
        text = str(a.get("text") or "")[:2000]
        if not text:
            return "Give the text to copy."

        def do():
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "Set-Clipboard -Value $env:ZTEXT"],
                           capture_output=True, timeout=15, creationflags=NOWINDOW, env={**os.environ, "ZTEXT": text})
            return "Copied to the clipboard."
        return _submit("clipboard_write", f"copy {len(text)} characters to your clipboard", "copying text",
                       "pc_action", a, _safe(do))

    if act == "run_script":
        import tools
        name = target.removesuffix(".py")
        if name not in tools.list_scripts():
            return f"'{name}' is not an approved script. Approved: {', '.join(tools.list_scripts()) or 'none'}."
        return _submit("run_script", f"run your approved script '{name}'", "running a script", "pc_action", a,
                       _safe(lambda: tools.run_script(name)))

    return "Unknown action. Use: open_path, open_url, close_app, clipboard_read, clipboard_write, run_script."
