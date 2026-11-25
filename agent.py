"""Tools AEGIS may call by himself (Ollama tool calling).

Deliberately limited: read-only system checks, the named PowerShell commands from
tools.PS_COMMANDS, memory and document lookup. No arbitrary commands, no scripts,
no file writes. Everything returned is clipped before it goes back to the model.
"""
import config
import docs
import pc
import pcx
import recall
import reminders
import tools
import web

MAX_RESULT = 1800


def _fn(name, desc, props=None, required=None):
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props or {}, "required": required or []}}}


SPECS = [
    _fn("system_status", "Current CPU, RAM, GPU and disk usage plus the top memory-using processes of this PC."),
    _fn("network_status", "Network adapters, internet reachability, DNS health and traffic totals."),
    _fn("ping_host", "Ping a hostname or IP address to test reachability and latency.",
        {"host": {"type": "string", "description": "hostname or IP, e.g. 1.1.1.1 or example.com"}}, ["host"]),
    _fn("listening_ports", "List the ports this PC is listening on and which program owns each."),
    _fn("defender_status", "Windows Defender antivirus status."),
    _fn("firewall_status", "Windows firewall profile status."),
    _fn("run_powershell", "Run one of the approved, read-only PowerShell checks.",
        {"name": {"type": "string", "enum": sorted(tools.PS_COMMANDS)}}, ["name"]),
    _fn("remember", "Save a lasting fact or preference about the user (their name, hobbies, preferences) "
                    "when they state one. Do not use it for anything else.",
        {"key": {"type": "string", "description": "short label, e.g. name, favourite_color"},
         "value": {"type": "string"}}, ["key", "value"]),
    _fn("search_memory", "Search the user's previous conversations for a topic or phrase.",
        {"query": {"type": "string"}}, ["query"]),
    _fn("search_documents", "Search the user's local document folder for information.",
        {"query": {"type": "string"}}, ["query"]),
]

SPECS += [
    _fn("set_reminder", "Set a reminder or timer that is announced aloud when due. Give 'minutes' for relative "
                        "times (convert hours to minutes), or 'at' as a 24-hour clock time like 17:30. "
                        "Leave 'text' empty for a plain timer.",
        {"text": {"type": "string", "description": "what to be reminded of"},
         "minutes": {"type": "number", "description": "minutes from now"},
         "at": {"type": "string", "description": "clock time, e.g. 17:30"},
         "date": {"type": "string", "enum": ["today", "tomorrow"]}}),
    _fn("list_reminders", "List the user's pending reminders and timers."),
]

if config.PC_CONTROL:
    SPECS += [
        _fn("files", "Work with the user's files, only inside Desktop, Documents, Downloads, Pictures, Music, Videos "
                     "and the assistant's own workspace folder. action: list | read | search | create | append | "
                     "mkdir | copy | move | rename | delete (delete goes to the Recycle Bin). 'location' is the "
                     "folder name (desktop, documents, downloads, pictures, music, videos, workspace) and 'path' is "
                     "the file or folder inside it. Anything that changes files asks the user to confirm first.",
            {"action": {"type": "string", "enum": ["list", "read", "search", "create", "append", "mkdir", "copy",
                                                   "move", "rename", "delete"]},
             "location": {"type": "string"}, "path": {"type": "string"}, "content": {"type": "string"},
             "query": {"type": "string"}, "new_name": {"type": "string"},
             "dest_location": {"type": "string"}, "dest_path": {"type": "string"}}, ["action"]),
        _fn("pc_action", "Other PC actions: open_path (a file or folder in the safe folders), open_url (an http/https "
                         "link in the browser), close_app (an approved app), clipboard_read, clipboard_write "
                         "(text), run_script (one of the user's approved scripts). Most ask the user to confirm first.",
            {"action": {"type": "string", "enum": ["open_path", "open_url", "close_app", "clipboard_read",
                                                   "clipboard_write", "run_script"]},
             "target": {"type": "string"}, "location": {"type": "string"}, "text": {"type": "string"}}, ["action"]),
        _fn("open_app", "Open one of the user's approved apps (it first asks the user to confirm). Names like "
                        "chrome, spotify, notepad, calculator, file explorer, vs code, settings.",
            {"name": {"type": "string"}}, ["name"]),
        _fn("set_volume", "Change the PC's volume: give 'level' (0-100) to set it, or 'steps' (+/-; each step "
                          "is about 2 percent) to raise or lower it, or mute=true to toggle mute.",
            {"level": {"type": "number"}, "steps": {"type": "number"}, "mute": {"type": "boolean"}}),
        _fn("media_control", "Control media playback: playpause, next or prev.",
            {"action": {"type": "string", "enum": ["playpause", "next", "prev"]}}, ["action"]),
    ]

