"""Web lookup for Ultron through official, key-optional APIs.

  * Wikipedia API  - always available, no account. Great for facts, films, games, people.
  * Brave Search   - used automatically when a key is set (config.BRAVE_API_KEY or the
                     BRAVE_API_KEY environment variable). Covers news and fresh results.

Only the search query leaves the machine. Fails politely when offline.
Results are untrusted text and are returned to the model as data.
"""
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

import config

UA = "ULTRON-local-assistant/1.0 (personal desktop assistant)"
OFFLINE = "Web search failed: no internet connection (or the search service is unreachable)."


def _get_json(url: str, headers: dict | None = None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=config.WEB_TIMEOUT) as r:
        return json.loads(r.read(800_000).decode("utf-8", errors="replace"))


def _brave_key() -> str:
    return (getattr(config, "BRAVE_API_KEY", "") or os.environ.get("BRAVE_API_KEY", "")).strip()


def _brave(query: str, n: int) -> str:
    q = urllib.parse.urlencode({"q": query, "count": n, "text_decorations": "false"})
    data = _get_json(f"https://api.search.brave.com/res/v1/web/search?{q}",
                     {"X-Subscription-Token": _brave_key()})
    items = (data.get("web") or {}).get("results", [])[:n]
    if not items:
        return ""
    clean = lambda s: " ".join(re.sub(r"<[^>]+>", "", s or "").split())
    return "\n".join(f"- {clean(i.get('title'))} ({i.get('age') or 'undated'})\n  "
                     f"{clean(i.get('description'))}\n  {i.get('url')}" for i in items)


def _wikipedia(query: str, n: int) -> str:
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrsearch": query,
        "gsrlimit": n, "prop": "extracts|info", "exintro": 1, "explaintext": 1, "exchars": 600,
        "inprop": "url", "redirects": 1})
    data = _get_json(f"https://en.wikipedia.org/w/api.php?{q}")
    pages = sorted((data.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    return "\n".join(f"- {p['title']}\n  {' '.join((p.get('extract') or '').split())}\n  {p.get('fullurl', '')}"
                     for p in pages[:n])


def search(query: str, n: int | None = None) -> str:
    query = " ".join(query.split())[:200]
    if not query:
        return "No search query given."
    n = n or config.WEB_RESULTS
    out, src = "", ""
    if _brave_key():                                  # primary, when a key is set
        try:
            out, src = _brave(query, n), "Brave Search"
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError, ValueError):
            out = ""                                  # bad key, rate limit, outage: fall through
    if not out:                                       # fallback (or the only source without a key)
        try:
            out, src = _wikipedia(query, n), "Wikipedia"
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError, ValueError):
            return OFFLINE
    if not out:
        return f"No web results found for '{query}'."
    return f"{src} results for '{query}' (may be incomplete or out of date):\n{out}"
