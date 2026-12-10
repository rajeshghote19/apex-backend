"""FastAPI wrapper exposing APEX's agent over a stable REST contract for the
UI repo (apex-ui), instead of requiring the UI to speak AgentCore Runtime's
native protocol directly. Thin wrapper only — all agent logic stays in
main.py; this module adds HTTP routing, session bookkeeping, and S3/Postgres
artifact lookups. See docs/plan.md Phase 5.

Run locally: uvicorn api:app --host 127.0.0.1 --port 8080
"""
import os
import uuid
from typing import Literal

import boto3
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import main
from audit import read_audit_log
from auth import InvalidApiKeyError, hash_key, resolve_role
from outcomes import record_claim_feedback, record_pitch_outcome

app = FastAPI(title="APEX API", version="0.1.0")

# Permissive CORS: the UI and this API are same-origin in the deployed
# workshop setup (both behind $WORKSHOP_URL/app/<port>/), but local dev
# (vite on one port, uvicorn on another) needs this. No cookies are used —
# auth is the X-Apex-Api-Key header — so a wildcard origin carries no
# credential-leak risk.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ARTIFACTS_BUCKET = os.environ.get("APEX_ARTIFACTS_BUCKET")

# In-memory session store for the MVP — the real result lives in Postgres
# (audit_log) and S3 (the deck); this dict is just "have we finished running
# yet" bookkeeping, fine to lose on a restart since nothing authoritative is
# only here. Each entry also carries "owner" (auth.hash_key of the creating
# caller's API key) so GET routes can refuse to return another caller's
# session (see _require_owner).
_sessions: dict[str, dict] = {}


class SubmitRequest(BaseModel):
    rfp_text: str


class FeedbackRequest(BaseModel):
    claims: list[dict] = []
    result: Literal["won", "lost", None] = None


def _require_owner(session_id: str, x_apex_api_key: str | None) -> dict:
    """404 (not 403) on a mismatch — same response as a session that doesn't
    exist at all, so a non-owner can't even confirm a given session_id is
    valid."""
    session = _sessions.get(session_id)
    if session is None or session.get("owner") != hash_key(x_apex_api_key):
        raise HTTPException(status_code=404, detail="Unknown session_id")
    return session


@app.post("/pitch-packs")
async def submit_pitch_pack(req: SubmitRequest, x_apex_api_key: str | None = Header(default=None)):
    # Role is never trusted from the client — it's resolved here from the
    # API key (and re-resolved again, independently, inside main.invoke)
    # rather than accepted as a request field a caller could just set.
    try:
        resolve_role(x_apex_api_key)
    except InvalidApiKeyError:
        raise HTTPException(status_code=401, detail="invalid API key")

    session_id = str(uuid.uuid4())
    _sessions[session_id] = {"status": "pending", "result": None, "owner": hash_key(x_apex_api_key)}

    payload = {"prompt": req.rfp_text, "api_key": x_apex_api_key}
    ctx = type("Ctx", (), {"session_id": session_id})()

    text_parts = []
    try:
        async for event in main.invoke(payload, ctx):
            delta = event.get("event", {}).get("contentBlockDelta", {}).get("delta", {})
            if "text" in delta:
                text_parts.append(delta["text"])
    except Exception as e:
        _sessions[session_id] = {"status": "error", "result": None, "error": str(e), "owner": hash_key(x_apex_api_key)}
        raise HTTPException(status_code=500, detail=str(e))

    result = {"summary": "".join(text_parts)}
    structured = main.get_structured_result(session_id)
    if structured is not None:
        result["structured"] = structured
    _sessions[session_id] = {"status": "done", "result": result, "owner": hash_key(x_apex_api_key)}
    return {"session_id": session_id}


@app.get("/pitch-packs/{session_id}")
async def get_pitch_pack(session_id: str, x_apex_api_key: str | None = Header(default=None)):
    return _require_owner(session_id, x_apex_api_key)


@app.get("/pitch-packs/{session_id}/deck")
async def get_deck_url(session_id: str, x_apex_api_key: str | None = Header(default=None)):
    _require_owner(session_id, x_apex_api_key)
    if not ARTIFACTS_BUCKET:
        raise HTTPException(status_code=503, detail="APEX_ARTIFACTS_BUCKET not configured")
    s3 = boto3.client("s3")
    prefix = f"decks/{session_id}/"
    listing = s3.list_objects_v2(Bucket=ARTIFACTS_BUCKET, Prefix=prefix)
    contents = listing.get("Contents", [])
    if not contents:
        raise HTTPException(status_code=404, detail="No deck found for this session")
    key = max(contents, key=lambda o: o["LastModified"])["Key"]
    url = s3.generate_presigned_url(
        "get_object", Params={"Bucket": ARTIFACTS_BUCKET, "Key": key}, ExpiresIn=3600
    )
    return {"url": url}


@app.get("/pitch-packs/{session_id}/logs")
async def get_logs(session_id: str, x_apex_api_key: str | None = Header(default=None)):
    _require_owner(session_id, x_apex_api_key)
    return {"events": read_audit_log(session_id)}


@app.post("/pitch-packs/{session_id}/feedback")
async def submit_feedback(session_id: str, req: FeedbackRequest):
    if req.claims:
        record_claim_feedback(session_id, req.claims)
    if req.result:
        record_pitch_outcome(session_id, req.result)
    return {"recorded_claims": len(req.claims), "result": req.result}
