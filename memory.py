"""SQLite storage: conversations, messages, preferences. Standard library only."""
import os
import sqlite3
import threading
from datetime import datetime

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT,
    personality TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    conv_id    INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id);
CREATE TABLE IF NOT EXISTS summaries (
    conv_id    INTEGER PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    summary    TEXT NOT NULL,
    msg_count  INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    due        REAL NOT NULL,
    text       TEXT NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'reminder',
    done       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learned (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,              -- 'fact' (about the user) or 'correction' (a mistake to avoid)
    text       TEXT NOT NULL,
    conv_id    INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learn_done (
    conv_id   INTEGER PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    msg_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS preferences (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Memory:
    def __init__(self, path: str | None = None):
        path = path or config.DB_PATH
        if not os.path.isabs(path):               # keep the database next to the app, whatever the cwd
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        # the UI streams replies from a worker thread, so share one connection
        # across threads and serialise access with a lock
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)

    # ---- helpers ----
    def _write(self, sql, params=()):
        with self._lock:
            cur = self._db.execute(sql, params)
            self._db.commit()
            return cur

    def _read(self, sql, params=()):
        with self._lock:
            return self._db.execute(sql, params).fetchall()

    # ---- conversations ----
    def new_conversation(self, personality: str) -> int:
        now = _now()
        cur = self._write(
            "INSERT INTO conversations (title, personality, created_at, updated_at) "
            "VALUES (NULL, ?, ?, ?)",
            (personality, now, now),
        )
        return cur.lastrowid

    def get_conversation(self, conv_id: int):
        rows = self._read("SELECT * FROM conversations WHERE id = ?", (conv_id,))
        return rows[0] if rows else None

    def last_conversation_id(self):
        rows = self._read(
            "SELECT id FROM conversations c "
            "WHERE EXISTS (SELECT 1 FROM messages m WHERE m.conv_id = c.id) "
            "ORDER BY updated_at DESC, id DESC LIMIT 1"
        )
        return rows[0]["id"] if rows else None

    def list_conversations(self, n: int = 10):
        return self._read(
            "SELECT c.id, c.title, c.updated_at, COUNT(m.id) AS n "
            "FROM conversations c LEFT JOIN messages m ON m.conv_id = c.id "
            "GROUP BY c.id HAVING n > 0 "
            "ORDER BY c.updated_at DESC, c.id DESC LIMIT ?",
            (n,),
        )

    def delete_conversation(self, conv_id: int) -> None:
        self._write("DELETE FROM conversations WHERE id = ?", (conv_id,))

    def set_title_if_empty(self, conv_id: int, title: str) -> None:
        self._write("UPDATE conversations SET title = ? WHERE id = ? AND title IS NULL",
                    (title, conv_id))

    def set_personality(self, conv_id: int, name: str) -> None:
        self._write("UPDATE conversations SET personality = ? WHERE id = ?", (name, conv_id))

    # ---- messages ----
    def add_message(self, conv_id: int, role: str, content: str) -> None:
        now = _now()
        with self._lock:
            self._db.execute(
                "INSERT INTO messages (conv_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (conv_id, role, content, now),
            )
            self._db.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conv_id))
            self._db.commit()

    def load_messages(self, conv_id: int, limit: int | None = None):
        rows = self._read(
            "SELECT role, content FROM messages WHERE conv_id = ? ORDER BY id", (conv_id,)
        )
        if limit:
            rows = rows[-limit:]
        return [{"role": r["role"], "content": r["content"]} for r in rows]

    def search(self, term: str, limit: int = 8):
        like = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        return self._read(
            "SELECT m.conv_id, m.role, m.content, m.created_at, c.title "
            "FROM messages m JOIN conversations c ON c.id = m.conv_id "
            "WHERE m.content LIKE ? ESCAPE '\\' ORDER BY m.id DESC LIMIT ?",
            (like, limit),
        )

    # ---- long-term memory: summaries and recall ----
    def message_count(self, conv_id: int) -> int:
        return self._read("SELECT COUNT(*) AS n FROM messages WHERE conv_id = ?", (conv_id,))[0]["n"]

    def conversations_to_summarize(self, min_msgs: int = 4, limit: int = 3, exclude=None):
        return self._read(
            "SELECT c.id, COUNT(m.id) AS n FROM conversations c "
            "JOIN messages m ON m.conv_id = c.id LEFT JOIN summaries s ON s.conv_id = c.id "
            "WHERE (? IS NULL OR c.id != ?) GROUP BY c.id "
            "HAVING n >= ? AND (MAX(s.msg_count) IS NULL OR MAX(s.msg_count) < n - 1) "
            "ORDER BY c.updated_at DESC LIMIT ?",
            (exclude, exclude, min_msgs, limit),
        )

    def save_summary(self, conv_id: int, summary: str, msg_count: int) -> None:
        self._write(
            "INSERT INTO summaries (conv_id, summary, msg_count, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(conv_id) DO UPDATE SET summary = excluded.summary, "
            "msg_count = excluded.msg_count, updated_at = excluded.updated_at",
            (conv_id, summary, msg_count, _now()),
        )

    def all_summaries(self, exclude=None):
        return self._read(
            "SELECT s.conv_id, s.summary, s.updated_at, c.title FROM summaries s "
            "JOIN conversations c ON c.id = s.conv_id WHERE (? IS NULL OR s.conv_id != ?) "
            "ORDER BY s.updated_at DESC",
            (exclude, exclude),
        )

    def all_messages(self, exclude=None, limit: int = 8000):
        return self._read(
            "SELECT id, conv_id, role, content, created_at FROM messages "
            "WHERE (? IS NULL OR conv_id != ?) ORDER BY id DESC LIMIT ?",
            (exclude, exclude, limit),
        )

    # ---- reminders and timers ----
    def add_reminder(self, due: float, text: str, kind: str = "reminder") -> int:
        return self._write(
            "INSERT INTO reminders (due, text, kind, done, created_at) VALUES (?, ?, ?, 0, ?)",
            (due, text, kind, _now()),
        ).lastrowid

    def due_reminders(self, now: float):
        return self._read("SELECT id, due, text, kind FROM reminders WHERE done = 0 AND due <= ? ORDER BY due", (now,))

    def mark_reminder_done(self, rid: int) -> None:
        self._write("UPDATE reminders SET done = 1 WHERE id = ?", (rid,))

    def list_reminders(self):
        return self._read("SELECT id, due, text, kind FROM reminders WHERE done = 0 ORDER BY due")

    def cancel_reminder(self, rid=None) -> int:
        if rid is None:
            return self._write("UPDATE reminders SET done = 1 WHERE done = 0").rowcount
        return self._write("UPDATE reminders SET done = 1 WHERE id = ? AND done = 0", (rid,)).rowcount

    # ---- learned: facts and corrections picked up automatically (see learn.py) ----
    def add_learned(self, kind: str, text: str, conv_id=None) -> int:
        return self._write("INSERT INTO learned (kind, text, conv_id, created_at) VALUES (?, ?, ?, ?)",
                           (kind, text, conv_id, _now())).lastrowid

    def list_learned(self, kind=None):
        if kind:
            return self._read("SELECT id, kind, text, created_at FROM learned WHERE kind = ? ORDER BY id", (kind,))
        return self._read("SELECT id, kind, text, created_at FROM learned ORDER BY id")

    def del_learned(self, lid=None) -> int:
        if lid is None:
            return self._write("DELETE FROM learned").rowcount
        return self._write("DELETE FROM learned WHERE id = ?", (lid,)).rowcount

    def trim_learned(self, kind: str, keep: int) -> None:
        self._write("DELETE FROM learned WHERE kind = ? AND id NOT IN "
                    "(SELECT id FROM learned WHERE kind = ? ORDER BY id DESC LIMIT ?)", (kind, kind, keep))

    def mark_learned_from(self, conv_id: int, msg_count: int) -> None:
        self._write("INSERT INTO learn_done (conv_id, msg_count) VALUES (?, ?) "
                    "ON CONFLICT(conv_id) DO UPDATE SET msg_count = excluded.msg_count", (conv_id, msg_count))

    def conversations_to_learn(self, min_msgs: int = 4, limit: int = 2, exclude=None):
        return self._read(
            "SELECT c.id, COUNT(m.id) AS n FROM conversations c "
            "JOIN messages m ON m.conv_id = c.id LEFT JOIN learn_done d ON d.conv_id = c.id "
            "WHERE (? IS NULL OR c.id != ?) GROUP BY c.id "
            "HAVING n >= ? AND (MAX(d.msg_count) IS NULL OR MAX(d.msg_count) < n - 1) "
            "ORDER BY c.updated_at DESC LIMIT ?",
            (exclude, exclude, min_msgs, limit),
        )

    # ---- preferences ----
    def set_pref(self, key: str, value: str) -> None:
        self._write(
            "INSERT INTO preferences (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def del_pref(self, key: str) -> bool:
        return self._write("DELETE FROM preferences WHERE key = ?", (key,)).rowcount > 0

    def get_prefs(self) -> dict:
        return {r["key"]: r["value"] for r in self._read("SELECT key, value FROM preferences ORDER BY key")}