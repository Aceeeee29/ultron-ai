"""Slash commands. handle() returns (text, reload_chat) or None if not a command."""
import config
import docs
import pc
import recall
import reminders
import tools
from personality import PERSONALITIES

HELP = """Commands:
  /help                 show this list
  /new                  start a fresh conversation
  /history              list recent conversations
  /resume <id>          continue a past conversation
  /search <words>       search every past message
  /persona [name]       show or switch personality
  /pref <key> <value>   remember something about you (e.g. /pref name Christian)
  /prefs                list your preferences
  /forget <key>         remove a preference
  /learned              what I have picked up about you, and the corrections I keep
  /learn                learn from this conversation now     /unlearn <id|all>  forget an item

System (Phase 4):
  /sys                  CPU, RAM, GPU, disk and top processes
  /script [name]        list or run an approved Python script (./scripts)
  /ps [name]            list or run an approved PowerShell command
  /net [ping|dns|route] network status and diagnostics
  /sec [tool]           local security tools (ports, scan, hash, defender...)

  /voice [on|off|test]  spoken replies (see /voice)
  /face [hud|orb|head]  switch the face (HUD rings / energy core / robot head)
  /listen [on|off]      voice input: F2 = push-to-talk, /listen on = hands-free
  /docs [keywords]      list or search your ./docs folder
  /memory [words]       what I remember: summaries of past chats, or search them
  /remind <when> <what> set a reminder, e.g. /remind in 10 minutes take the pizza out
  /timer <duration>     e.g. /timer 5 minutes      /reminders lists them, /cancel <id|all>
  /watchdog [on|off]    background PC checks, reported in character
  /apps                 apps I am allowed to open     /open <app>   open one
  /permissions [1|2|3]  what I may do on this PC, and the permanent no-go list
  /volume <0-100|up|down>  /mute  /media <play|next|prev>   (you can also just say them)

Keys: Up/Down = input history, Tab = accept suggestion, Ctrl+N = new chat"""

# commands that touch the OS: the UI runs these off the main thread
TOOL_COMMANDS = {"sys", "script", "ps", "net", "sec", "learn"}

SUGGESTIONS = (
    ["/help", "/new", "/history", "/search ", "/persona ", "/pref ", "/prefs", "/forget ", "/learned", "/learn", "/unlearn ", "/resume ",
     "/face", "/face hud", "/face orb", "/face head", "/docs ", "/memory", "/remind in 10 minutes ", "/timer 5 minutes", "/reminders", "/cancel ",
     "/watchdog", "/watchdog on", "/watchdog off", "/apps", "/permissions", "/permissions 1", "/permissions 2", "/permissions 3", "/open ", "/volume ", "/volume up", "/volume down",
     "/mute", "/media play", "/media next", "/media prev", "/listen", "/listen on", "/listen off", "/voice", "/voice on", "/voice off", "/voice test", "/voice list", "/voice stop",
     "/sys", "/script ", "/ps ", "/net", "/net ping ", "/net dns ", "/net route ", "/sec ",
     "/sec ports", "/sec scan", "/sec hash ", "/sec defender", "/sec firewall", "/sec startup"]
    + [f"/ps {k}" for k in tools.PS_COMMANDS]
    + [f"/persona {k}" for k in PERSONALITIES]
)


