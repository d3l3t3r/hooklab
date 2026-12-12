"""Structured, local history and explicitly approved job actions."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
import sqlite3
from threading import Lock
from uuid import uuid4


_DB = Path(__file__).resolve().parents[1] / ".hooklab-state" / "history.sqlite3"
_LOGGER = logging.getLogger(__name__)
_SCHEMA_LOCK = Lock()
_initialized = set()
_SECRET = re.compile(r"(?i)(?:sk-(?:ant-)?[\w-]{12,}|Bearer\s+[\w.-]{8,}|(?:api[_ -]?key|token|password)\s*[:=]\s*\S+)")
_URL = re.compile(r"https?://[^\s]+", re.I)
ACTIONS = {"retry_clip": "Reîncearcă randarea clipului", "use_library": "Înlocuiește fundalul stock cu unul local"}


def safe_text(value, limit=500):
    cleaned = _SECRET.sub("[ascuns]", str(value or ""))
    return _URL.sub("[link]", cleaned)[:limit]


@contextmanager
def _db():
    _DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_DB, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        with _SCHEMA_LOCK:
            if _DB not in _initialized:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS events (
                        id INTEGER PRIMARY KEY, job TEXT NOT NULL, at TEXT NOT NULL,
                        kind TEXT NOT NULL, message TEXT NOT NULL, details TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS events_job ON events(job, id);
                    CREATE INDEX IF NOT EXISTS events_kind ON events(kind, id);
                    CREATE TABLE IF NOT EXISTS suggestions (
                        job TEXT NOT NULL, id TEXT NOT NULL, action TEXT NOT NULL,
                        clip TEXT NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL,
                        PRIMARY KEY(job, id)
                    );
                """)
                _initialized.add(_DB)
        conn.execute("PRAGMA synchronous=NORMAL")
        with conn:
            yield conn
    finally:
        conn.close()


def record(job, kind, message, **details):
    values = (job, datetime.now(timezone.utc).isoformat(timespec="seconds"), kind,
              safe_text(message, 6000), json.dumps(details, ensure_ascii=False))
    try:
        with _db() as conn:
            conn.execute("INSERT INTO events(job,at,kind,message,details) VALUES(?,?,?,?,?)", values)
    except (OSError, sqlite3.Error):
        _LOGGER.warning("Hooklab could not persist a history event.")


def _event(row):
    value = dict(row)
    value["details"] = json.loads(value["details"])
    return value


def events(job, limit=None):
    with _db() as conn:
        if limit is None:
            rows = conn.execute("SELECT * FROM events WHERE job=? ORDER BY id", (job,)).fetchall()
        else:
            rows = list(reversed(conn.execute(
                "SELECT * FROM events WHERE job=? ORDER BY id DESC LIMIT ?", (job, limit)
            ).fetchall()))
        return [_event(row) for row in rows]


def rejected_uploads(limit):
    with _db() as conn:
        rows = conn.execute("SELECT * FROM events WHERE kind='upload_error' ORDER BY id DESC LIMIT ?", (limit,))
        return [_event(row) for row in rows]


def propose(job, action, clip, reason, automatic=False):
    suggestion_id = f"{action}-{clip}" if automatic else uuid4().hex
    try:
        with _db() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO suggestions(job,id,action,clip,reason,status) VALUES(?,?,?,?,?,'pending')",
                (job, suggestion_id, action, clip, safe_text(reason)),
            )
    except (OSError, sqlite3.Error):
        if not automatic:
            raise
        _LOGGER.warning("Hooklab could not persist a repair suggestion.")


def suggestions(job):
    with _db() as conn:
        rows = conn.execute("SELECT id,action,clip,reason,status FROM suggestions WHERE job=?",
                            (job,)).fetchall()
    return [{**dict(row), "label": ACTIONS.get(row["action"], "Remediere")} for row in rows]


def claim(job, suggestion_id, status):
    with _db() as conn:
        result = conn.execute(
            "UPDATE suggestions SET status=? WHERE job=? AND id=? AND status='pending'",
            (status, job, suggestion_id),
        )
        if not result.rowcount:
            return None
        return dict(conn.execute("SELECT * FROM suggestions WHERE job=? AND id=?",
                                 (job, suggestion_id)).fetchone())


def set_status(job, suggestion_id, status):
    with _db() as conn:
        conn.execute("UPDATE suggestions SET status=? WHERE job=? AND id=?", (status, job, suggestion_id))
