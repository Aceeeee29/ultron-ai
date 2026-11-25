"""Controlled PC actions: open approved apps, volume, mute and media keys.

Safety design:
  * apps open only from the approved list config.PC_APPS (name -> program), never from free text
  * opening an app needs a spoken or typed "yes" first (config.PC_CONFIRM_OPEN)
  * volume and media are simple key presses (the same keys on your keyboard), nothing else
step(text) is called by the brain before the model answers: it understands plain phrases such as
"open chrome", "volume 40", "mute", "next song", and the yes/no that follows a confirmation.
"""
import ctypes
import os
import re
import shutil
import subprocess
import time

import json

import config
import guard

NOWINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

VK = {"mute": 0xAD, "down": 0xAE, "up": 0xAF, "next": 0xB0, "prev": 0xB1, "playpause": 0xB3}
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x1, 0x2
STEP_PERCENT = 2                      # Windows moves the volume 2% per key press

ALIASES = {"google chrome": "chrome", "microsoft edge": "edge", "vscode": "vs code", "visual studio code": "vs code",
           "code": "vs code", "calc": "calculator", "explorer": "file explorer", "files": "file explorer",
           "file manager": "file explorer", "windows terminal": "terminal", "cmd": "terminal",
           "task manager": "task manager", "taskmanager": "task manager", "setting": "settings"}

_pending = None                       # what is waiting for the user's yes: summary, label, tool, args, run


# ---------------------------------------------------------------- low level
def _press(vk: int, times: int = 1) -> None:
    user32 = ctypes.windll.user32
    for _ in range(times):
        user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY, 0)
        user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
        time.sleep(0.004)


def _exists(target: str) -> bool:
    if ":" in target and "\\" not in target and "/" not in target:    # a URI such as spotify: or ms-settings:
        return True
    if os.path.isfile(target) or shutil.which(target):
        return True
    try:
        import winreg
        exe = target if target.lower().endswith(".exe") else target + ".exe"
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                winreg.CloseKey(winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}"))
                return True
            except OSError:
                continue
    except ImportError:
        pass
    return False


# Start-menu entries that are never opened: system and admin tools, shells, installers and uninstallers.
BLOCKED_APPS = re.compile(
    r"uninstall|setup|install|powershell|command prompt|\bcmd\b|git bash|git cmd|\bidle\b|registry|regedit|"
    r"control panel|^settings$|windows security|defender|\bservices\b|computer management|group policy|"
    r"system configuration|local security|task scheduler|disk management|device manager|event viewer|"
    r"windows features|programs and features|add or remove|microsoft store|windows update|remote desktop|quick assist|"
    r"odbc|iscsi|component services|print management|performance monitor|resource monitor|memory diagnostic|"
    r"windows tools|administrative tools|recovery drive|windows backup|defragment|optimize drives|disk cleanup|"
    r"bitlocker|certificate|credential manager|user accounts|netplwiz|sandbox|hyper-v|^run$|help|manual|"
    r"driver|what is new|preferences|^node\.js$|^python [\d.]+$|pydoc|documentation|website|release notes|faq|support center|tutorials|^license$|report tool|telemetry|feedback", re.I)

_disc = {"t": 0.0, "apps": {}}


def _discover() -> dict:
    """name -> AppID for everything in the Start menu (classic and Store apps), minus the blocked ones.
    The launch target always comes from this system list, never from what the user or the model typed."""
    if not config.PC_APPS_DISCOVER:
        return {}
    if time.time() - _disc["t"] < 600 and _disc["apps"]:
        return _disc["apps"]
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
                           capture_output=True, text=True, timeout=30, creationflags=NOWINDOW, encoding="utf-8", errors="replace")
        data = json.loads(r.stdout or "[]")
        if isinstance(data, dict):
            data = [data]
    except Exception:
        return _disc["apps"]
    found = {}
    for a in data:
        name = " ".join(str(a.get("Name", "")).replace("?", "").split())
        if name and a.get("AppID") and not BLOCKED_APPS.search(name):
            found.setdefault(name.lower(), (name, a["AppID"]))
    _disc.update(t=time.time(), apps=found)
    return found


def refresh_apps() -> int:
    _disc["t"] = 0.0
    return len(_discover())


def apps() -> dict:
    """Everything he may open: your explicit list (config.PC_APPS) plus the discovered Start-menu apps."""
    out = {}
    for lower, (name, appid) in _discover().items():
        out[lower] = ("shell", appid, name)
    for name, target in config.PC_APPS.items():
        if _exists(target):
            out[name.lower()] = ("cmd", target, name)
    return out