def _snippet(text: str, term: str, width: int = 70) -> str:
    text = " ".join(text.split())
    i = text.lower().find(term.lower())
    start = max(0, i - width // 3) if i >= 0 else 0
    s = text[start:start + width]
    return ("…" if start else "") + s + ("…" if start + width < len(text) else "")


def handle(raw: str, brain):
    if not raw.startswith("/"):
        return None
    cmd, _, arg = raw[1:].partition(" ")
    cmd, arg = cmd.lower(), arg.strip()
    mem = brain.memory

    if cmd == "help":
        return HELP, False

    if cmd == "permissions":
        import guard
        import pcx
        if arg in ("1", "2", "3"):
            config.PC_LEVEL = int(arg)
            try:                                              # remember across restarts
                import os
                path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config_local.py")
                keep = [l for l in (open(path, encoding="utf-8").read().splitlines() if os.path.exists(path) else [])
                        if not l.startswith("PC_LEVEL")]
                open(path, "w", encoding="utf-8").write("\n".join(keep + [f"PC_LEVEL = {arg}"]) + "\n")
            except OSError:
                pass
        lvl = pcx.level()
        names = {1: "apps, volume and media only", 2: "files and PC actions, every change asks first",
                 3: "files and PC actions; routine ones (create, copy, open) run without asking"}
        rows = [f"Permission level {lvl}: {names[lvl]}.  Change with /permissions 1|2|3",
                f"Safe folders: {', '.join(sorted(pcx.roots()))}",
                "Always asks first: delete (Recycle Bin only), move, rename, close apps, read clipboard, run scripts",
                "Permanently blocked, whatever anyone says:"]
        rows += [f"  - {b}" for b in guard.BLOCKED]
        return "\n".join(rows), False

    if cmd == "apps":
        if arg.lower() == "refresh":
            return f"Found {pc.refresh_apps()} openable apps.", False
        found = sorted(v[2] for v in pc.apps().values())
        if arg:
            found = [n for n in found if arg.lower() in n.lower()]
        if not found:
            return "No matching apps. (/apps refresh rescans your Start menu.)", False
        shown = found if arg else found[:60]
        more = f"\n  ... and {len(found) - len(shown)} more (/apps <part of a name> to search)" if len(found) > len(shown) else ""
        return (f"Apps I may open ({len(found)}); just say 'open <name>':\n  " + ", ".join(shown) + more), False

    if cmd == "open":
        return (pc.open_app(arg) if arg else "Usage: /open <app>   (see /apps)"), False

    if cmd == "volume":
        a = arg.lower().rstrip("%")
        if a.isdigit():
            return pc.volume_set(int(a)), False
        if a in ("up", "down"):
            return pc.volume_change(5 if a == "up" else -5), False
        return "Usage: /volume <0-100|up|down>", False

    if cmd == "mute":
        return pc.mute_toggle(), False

    if cmd == "media":
        action = {"play": "playpause", "pause": "playpause", "playpause": "playpause", "next": "next",
                  "skip": "next", "prev": "prev", "previous": "prev", "back": "prev"}.get(arg.lower())
        return (pc.media(action) if action else "Usage: /media <play|pause|next|prev>"), False

    if cmd == "memory":
        if arg:
            return recall.describe(mem, arg), False
        sums = mem.all_summaries(None)
        head = f"Remembered preferences: {len(mem.get_prefs())}   |   summarised conversations: {len(sums)}"
        if not sums:
            return head + "\nNo summaries yet. They are written when you leave a conversation.", False
        rows = [f"  #{s['conv_id']:<4} {s['updated_at'][:10]}  {' '.join(s['summary'].split())[:150]}" for s in sums[:6]]
        return head + "\nRecent summaries (/memory <words> searches everything):\n" + "\n".join(rows), False

    if cmd in ("remind", "timer"):
        r = reminders.parse(("remind me " if cmd == "remind" else "set a timer for ") + arg) if arg else None
        if not r:
            return ("Examples: /remind in 10 minutes take the pizza out   |   /remind at 5pm call mum   |   "
                    "/timer 5 minutes"), False
        rid = reminders.add(mem, r["due"], r["text"], r["kind"])
        return f"{r['kind'].capitalize()} #{rid} set {reminders.describe(r['due'])}" + (f": {r['text']}" if r["text"] else "."), False

    if cmd == "reminders":
        rows = mem.list_reminders()
        if not rows:
            return "No pending reminders or timers.", False
        return "Pending (/cancel <id> or /cancel all):\n" + "\n".join(
            f"  #{r['id']:<4} {reminders.describe(r['due']):<26} {r['text'] or 'timer'}" for r in rows), False

    if cmd == "cancel":
        if arg.lower() == "all":
            return f"Cancelled {mem.cancel_reminder(None)} reminder(s).", False
        if arg.isdigit():
            return ("Cancelled." if mem.cancel_reminder(int(arg)) else f"No pending reminder #{arg}."), False
        return "Usage: /cancel <id>   or   /cancel all", False

    if cmd == "watchdog":
        if arg.lower() in ("on", "off"):
            config.WATCHDOG = arg.lower() == "on"
        wd = getattr(brain, "watchdog", None)
        return (wd.report() if wd else f"Watchdog is {'on' if config.WATCHDOG else 'off'}."), False

    if cmd == "docs":
        if not arg:
            files = docs.list_files()
            if not files:
                return "No documents yet. Add .txt/.md/.py/.json files to:\n  " + docs.DOCS_DIR, False
            lines = ["Documents AEGIS can search (/docs <keywords>, or just ask him):"]
            return "\n".join(lines + [f"  {f}" for f in files]), False
        return docs.search(arg), False

    if cmd == "sys":
        return tools.system_report(), False
    if cmd == "script":
        return tools.run_script(arg), False
    if cmd == "ps":
        return tools.run_ps(arg.lower()), False
    if cmd == "net":
        sub, _, rest = arg.partition(" ")
        return tools.net(sub.lower(), rest.strip()), False
    if cmd == "sec":
        sub, _, rest = arg.partition(" ")
        return tools.sec(sub.lower(), rest.strip()), False

    if cmd == "new":
        brain.new_chat()
        return "New conversation started.", True

    if cmd == "history":
        rows = mem.list_conversations(10)
        if not rows:
            return "No saved conversations yet.", False
        lines = [f"  #{r['id']:<4} {r['updated_at'][:16].replace('T', ' ')}  {r['n']:>3} msgs  {r['title'] or '(untitled)'}"
                 for r in rows]
        return "Recent conversations (use /resume <id>):\n" + "\n".join(lines), False

    if cmd == "resume":
        if not arg.isdigit():
            return "Usage: /resume <id>   (see /history for ids)", False
        if brain.resume(int(arg)):
            return f"Resumed conversation #{arg}.", True
        return f"No conversation #{arg}.", False

    if cmd == "search":
        if not arg:
            return "Usage: /search <words>", False
        hits = mem.search(arg)
        if not hits:
            return f"Nothing found for '{arg}'.", False
        lines = [f"  #{h['conv_id']:<4} {h['created_at'][:10]}  {h['role']:<9} {_snippet(h['content'], arg)}"
                 for h in hits]
        return f"Matches for '{arg}' (use /resume <id> to open one):\n" + "\n".join(lines), False

    if cmd == "persona":
        if not arg:
            lines = [f"  {'*' if k == brain.personality else ' '} {k:<8} {p['label']}"
                     for k, p in PERSONALITIES.items()]
            return "Personalities (* = active):\n" + "\n".join(lines) + "\nSwitch with /persona <name>", False
        if brain.set_personality(arg.lower()):
            return f"Personality set to '{arg.lower()}'.", False
        return f"Unknown personality '{arg}'. Try /persona.", False

    if cmd == "pref":
        key, _, value = arg.partition(" ")
        key, value = key.strip().lower(), value.strip()
        if not key or not value:
            return "Usage: /pref <key> <value>   e.g. /pref name Christian", False
        if len(key) > 30 or len(value) > 200:
            return "Keep keys under 30 and values under 200 characters.", False
        mem.set_pref(key, value)
        brain.refresh_system()
        return f"Noted: {key} = {value}", False

    if cmd == "prefs":
        prefs = mem.get_prefs()
        if not prefs:
            return "No preferences saved. Try: /pref name Christian", False
        return "Preferences:\n" + "\n".join(f"  {k}: {v}" for k, v in prefs.items()), False

    if cmd == "forget":
        if not arg:
            return "Usage: /forget <key>", False
        if mem.del_pref(arg.lower()):
            brain.refresh_system()
            return f"Forgot '{arg.lower()}'.", False
        return f"No preference named '{arg}'.", False

    if cmd == "learned":
        rows = mem.list_learned()
        if not rows:
            return "Nothing learned yet. I pick things up when a conversation ends, or run /learn.", False
        out = []
        for title, kind in (("About you", "fact"), ("Corrections I keep", "correction")):
            items = [r for r in rows if r["kind"] == kind]
            if items:
                out.append(title + ":\n" + "\n".join(f"  #{r['id']}  {r['text']}" for r in items))
        return "\n\n".join(out) + "\n\nRemove one with /unlearn <id>, everything with /unlearn all.", False

    if cmd == "unlearn":
        if arg.lower() == "all":
            n = mem.del_learned()
        elif arg.isdigit():
            n = mem.del_learned(int(arg))
        else:
            return "Usage: /unlearn <id>   or   /unlearn all   (ids are shown by /learned)", False
        brain.refresh_system()
        return (f"Forgot {n} learned item(s)." if n else f"No learned item #{arg}."), False

    if cmd == "learn":
        if not config.AUTO_LEARN:
            return "Learning is switched off (AUTO_LEARN in config).", False
        if not brain.conv_id:
            return "Nothing to learn from yet: talk to me first.", False
        res = brain.learn()
        if res is None:
            return "I could not reach the model to learn from this chat.", False
        return f"Picked up {res[0]} new fact(s) and {res[1]} correction(s). See /learned.", False

    return f"Unknown command: /{cmd}. Try /help.", False
