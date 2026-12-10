"""audit_log (architecture.md) — who ran what, when.

Backed by RDS Postgres (APEX_DB=postgres, default) or SQLite (APEX_DB=sqlite,
local-dev fallback) via db.py — see db.py's module docstring for the staging
rationale. record_audit's signature doesn't change across backends.

Each event is also appended to s3://<APEX_ARTIFACTS_BUCKET>/logs/<session_id>/audit.jsonl
when that bucket is configured, so the UI's GET /pitch-packs/{id}/logs endpoint
has a durable copy independent of direct Postgres access (see api.py, docs/plan.md Phase 5).
"""
import json
import os
import time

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
    key = f"logs/{session_id}/audit.jsonl"
    try:
        s3 = _s3_client()
        try:
            existing = s3.get_object(Bucket=ARTIFACTS_BUCKET, Key=key)["Body"].read().decode()
        except s3.exceptions.NoSuchKey:
            existing = ""
        s3.put_object(Bucket=ARTIFACTS_BUCKET, Key=key, Body=(existing + json.dumps(event_row) + "\n").encode())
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
