"""audit_log (architecture.md) — who ran what, when.

Backed by RDS Postgres (APEX_DB=postgres, default) or SQLite (APEX_DB=sqlite,
local-dev fallback) via db.py — see db.py's module docstring for the staging
rationale. record_audit's signature doesn't change across backends.

Each event is also written as its own object to
s3://<APEX_ARTIFACTS_BUCKET>/logs/<session_id>/<timestamp>-<uuid>.json when
that bucket is configured, as a durable backup independent of direct Postgres
access — one immutable object per event, not one growing file, so concurrent
events for the same session can never race on a read-modify-write and lose a
line. Nothing in this repo currently reads this S3 copy back (api.py's
GET /pitch-packs/{id}/logs reads read_audit_log()/Postgres only); a future
reader should list the `logs/<session_id>/` prefix and sort by the embedded
timestamp rather than assuming a single-object-per-session shape.
"""
import json
import os
import time
import uuid

import boto3

from db import PLACEHOLDER, get_connection, init_schema

ARTIFACTS_BUCKET = os.environ.get("APEX_ARTIFACTS_BUCKET")

_s3 = None


def _s3_client():
    global _s3
    if _s3 is None:
        _s3 = boto3.client("s3")
    return _s3


def _append_to_s3(session_id: str, event_row: dict):
    if not ARTIFACTS_BUCKET:
        return
    # One immutable object per event (no read-modify-write of a shared file) —
    # concurrent events for the same session can never clobber each other.
    key = f"logs/{session_id}/{event_row['timestamp']:.6f}-{uuid.uuid4().hex[:8]}.json"
    try:
        _s3_client().put_object(Bucket=ARTIFACTS_BUCKET, Key=key, Body=json.dumps(event_row).encode())
    except Exception:
        pass  # a missing/unreachable bucket should never block the agent's actual work


def record_audit(session_id: str, role: str, event: str, detail: str = ""):
    init_schema()
    conn = get_connection()
    cur = conn.cursor()
    timestamp = time.time()
    cur.execute(
        "INSERT INTO audit_log (session_id, role, event, detail, timestamp) "
        f"VALUES ({PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER})",
        (session_id, role, event, detail, timestamp),
    )
    conn.commit()
    conn.close()
    _append_to_s3(session_id, {
        "session_id": session_id, "role": role, "event": event, "detail": detail, "timestamp": timestamp,
    })


def read_audit_log(session_id: str | None = None) -> list[dict]:
    init_schema()
    conn = get_connection()
    cur = conn.cursor()
    if session_id:
        cur.execute(
            f"SELECT id, session_id, role, event, detail, timestamp FROM audit_log "
            f"WHERE session_id = {PLACEHOLDER} ORDER BY id",
            (session_id,),
        )
    else:
        cur.execute("SELECT id, session_id, role, event, detail, timestamp FROM audit_log ORDER BY id")
    rows = cur.fetchall()
    conn.close()
    return [
        {"id": r[0], "session_id": r[1], "role": r[2], "event": r[3], "detail": r[4], "timestamp": r[5]}
        for r in rows
    ]


def list_sessions() -> list[dict]:
    init_schema()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT session_id, MIN(timestamp) AS started_at, MAX(timestamp) AS last_event, "
        "COUNT(*) AS event_count FROM audit_log GROUP BY session_id ORDER BY started_at DESC"
    )
    rows = cur.fetchall()
    conn.close()
    return [
        {"session_id": r[0], "started_at": r[1], "last_event": r[2], "event_count": r[3]}
        for r in rows
    ]
