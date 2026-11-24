"""Long-term memory recall: find what you told the assistant in earlier conversations.

Plain TF-IDF over every saved message and every conversation summary (no downloads, no GPU).
  context(memory, text)  -> a short block of relevant notes for the model, or ""
  describe(memory, text) -> readable results for the search_memory tool
"""
import math
import re
from collections import Counter

import config

STOP = set("""the and for are but not you your yours his her she him its our out was were been have has had
this that these those with from they them their then than there what when where which who whom why how will
would could should can cant cannot dont didnt doesnt just about into over also some any more most very much
get got let lets please tell show give make want need know like think say said hey hello thanks thank yes
okay well really actually maybe sure here now one two good great nice best better thing things
something anything going work works using use used again before after name today tomorrow time""".split())

_cache = {"sig": None, "docs": [], "idf": {}, "n": 0}


def tokens(text: str) -> list:
    out = []
    text = re.sub(r"['’]s\b", "", text.lower())           # dog's -> dog
    for w in re.findall(r"[a-z0-9]{3,}", text.replace("'", "")):
        if w in STOP or len(w) < 3:
            continue
        for suf in ("ing", "edly", "ed", "es", "s", "ly"):               # light stemming
            if len(w) > len(suf) + 3 and w.endswith(suf):
                w = w[:-len(suf)]
                break
        out.append(w)
    return out


def _vec(toks, idf, default_idf):
    tf = Counter(toks)
    v = {t: (1 + math.log(c)) * idf.get(t, default_idf) for t, c in tf.items()}
    norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
    return {t: x / norm for t, x in v.items()}


def _index(memory, exclude_conv):
    msgs = memory.all_messages(exclude_conv)
    sums = memory.all_summaries(exclude_conv)
    sig = (exclude_conv, len(msgs), msgs[0]["id"] if msgs else 0, len(sums),
           max((s["updated_at"] for s in sums), default=""))
    if sig == _cache["sig"]:
        return _cache
    raw = []
    for m in msgs:
        if len(m["content"]) < 25:
            continue
        raw.append(("user" if m["role"] == "user" else "assistant", m["conv_id"], m["created_at"], m["content"],
                    1.0 if m["role"] == "user" else 0.55))
    for s in sums:
        raw.append(("summary", s["conv_id"], s["updated_at"], s["summary"], 1.2))
    df = Counter()
    toks = []
    for r in raw:
        t = tokens(r[3])
        toks.append(t)
        df.update(set(t))
    n = max(1, len(raw))
    idf = {t: math.log((n + 1) / (c + 0.5)) + 1 for t, c in df.items()}
    default_idf = math.log(n + 1) + 1
    _cache.update(sig=sig, idf=idf, n=n, default_idf=default_idf,
                  docs=[(r, _vec(t, idf, default_idf)) for r, t in zip(raw, toks)])
    return _cache


def search(memory, query: str, exclude_conv=None, k=None, min_score=None) -> list:
    k = k or config.RECALL_MAX
    min_score = config.RECALL_MIN_SCORE if min_score is None else min_score
    qt = tokens(query)
    if not qt:
        return []
    idx = _index(memory, exclude_conv)
    if not idx["docs"]:
        return []
    qt = [t for t in qt if t in idx["idf"]]           # words never seen before can't match anything
    if not qt:
        return []
    q = _vec(qt, idx["idf"], idx["default_idf"])
    scored = []
    for (kind, conv, when, text, weight), dv in idx["docs"]:
        shared = q.keys() & dv.keys()
        if not shared:
            continue
        score = sum(q[t] * dv[t] for t in shared) * weight
        scored.append((score, kind, conv, when, text))
    scored.sort(reverse=True)
    out, per_conv = [], Counter()
    for score, kind, conv, when, text in scored:
        if score < min_score or per_conv[conv] >= 2:
            continue
        per_conv[conv] += 1
        out.append({"score": round(score, 3), "kind": kind, "conv": conv, "date": when[:10], "text": text})
        if len(out) >= k:
            break
    return out


def _label(r) -> str:
    return {"user": "you said", "assistant": "I said", "summary": "summary of an earlier chat"}[r["kind"]]


def context(memory, text: str, exclude_conv=None) -> str:
    """A compact block of notes to give the model, or '' when nothing relevant exists."""
    if len(text.split()) < 3 or text.startswith("/"):
        return ""
    hits = search(memory, text, exclude_conv)
    if not hits:
        return ""
    return "\n".join(f"- ({h['date']}, {_label(h)}) {' '.join(h['text'].split())[:240]}" for h in hits)


def describe(memory, query: str) -> str:
    hits = search(memory, query, k=5, min_score=0.12)
    if not hits:
        return "No matching past conversations."
    return "\n".join(f"[{h['date']}, {_label(h)}] {' '.join(h['text'].split())[:240]}" for h in hits)