def _tokens(s: str) -> list:
    return re.findall(r"[a-z0-9+#.]+", s.lower())


def candidates(name: str) -> list:
    """Approved app names matching what the user said, best first."""
    name = " ".join(name.lower().split())
    name = ALIASES.get(name, name)
    ok = apps()
    if name in ok:
        return [name]
    q = _tokens(name)
    if not q or len(name) < 3:
        return []
    hits = []
    for key in ok:
        words = _tokens(key)
        if all(any(w.startswith(t) for w in words) for t in q):
            hits.append(key)
    hits.sort(key=lambda k: (not k.startswith(name), len(k)))
    return hits


def resolve_app(name: str):
    hits = candidates(name)
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:                                  # several match: take it only if clearly the best
        q = " ".join(name.lower().split())
        if hits[0].startswith(q) and not hits[1].startswith(q):
            return hits[0]
        if len(hits[0]) + 8 <= len(hits[1]):
            return hits[0]
    return None


# ---------------------------------------------------------------- actions
def open_app(name: str) -> str:
    key = resolve_app(name)
    if not key:
        hits = candidates(name)
        if len(hits) > 1:
            return f"'{name}' could mean: {', '.join(apps()[h][2] for h in hits[:6])}. Ask the user which one."
        return f"'{name}' is not an app I may open (it is missing, or it is a system/admin tool)."
    kind, target, shown = apps()[key]
    try:                                    # the target comes only from the approved/discovered list
        if kind == "shell":
            subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + target], creationflags=NOWINDOW)
        else:
            subprocess.Popen(["cmd", "/c", "start", "", target], creationflags=NOWINDOW)
    except OSError as e:
        return f"Could not open {shown}: {e}"
    return f"Opened {shown}."


def volume_change(steps: int) -> str:
    _press(VK["up"] if steps > 0 else VK["down"], abs(steps))
    return f"Volume {'raised' if steps > 0 else 'lowered'} by about {abs(steps) * STEP_PERCENT} percent."


def volume_set(level: int) -> str:
    level = max(0, min(100, int(level)))
    _press(VK["down"], 50)                  # all the way down, then up to the target
    _press(VK["up"], round(level / STEP_PERCENT))
    return f"Volume set to about {level} percent."


def mute_toggle() -> str:
    _press(VK["mute"])
    return "Mute toggled."


def media(action: str) -> str:
    if action not in ("playpause", "next", "prev"):
        return "Unknown media action."
    _press(VK[action])
    return {"playpause": "Play/pause pressed.", "next": "Skipped to the next track.",
            "prev": "Went back to the previous track."}[action]


def execute(act: dict) -> str:
    kind = act["kind"]
    if kind == "open":
        return open_app(act["app"])
    if kind == "volume_set":
        return volume_set(act["level"])
    if kind == "volume_change":
        return volume_change(act["steps"])
    if kind == "mute":
        return mute_toggle()
    if kind == "media":
        return media(act["action"])
    return "Nothing to do."


# ---------------------------------------------------------------- understanding plain English
_YES = re.compile(r"^(?:yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|confirm(?:ed)?|please do|affirmative|go for it|absolutely)\b", re.I)
_NO = re.compile(r"^(?:no|nope|nah|cancel|don'?t|do not|stop|never ?mind|negative)\b", re.I)


def _norm(text: str) -> str:
    t = " ".join(text.strip().lower().split()).rstrip(".!?, ")
    t = re.sub(r"^(?:hey |ok |okay |so )?(?:zola|ultron|aegis)[, ]+", "", t)
    t = re.sub(r"^(?:please |can you |could you |would you |will you |i want you to |i want to |let's |lets )+", "", t)
    return re.sub(r"(?: please| for me| now| thanks| thank you)+$", "", t).strip()


_FILE_LOC = r"(?P<loc>desktop|documents|downloads|pictures|music|videos|workspace)"
_FILE_DELETE = re.compile(r"(?:delete|remove|trash|erase|get rid of) (?:the |my )?(?:file |folder )?(?:called |named )?[\"']?(?P<name>[^\"']+?)[\"']?"
                          r" (?:from|on|in|off) (?:my |the )?" + _FILE_LOC + r"(?: folder)?", re.I)
_FILE_CREATE = re.compile(r"(?:create|make|write|save)(?: me)? (?:a |an )?(?:new )?(?:text |txt |plain )?file (?:called |named )?[\"']?(?P<name>[\w .-]+?)[\"']?"
                          r" (?:on|in|at) (?:my |the )?" + _FILE_LOC + r"(?: folder)?"
                          r"(?: (?:saying|with(?: the)?(?: text| content)?|that says|containing|and write|that contains) (?P<content>.+))?", re.I)
