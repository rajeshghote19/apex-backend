"""audit_log (architecture.md) — who ran what, when.

SQLite for the MVP, same staging note as experts_db.py: swap for RDS Postgres
when moving toward production without changing record_audit's signature.
"""
import os
import sqlite3
import time

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
DB_PATH = os.path.join(DATA_DIR, "index", "audit.sqlite")


def _ensure_table(conn: sqlite3.Connection):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            role TEXT,
            event TEXT,
            detail TEXT,
            timestamp REAL
        )
    """)


def record_audit(session_id: str, role: str, event: str, detail: str = ""):
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    _ensure_table(conn)
    conn.execute(
        "INSERT INTO audit_log (session_id, role, event, detail, timestamp) VALUES (?, ?, ?, ?, ?)",
        (session_id, role, event, detail, time.time()),
    )
    conn.commit()
    conn.close()


def read_audit_log(session_id: str | None = None) -> list[dict]:
    if not os.path.exists(DB_PATH):
        return []
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    _ensure_table(conn)
    if session_id:
        rows = conn.execute("SELECT * FROM audit_log WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]