if config.WEB_SEARCH:
    SPECS.append(_fn(
        "web_search", "Look something up on the internet. Use this for recent or upcoming events, news, "
        "releases, current facts, or anything you are not certain about. Use short, plain keywords. "
        "Never put personal information in the query.",
        {"query": {"type": "string", "description": "search keywords, e.g. 'GTA 6 release date'"}}, ["query"]))

LABELS = {
    "system_status": "checking system", "network_status": "checking network", "ping_host": "pinging",
    "listening_ports": "checking ports", "defender_status": "checking Defender",
    "firewall_status": "checking firewall", "run_powershell": "running PowerShell check",
    "remember": "noting that down", "search_memory": "searching memory", "search_documents": "searching documents",
    "web_search": "searching the web", "set_reminder": "setting a reminder",
    "list_reminders": "checking reminders",
    "open_app": "opening an app", "files": "working with files", "pc_action": "using the PC", "set_volume": "adjusting volume", "media_control": "media control",
}


def run(name: str, args: dict, memory) -> str:
    """Execute one tool call. Never raises: errors become text the model can read."""
    args = args or {}
    try:
        if name == "system_status":
            out = tools.system_report()
        elif name == "network_status":
            out = tools.net("", "")
        elif name == "ping_host":
            out = tools.net("ping", str(args.get("host", "")).strip())
        elif name == "listening_ports":
            out = tools.sec("ports", "")
        elif name == "defender_status":
            out = tools.sec("defender", "")
        elif name == "firewall_status":
            out = tools.sec("firewall", "")
        elif name == "run_powershell":
            out = tools.run_ps(str(args.get("name", "")).lower())
        elif name == "remember":
            key = str(args.get("key", "")).strip().lower().replace(" ", "_")[:30]
            value = str(args.get("value", "")).strip()[:200]
            if not key or not value:
                return "Nothing to remember."
            memory.set_pref(key, value)
            out = f"Saved: {key} = {value}"
        elif name == "search_memory":
            out = recall.describe(memory, str(args.get("query", "")))
        elif name == "set_reminder":
            out = reminders.create_from_tool(memory, args.get("text", ""), args.get("minutes"),
                                             args.get("at"), args.get("date"))
        elif name == "list_reminders":
            rows = memory.list_reminders()
            out = "\n".join(f"#{r['id']} {reminders.describe(r['due'])}: {r['text'] or 'timer'}" for r in rows) \
                or "No pending reminders."
        elif name == "files" and config.PC_CONTROL:
            out = pcx.files(args)
        elif name == "pc_action" and config.PC_CONTROL:
            out = pcx.action(args)
        elif name == "open_app" and config.PC_CONTROL:
            out = pc.request_open(str(args.get("name", "")))
        elif name == "set_volume" and config.PC_CONTROL:
            if args.get("mute"):
                out = pc.mute_toggle()
            elif args.get("level") not in (None, ""):
                out = pc.volume_set(int(float(args["level"])))
            elif args.get("steps") not in (None, ""):
                out = pc.volume_change(int(float(args["steps"])))
            else:
                out = "Give a level, steps, or mute."
        elif name == "media_control" and config.PC_CONTROL:
            out = pc.media(str(args.get("action", "")))
        elif name == "search_documents":
            out = docs.search(str(args.get("query", "")))
        elif name == "web_search" and config.WEB_SEARCH:
            out = web.search(str(args.get("query", "")))
        else:
            return f"Unknown tool: {name}"
    except Exception as e:
        return f"Tool error: {type(e).__name__}: {e}"
    return out if len(out) <= MAX_RESULT else out[:MAX_RESULT] + "\n…(clipped)"


# ---------------------------------------------------------------- auto web lookup
# Small local models under-use tools for "do you know about X?" questions, so
# messages that look like knowledge lookups are searched in code, before the model replies.
import re

_LOOKUP = re.compile(
    r"\b(do you know|know about|heard of|tell me about|what about|how about|who is|who's|who are|"
    r"what happened|latest|news|release date|released|coming out|come out|when is|when does|when will|"
    r"trailer|update on|updates on|price of|how much is)\b", re.I)
_LOCAL = re.compile(r"\b(my|this|our)\s+(pc|computer|system|network|ram|cpu|gpu|disk|files?|docs?|documents?)\b", re.I)
_FILLER = re.compile(
    r"^(hey |hi |ok |okay )?((?:aegis|ultron)[,]? )?(do you know( about| of)?|have you heard of|tell me about|"
    r"what do you know about|what about|how about|can you tell me about|what'?s the latest on)\s+", re.I)


def auto_search_query(text: str):
    """Return search keywords if this message looks like a lookup, else None."""
    if not (config.WEB_SEARCH and config.AUTO_SEARCH) or text.startswith("/"):
        return None
    if not _LOOKUP.search(text) or _LOCAL.search(text):
        return None
    q = _FILLER.sub("", text.strip()).strip(" ?!.\"'")
    q = re.sub(r"^(?:aegis|ultron)[,]?\s+", "", q, flags=re.I)
    return q[:120] if len(q) >= 3 else None
