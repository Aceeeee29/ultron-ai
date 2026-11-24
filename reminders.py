"""Reminders and timers: plain-English parsing plus small helpers.

parse("remind me in 10 minutes to take the pizza out")  ->  {"due": ..., "text": "take the pizza out", "kind": "reminder"}
parse("set a timer for 5 minutes")                       ->  {"due": ..., "text": "", "kind": "timer"}
parse("remind me tomorrow at 9am to call mum")           ->  due tomorrow 09:00

Stored in the Memory database, so they survive restarts. The app checks for due ones every second.
"""
import re
import time
from datetime import datetime, timedelta

_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
          "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
          "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60, "couple": 2, "few": 3}
_UNITS = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1, "m": 60, "min": 60, "mins": 60,
          "minute": 60, "minutes": 60, "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600}

_DUR = re.compile(
    r"(?P<num>\d+(?:\.\d+)?|forty-five|a couple of|a few|[a-z]+)\s*(?P<unit>seconds?|secs?|minutes?|mins?|hours?|hrs?)\b",
    re.I)
_CLOCK = re.compile(r"\b(?:at|by|for)\s+(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>a\.?m\.?|p\.?m\.?)?(?=\s|$|[,.!?])", re.I)


def _find_duration(s: str):
    """(seconds, (start, end)) of the first duration phrase in s, or None."""
    low = s.lower()
    for phrase, secs in (("an hour and a half", 5400), ("half an hour", 1800), ("half a hour", 1800)):
        i = low.find(phrase)
        if i >= 0:
            return secs, (i, i + len(phrase))
    for m in _DUR.finditer(s):
        word = m.group("num").lower().replace("a couple of", "couple").replace("a few", "few")
        try:
            n = float(word)
        except ValueError:
            n = _WORDS.get(word)
        if n is None or m.group("unit").lower() not in _UNITS:
            continue
        return n * _UNITS[m.group("unit").lower()], m.span()
    return None


def _clean_label(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip(" ,.:;-")
    s = re.sub(r"^(?:then\s+)?(?:to|that|about|of|for)\s+", "", s, flags=re.I)
    s = re.sub(r"\s+(?:please|thanks|thank you)$", "", s, flags=re.I)
    return s.strip(" ,.:;-")


def _clock_to_ts(h: int, m: int, ap: str | None, now: datetime, tomorrow: bool) -> float | None:
    if m > 59 or h > 23:
        return None
    if ap:
        ap = ap.lower().replace(".", "")
        if h < 1 or h > 12:
            return None
        h = h % 12 + (12 if ap == "pm" else 0)
    cands = []
    hours = [h] if (ap or h >= 13 or h == 0) else [h % 12, h % 12 + 12]   # "at 5" = the next 5 o'clock
    for hh in hours:
        t = now.replace(hour=hh, minute=m, second=0, microsecond=0)
        if tomorrow:
            t += timedelta(days=1)
        elif t <= now:
            t += timedelta(days=1)
        cands.append(t)
    return min(cands).timestamp()


def parse(text: str, now: float | None = None):
    """Understand 'remind me ...' / 'set a timer ...'. Returns a dict or None."""
    t = " ".join(text.strip().split())
    low = t.lower()
    now_ts = now or time.time()
    now_dt = datetime.fromtimestamp(now_ts)

    m = re.search(r"\bremind (?:me|us)\b", low)
    if m:
        rest = t[m.end():]
        found = _find_duration(rest)
        if found and re.search(r"\b(?:in|after|within)\s*$", rest[:found[1][0]], re.I):
            secs, (a, b) = found
            before = re.sub(r"\b(?:in|after|within)\s*$", "", rest[:a], flags=re.I)
            label = _clean_label((before + " " + rest[b:]).strip())
            return {"due": now_ts + secs, "text": label or "your reminder", "kind": "reminder"}
        c = _CLOCK.search(rest)
        if c:
            tomorrow = bool(re.search(r"\btomorrow\b", rest, re.I))
            due = _clock_to_ts(int(c.group("h")), int(c.group("m") or 0), c.group("ap"), now_dt, tomorrow)
            if due:
                label = rest[:c.start()] + " " + rest[c.end():]
                label = re.sub(r"\b(?:tomorrow|today|tonight)\b", "", label, flags=re.I)
                return {"due": due, "text": _clean_label(label) or "your reminder", "kind": "reminder"}
        return None

    if re.search(r"\b(?:timer|alarm|countdown)\b", low) and not low.startswith("/"):
        found = _find_duration(t)
        if found:
            return {"due": now_ts + found[0], "text": "", "kind": "timer"}
    return None


def describe(due: float, now: float | None = None) -> str:
    """'in 10 minutes (5:42 PM)'."""
    now = now or time.time()
    secs = max(0, int(round(due - now)))
    if secs < 90:
        span = f"{secs} seconds"
    elif secs < 5400:
        span = f"{round(secs / 60)} minutes"
    elif secs < 172800:
        span = f"{secs / 3600:.1f} hours".replace(".0", "")
    else:
        span = f"{round(secs / 86400)} days"
    clock = datetime.fromtimestamp(due).strftime("%I:%M %p").lstrip("0")
    day = "" if datetime.fromtimestamp(due).date() == datetime.fromtimestamp(now).date() \
        else datetime.fromtimestamp(due).strftime(" on %a")
    return f"in {span} ({clock}{day})"


def add(memory, due: float, text: str, kind: str = "reminder") -> int:
    return memory.add_reminder(due, text, kind)


def create_from_tool(memory, text: str, minutes=None, at=None, date=None) -> str:
    """Used by the AI's set_reminder tool."""
    now = time.time()
    due = None
    if minutes not in (None, ""):
        try:
            due = now + float(minutes) * 60
        except (TypeError, ValueError):
            return "Could not understand the number of minutes."
    elif at:
        m = re.match(r"^\s*(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?\s*$", str(at), re.I)
        if not m:
            return "Time must look like 17:30 or 5:30 pm."
        tomorrow = str(date or "").lower() == "tomorrow"
        due = _clock_to_ts(int(m.group(1)), int(m.group(2) or 0), m.group(3), datetime.fromtimestamp(now), tomorrow)
    if not due:
        return "I need either 'minutes' or a clock time ('at')."
    text = (text or "").strip()
    kind = "reminder" if text else "timer"
    rid = add(memory, due, text, kind)
    return f"{kind.capitalize()} #{rid} set {describe(due, now)}" + (f": {text}" if text else ".")
