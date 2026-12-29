"""Small SQLite store for memories (Phase 1) and posted findings + team feedback (Phase 3).

One file (``stack_review.db_path``, e.g. on a PersistentVolume at /data/ai-reviewer.db). Empty path = off.
SQLite is enough for one reviewer pod; the plan's Postgres + pgvector replaces it when we scale out.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from pr_agent.config_loader import get_settings

_LOCK = threading.Lock()
_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT NOT NULL,
    text TEXT NOT NULL,
    author TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS memories_project ON memories(project);
CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT NOT NULL,
    mr TEXT,
    file TEXT,
    header TEXT,
    content TEXT,
    severity TEXT,
    embedding TEXT,          -- JSON list of floats, or NULL
    note_ref TEXT,           -- provider id of the posted comment, to read reactions later
    feedback TEXT,           -- 'up', 'down', 'addressed', 'ignored' or NULL
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS findings_project ON findings(project);
"""


def db_path() -> str:
    return str(get_settings().get("stack_review.db_path", "") or "")


def enabled() -> bool:
    return bool(db_path())


@contextmanager
def connect():
    path = db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        conn = sqlite3.connect(path, timeout=10)
        try:
            conn.executescript(_SCHEMA)
            yield conn
            conn.commit()
        finally:
            conn.close()


def add_memory(project: str, text: str, author: str | None = None) -> int:
    with connect() as conn:
        cur = conn.execute("INSERT INTO memories(project, text, author, created) VALUES (?, ?, ?, ?)",
                           (project, text.strip(), author, time.time()))
        return int(cur.lastrowid)


def list_memories(project: str, limit: int = 50) -> list[dict]:
    if not enabled():
        return []
    with connect() as conn:
        rows = conn.execute("SELECT id, text, author FROM memories WHERE project = ? ORDER BY id DESC LIMIT ?",
                            (project, limit)).fetchall()
    return [{"id": r[0], "text": r[1], "author": r[2]} for r in rows]


def forget_memory(project: str, memory_id: int) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM memories WHERE project = ? AND id = ?", (project, memory_id))
        return cur.rowcount > 0


def add_finding(project: str, mr: str, file: str, header: str, content: str, severity: str,
                embedding: list[float] | None, note_ref: str | None = None) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO findings(project, mr, file, header, content, severity, embedding, note_ref, created) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (project, mr, file, header, content, severity, json.dumps(embedding) if embedding else None,
             note_ref, time.time()))
        return int(cur.lastrowid)


def set_feedback(finding_id: int, feedback: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE findings SET feedback = ? WHERE id = ?", (feedback, finding_id))


def findings_with_feedback(project: str, feedback: tuple[str, ...]) -> list[dict]:
    if not enabled():
        return []
    marks = ",".join("?" for _ in feedback)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT id, header, content, severity, embedding FROM findings "
            f"WHERE project = ? AND feedback IN ({marks}) AND embedding IS NOT NULL",
            (project, *feedback)).fetchall()
    return [{"id": r[0], "header": r[1], "content": r[2], "severity": r[3], "embedding": json.loads(r[4])}
            for r in rows]


def findings_awaiting_feedback(project: str, limit: int = 200) -> list[dict]:
    if not enabled():
        return []
    with connect() as conn:
        rows = conn.execute("SELECT id, mr, note_ref FROM findings WHERE project = ? AND feedback IS NULL "
                            "AND note_ref IS NOT NULL ORDER BY id DESC LIMIT ?", (project, limit)).fetchall()
    return [{"id": r[0], "mr": r[1], "note_ref": r[2]} for r in rows]