_FILE_MKDIR = re.compile(r"(?:create|make)(?: me)? (?:a |an )?(?:new )?folder (?:called |named )?[\"']?(?P<name>[\w .-]+?)[\"']?"
                         r" (?:on|in|at) (?:my |the )?" + _FILE_LOC + r"(?: folder)?", re.I)


def _norm_keep(text: str) -> str:
    """Like _norm but keeps the capitalisation (file names matter)."""
    t = " ".join(text.strip().split()).rstrip(".!?, ")
    t = re.sub(r"^(?:hey |ok |okay |so )?(?:zola|ultron|aegis)[, ]+", "", t, flags=re.I)
    t = re.sub(r"^(?:(?:please|can you|could you|would you|will you|i want you to|i want to|let's|lets) )+", "", t, flags=re.I)
    return re.sub(r"(?: please| for me| now| thanks| thank you)+$", "", t, flags=re.I).strip()


def _file_intent(text: str):
    k = _norm_keep(text)
    if not k or k.startswith("/") or len(k.split()) > 60:
        return None
    m = _FILE_DELETE.fullmatch(k)
    if m:
        return {"kind": "pc_files", "args": {"action": "delete", "location": m.group("loc").lower(), "path": m.group("name").strip()}}
    m = _FILE_MKDIR.fullmatch(k)
    if m:
        return {"kind": "pc_files", "args": {"action": "mkdir", "location": m.group("loc").lower(), "path": m.group("name").strip()}}
    m = _FILE_CREATE.fullmatch(k)
    if m:
        name = m.group("name").strip()
        if "." not in name:
            name += ".txt"
        return {"kind": "pc_files", "args": {"action": "create", "location": m.group("loc").lower(), "path": name,
                                              "content": (m.group("content") or "").strip(" \"'")}}
    return None


def interpret(text: str):
    fi = _file_intent(text)
    if fi:
        return fi
    t = _norm(text)
    if not t or t.startswith("/") or len(t.split()) > 8:
        return None

    if re.fullmatch(r"(?:un)?mute(?: (?:the )?(?:sound|volume|audio|pc|computer|music))?", t):
        return {"kind": "mute"}

    m = re.fullmatch(r"(?:set |turn |put |make )?(?:the )?(?:volume|sound)(?: (?:up |down )?(?:to|at))? ?(\d{1,3}) ?(?:%|percent)?", t)
    if m:
        return {"kind": "volume_set", "level": int(m.group(1))}
    if re.fullmatch(r"(?:set |turn |put )?(?:the )?(?:volume|sound)(?: (?:to|at))? (?:max|maximum|full|100)", t):
        return {"kind": "volume_set", "level": 100}

    size = 5
    if re.search(r"\b(?:a lot|way|much|loads)\b", t):
        size = 10
    elif re.search(r"\b(?:a bit|a little|slightly|little|tad)\b", t):
        size = 2
    up = re.fullmatch(r"(?:volume up|louder|turn (?:it|the volume|the sound) up|(?:raise|increase|turn up) the volume|turn it up)(?: .+)?", t)
    down = re.fullmatch(r"(?:volume down|quieter|softer|turn (?:it|the volume|the sound) down|(?:lower|decrease|reduce|turn down) the volume|turn it down)(?: .+)?", t)
    if up or down:
        return {"kind": "volume_change", "steps": size if up else -size}

    if re.fullmatch(r"(?:pause|play|resume|play/pause|pause (?:the )?(?:music|song|track|video|playback)|"
                    r"play (?:the )?(?:music|song|track)|resume (?:the )?(?:music|song|track|playback)|stop (?:the )?music)", t):
        return {"kind": "media", "action": "playpause"}
    if re.fullmatch(r"(?:skip|next|skip (?:this )?(?:song|track|one)|next (?:song|track)|play (?:the )?next (?:song|track))", t):
        return {"kind": "media", "action": "next"}
    if re.fullmatch(r"(?:previous|last|go back|previous (?:song|track)|last (?:song|track)|play (?:the )?previous (?:song|track))", t):
        return {"kind": "media", "action": "prev"}

    m = re.fullmatch(r"(?:open|show|go to)(?: up)? (?:my |the )?(desktop|documents|downloads|pictures|music|videos)(?: folder)?", t)
    if m:
        return {"kind": "pc_action", "args": {"action": "open_path", "location": m.group(1)}}
    m = re.search(r"(?:open|go to|visit|launch)\s+(https?://\S+|www\.\S+)", text, re.I)
    if m:
        return {"kind": "pc_action", "args": {"action": "open_url", "target": m.group(1).rstrip(".,!?)")}}
    m = re.fullmatch(r"(?:close|quit|exit|shut|kill)(?: down)? (?:the |my )?(.+?)(?: app| application| program)?", t)
    if m and resolve_app(m.group(1)):
        return {"kind": "pc_action", "args": {"action": "close_app", "target": resolve_app(m.group(1))}}

    m = re.fullmatch(r"(?:open|launch|start|run|fire up)(?: up)? (?:the |my )?(.+?)(?: app| application| program)?", t)
    if m:
        obj = m.group(1)
        key = resolve_app(obj)
        if key:
            return {"kind": "open", "app": key}
        if BLOCKED_APPS.search(obj) or re.search(r"\b(?:powershell|cmd|command prompt|regedit|registry|shell)\b", obj):
            return {"kind": "blocked_app", "name": obj}
        hits = candidates(obj)
        if len(hits) > 1:
            return {"kind": "ambiguous", "name": obj, "names": [apps()[h][2] for h in hits[:6]]}
    return None


