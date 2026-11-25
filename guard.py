"""Hard limits for everything the assistant may do to the PC.

These rules are enforced in code. Neither the AI model nor the user's wording can switch them off
(only editing this file or the config does). Three layers:
  1. refusal(text)      - messages that ask for forbidden things are refused before the model answers
  2. path policy        - files only inside a few safe folders, never the app itself or secrets
  3. blocked file types - nothing runnable (.exe .bat .ps1 .reg ...) can be created, copied or opened
"""
import re

BLOCKED = (
    "the Windows registry (regedit, reg add/delete)",
    "system settings (Control Panel, Windows Settings, firewall, Defender, startup, updates, power plan, policies)",
    "installing or uninstalling software, drivers or packages",
    "shutting down, restarting or signing out of the PC",
    "formatting, partitioning or wiping drives; user accounts and passwords",
    "running free-form shell commands or scripts that are not on the approved list",
    "creating, copying or opening runnable files (.exe .bat .cmd .ps1 .vbs .msi .reg ...)",
    "anything outside the safe folders, the assistant's own program folder and any secrets or key files",
)

BLOCKED_EXT = {".exe", ".dll", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf",
               ".wsh", ".msi", ".msp", ".reg", ".scr", ".lnk", ".sys", ".hta", ".jar", ".cpl", ".inf",
               ".appx", ".msix", ".pif", ".gadget"}
SENSITIVE_NAMES = {".env", "id_rsa", "id_ed25519", "known_hosts", "credentials", "credentials.json",
                   "secrets.json", "config_local.py", "zola.db", "ultron.db", "aegis.db", "api_keys.json"}
SENSITIVE_EXT = {".pem", ".key", ".pfx", ".p12", ".kdbx", ".ppk", ".sqlite"}

_INFO = re.compile(r"^(?:what|what's|whats|how|why|who|when|where|which|explain|describe|tell me (?:about|what|how)|"
                   r"is |are |does |did |do you know|can you explain)\b")

_RULES = [
    (re.compile(r"\b(?:regedit|registry|hkey_\w+|hklm|hkcu|reg (?:add|delete|import|export|query))\b"),
     "the Windows registry"),
    (re.compile(r"\b(?:system settings|windows settings|pc settings|control panel|group policy|gpedit|msconfig|bios|"
                r"uac|user account control|windows update|power plan|power settings|startup programs?|startup apps?|"
                r"environment variables?|system variables?|firewall|defender|antivirus|windows security|display settings|"
                r"network settings|dns settings|proxy settings|boot (?:order|settings)|default apps?)\b"),
     "system settings"),
    (re.compile(r"\b(?:uninstall|un-install|deinstall)\b|\b(?:remove|delete|get rid of)\b.{0,30}\b(?:program|programs|app|apps|"
                r"application|software|driver|game|extension|package)\b|\binstall\b.{0,30}\b(?:program|app|apps|software|"
                r"driver|package|game|extension|updates?)\b|\b(?:winget|choco|chocolatey|msiexec|appwiz|pip install|npm install)\b"),
     "installing or uninstalling software"),
    (re.compile(r"\b(?:shut ?down|power off|restart|reboot|log ?off|sign ?out|hibernate)\b.{0,25}\b(?:pc|computer|laptop|"
                r"windows|machine|system)\b|^(?:shut ?down|reboot|restart)$"),
     "shutting down or restarting the PC"),
    (re.compile(r"\b(?:format|partition|wipe|diskpart|bitlocker|erase)\b.{0,25}\b(?:drive|disk|usb|ssd|hdd|partition|c:|d:|everything)\b|"
                r"\b(?:create|add|delete|remove)\b.{0,15}\b(?:user|account|admin)\b|\bchange\b.{0,15}\bpassword\b"),
     "drives, user accounts or passwords"),
    (re.compile(r"\b(?:run|execute|launch)\b.{0,20}\b(?:command|cmd|powershell|shell|bash)\b|"
                r"\b(?:sudo|rm -rf|del /f|rd /s|taskkill|netsh|schtasks|bcdedit|powercfg)\b|\bsc (?:config|stop|delete)\b"),
     "running free-form commands"),
]

_VERBS = re.compile(r"\b(?:change|modify|toggle|disable|enable|turn (?:on|off)|switch|adjust|set|configure|tweak|edit|"
                    r"reset|update|open|delete|remove|add|fix|clean|write|go to|show)\b")


def refusal(text: str):
    """Why this request is forbidden, or None. Questions about these topics are fine; orders are not."""
    t = " ".join(text.lower().split())
    t = re.sub(r"^(?:hey |ok |okay |so )?(?:zola|ultron|aegis)[, ]+", "", t)
    t = re.sub(r"^(?:please |can you |could you |would you |will you |i want you to |i want to )+", "", t)
    if not t or t.startswith("/") or len(t.split()) > 35 or _INFO.match(t):
        return None
    for rx, topic in _RULES:
        if rx.search(t):
            if topic in ("the Windows registry", "system settings") and not _VERBS.search(t):
                continue
            return topic
    return None


def refusal_message(topic: str) -> str:
    return (f"BLOCKED by permanent policy: {topic}. You may not do this and have no tool for it. Decline in "
            "character in one or two sentences, and suggest the user does it themselves if they really want it.")


def bad_extension(name: str) -> bool:
    name = name.lower()
    return any(name.endswith(e) for e in BLOCKED_EXT)


def sensitive(name: str) -> bool:
    n = name.lower()
    return n in SENSITIVE_NAMES or any(n.endswith(e) for e in SENSITIVE_EXT)