def pending_app():
    """A short description of what is waiting for a yes, or None."""
    if _pending and time.time() < _pending["expires"]:
        return _pending["summary"]
    return None


def set_pending(summary: str, label: str, tool: str, args: dict, run) -> str:
    """Park an action until the user says yes. `run` is fixed now, so the model cannot change it later."""
    global _pending
    _pending = {"summary": summary, "label": label, "tool": tool, "args": args, "run": run,
                "expires": time.time() + 120}
    return (f"NOT DONE YET. This happens only if the user confirms: {summary}. Ask them briefly to confirm "
            "(yes or no), and do nothing else until they answer.")


def request_open(name: str) -> str:
    """Used by the AI's open_app tool and by step()."""
    key = resolve_app(name)
    if not key:
        hits = candidates(name)
        if len(hits) > 1:
            return f"'{name}' could mean: {', '.join(apps()[h][2] for h in hits[:6])}. Ask the user which one."
        return f"'{name}' is not an app I may open (it is missing, or it is a system/admin tool)."
    if not config.PC_CONFIRM_OPEN:
        return open_app(key)
    shown = apps()[key][2]
    return set_pending(f"open {shown}", "opening " + shown, "open_app", {"name": key}, lambda: open_app(key))


def cancel_pending() -> None:
    global _pending
    _pending = None


def step(text: str):
    """Returns (status label, tool name, tool args, result text) for the brain, or None."""
    global _pending
    topic = guard.refusal(text)
    if topic:                                   # forbidden by permanent policy: refuse before the model speaks
        _pending = None
        return ("declining", "blocked_action", {}, guard.refusal_message(topic))
    if pending_app():
        short = " ".join(text.split())
        if len(short.split()) <= 6 and _YES.match(short):
            p, _pending = _pending, None
            return (p["label"], p["tool"], p["args"], p["run"]())
        if len(short.split()) <= 6 and _NO.match(short):
            p, _pending = _pending, None
            return ("cancelling", p["tool"], p["args"], f"The user declined, so this was not done: {p['summary']}.")
        _pending = None                         # they said something else: the question is stale
    act = interpret(text)
    if not act:
        return None
    if act["kind"] == "blocked_app":
        return ("declining", "blocked_action", {}, guard.refusal_message(
            f"opening '{act['name']}' (system, admin and shell tools are never opened)"))
    if act["kind"] == "ambiguous":
        return ("which app?", "open_app", {"name": act["name"]},
                f"'{act['name']}' could mean: {', '.join(act['names'])}. Nothing was opened. Ask the user which one.")
    if act["kind"] == "open":
        return ("asking to open " + act["app"], "open_app", {"name": act["app"]}, request_open(act["app"]))
    if act["kind"] == "pc_files":
        import pcx
        return ("working with files", "files", act["args"], pcx.files(act["args"]))
    if act["kind"] == "pc_action":
        import pcx
        return ("using the PC", "pc_action", act["args"], pcx.action(act["args"]))
    labels = {"volume_set": "setting volume", "volume_change": "adjusting volume", "mute": "toggling mute",
              "media": "media control"}
    tool = {"volume_set": "set_volume", "volume_change": "set_volume", "mute": "set_volume", "media": "media_control"}
    args = {k: v for k, v in act.items() if k != "kind"}
    return (labels[act["kind"]], tool[act["kind"]], args, execute(act))
