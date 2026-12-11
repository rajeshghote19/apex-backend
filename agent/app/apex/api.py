"""FastAPI wrapper exposing APEX's agent over a stable REST contract for the
UI repo (apex-ui), instead of requiring the UI to speak AgentCore Runtime's
native protocol directly. Thin wrapper only — all agent logic stays in
main.py; this module adds HTTP routing, session bookkeeping, and S3/Postgres
artifact lookups. See docs/plan.md Phase 5.

Run locally: uvicorn api:app --host 127.0.0.1 --port 8080
"""
import asyncio
import os
import uuid
from typing import Literal

import boto3
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import main
from audit import list_sessions, read_audit_log
from auth import InvalidApiKeyError, hash_key, resolve_role
from extract import extract_text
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


@app.middleware("http")
async def _no_store(request, call_next):
    # Every route here is stateful, polled, or both (session status, deck
    # presigned URLs, audit logs) — nothing is ever safe to cache. Without
    # this, a GET with no explicit Cache-Control from FastAPI can get cached
    # at the edge by this workshop's CloudFront distribution (independent of
    # the browser's own fetch `cache` option, which only controls the
    # browser's local cache): the UI's poll of GET /pitch-packs/{id} then
    # keeps getting served the *first* "pending" response from CloudFront's
    # edge forever, never reaching this process again — indistinguishable
    # from the backend hanging, confirmed by a direct localhost curl
    # returning the real "done" state while the proxied browser request
    # stayed stuck.
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response

ARTIFACTS_BUCKET = os.environ.get("APEX_ARTIFACTS_BUCKET")

# In-memory session store for the MVP — the real result lives in Postgres
# (audit_log) and S3 (the deck); this dict is just "have we finished running
# yet" bookkeeping, fine to lose on a restart since nothing authoritative is
# only here. Each entry also carries "owner" (auth.hash_key of the creating
# caller's API key) so GET routes can refuse to return another caller's
# session (see _require_owner).
_sessions: dict[str, dict] = {}

# Keeps a strong reference to each in-flight run so asyncio doesn't garbage
# collect the task early; discarded once the task finishes either way.
_background_tasks: set[asyncio.Task] = set()


class SubmitRequest(BaseModel):
    rfp_text: str


class MessageRequest(BaseModel):
    text: str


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


def _invoke_agent_sync(payload: dict, ctx) -> list[str]:
    """Runs main.invoke()'s async generator to completion on its own event
    loop, in a dedicated thread (see _run_pitch_pack). main.invoke ultimately
    makes several genuinely-synchronous calls (boto3 Bedrock/S3, psycopg2
    Postgres) that aren't themselves wrapped in asyncio.to_thread — run
    inline on the main event loop, those block it for the agent's entire
    run, starving every other concurrent request including the polling GET
    this module relies on for status. A plain asyncio.create_task() does not
    fix this (it shares the same loop/thread); only a separate thread does.
    """
    async def _collect():
        text_parts = []
        async for event in main.invoke(payload, ctx):
            delta = event.get("event", {}).get("contentBlockDelta", {}).get("delta", {})
            if "text" in delta:
                text_parts.append(delta["text"])
        return text_parts

    return asyncio.run(_collect())


_CLASSIFICATION_KEYS = {
    "Quick Win": "quick_win",
    "Low Effort": "low_effort",
    "High Effort": "high_effort",
}


def _compute_coverage(asks: list[dict]) -> dict:
    """Per-run classification breakdown — not a global capability matrix, just
    counts over this session's asks (item 1's "capability coverage" scope)."""
    coverage = {"quick_win": 0, "low_effort": 0, "high_effort": 0, "gap": 0, "total": len(asks)}
    for ask in asks:
        classification = ask.get("classification", "")
        key = _CLASSIFICATION_KEYS.get(classification)
        if key is None and classification.startswith("GAP"):
            key = "gap"
        if key:
            coverage[key] += 1
    return coverage


def _add_source_urls(structured: dict) -> dict:
    """Attach a presigned HTTPS source_url alongside (never replacing) each
    claim's `source` s3:// URI, so citation links are actually clickable."""
    s3 = boto3.client("s3")

    def _presign(source: str | None) -> str | None:
        if not source or not source.startswith("s3://"):
            return None
        without_scheme = source[len("s3://"):]
        bucket, _, key = without_scheme.partition("/")
        if not bucket or not key:
            return None
        try:
            return s3.generate_presigned_url(
                "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=3600
            )
        except Exception:
            return None

    for ask in structured.get("asks", []):
        for claim_list in (ask.get("verified_claims", []), ask.get("dropped_uncited_claims", [])):
            for claim in claim_list:
                url = _presign(claim.get("source"))
                if url:
                    claim["source_url"] = url
    return structured


async def _run_pitch_pack(session_id: str, rfp_text: str, x_apex_api_key: str | None):
    owner = hash_key(x_apex_api_key)
    payload = {"prompt": rfp_text, "api_key": x_apex_api_key}
    ctx = type("Ctx", (), {"session_id": session_id})()

    try:
        text_parts = await asyncio.to_thread(_invoke_agent_sync, payload, ctx)
    except Exception as e:
        _sessions[session_id] = {"status": "error", "result": None, "error": str(e), "owner": owner}
        return

    result = {"summary": "".join(text_parts)}
    structured = main.get_structured_result(session_id)
    if structured is not None:
        # Drop the transient stage/stage_detail progress markers — they live in
        # the same bounded dict as the final result but are only meaningful
        # while status is "pending" (see get_pitch_pack).
        structured = {k: v for k, v in structured.items() if k not in ("stage", "stage_detail")}
        structured = _add_source_urls(structured)
        structured["coverage"] = _compute_coverage(structured.get("asks", []))
        result["structured"] = structured
    _sessions[session_id] = {"status": "done", "result": result, "owner": owner}


def _start_pitch_pack(rfp_text: str, x_apex_api_key: str | None) -> dict:
    # Role is never trusted from the client — it's resolved here from the
    # API key (and re-resolved again, independently, inside main.invoke)
    # rather than accepted as a request field a caller could just set.
    try:
        resolve_role(x_apex_api_key)
    except InvalidApiKeyError:
        raise HTTPException(status_code=401, detail="invalid API key")

    session_id = str(uuid.uuid4())
    _sessions[session_id] = {"status": "pending", "result": None, "owner": hash_key(x_apex_api_key)}

    # Runs as a detached task, not awaited here: a real run (4 specialist
    # agents, Guardrails checks, deck rendering) regularly takes well over a
    # minute, longer than this workshop's CloudFront proxy holds a client
    # connection open. Awaiting it inline meant a proxied client disconnect
    # cancelled the request task mid-run — the agent's work was silently
    # discarded. Returning session_id immediately and polling GET
    # /pitch-packs/{id} (already supported by apex-ui's ResultsView via
    # status: "pending") keeps every HTTP round trip short.
    task = asyncio.create_task(_run_pitch_pack(session_id, rfp_text, x_apex_api_key))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return {"session_id": session_id}


@app.post("/pitch-packs")
async def submit_pitch_pack(req: SubmitRequest, x_apex_api_key: str | None = Header(default=None)):
    return _start_pitch_pack(req.rfp_text, x_apex_api_key)


@app.post("/pitch-packs/upload")
async def upload_pitch_pack(file: UploadFile = File(...), x_apex_api_key: str | None = Header(default=None)):
    data = await file.read()
    try:
        rfp_text = extract_text(file.filename or "", data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _start_pitch_pack(rfp_text, x_apex_api_key)


@app.post("/pitch-packs/{session_id}/messages")
async def post_message(session_id: str, req: MessageRequest, x_apex_api_key: str | None = Header(default=None)):
    """Send a follow-up chat message into an *existing* session — the same
    agent instance (main.get_or_create_agent's per-session_id cache) keeps the
    prior conversation, so this is how both the chat tab's free-form Q&A and
    "revise the deck" prompts continue a run rather than starting a fresh one.
    Reuses the same pending/poll contract as POST /pitch-packs: this returns
    immediately, GET /pitch-packs/{session_id} is polled for the result.
    """
    session = _require_owner(session_id, x_apex_api_key)
    _sessions[session_id] = {**session, "status": "pending"}
    task = asyncio.create_task(_run_pitch_pack(session_id, req.text, x_apex_api_key))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return {"session_id": session_id}


@app.get("/pitch-packs")
async def get_pitch_pack_sessions():
    return {"sessions": list_sessions()}


@app.get("/pitch-packs/{session_id}")
async def get_pitch_pack(session_id: str, x_apex_api_key: str | None = Header(default=None)):
    session = _require_owner(session_id, x_apex_api_key)
    if session.get("status") == "pending":
        progress = main.get_structured_result(session_id) or {}
        if "stage" in progress:
            return {
                **session,
                "stage": progress["stage"],
                "stage_detail": progress.get("stage_detail", ""),
                "stage_log": progress.get("stage_log", []),
            }
    return session


@app.get("/pitch-packs/{session_id}/deck")
async def get_deck_url(
    session_id: str,
    format: str = "pptx",
    x_apex_api_key: str | None = Header(default=None),
):
    """Returns a presigned URL for the most recently generated report in the
    requested `format` ("pptx" or "pdf") — both are always produced by the
    same generate_report call (deck.py's build_report), so this just picks
    which file extension to serve for this download."""
    _require_owner(session_id, x_apex_api_key)
    if format not in ("pptx", "pdf"):
        raise HTTPException(status_code=400, detail="format must be 'pptx' or 'pdf'")
    if not ARTIFACTS_BUCKET:
        raise HTTPException(status_code=503, detail="APEX_ARTIFACTS_BUCKET not configured")
    s3 = boto3.client("s3")
    prefix = f"reports/{session_id}/"
    listing = s3.list_objects_v2(Bucket=ARTIFACTS_BUCKET, Prefix=prefix)
    contents = [o for o in listing.get("Contents", []) if o["Key"].endswith(f".{format}")]
    if not contents:
        raise HTTPException(status_code=404, detail=f"No .{format} report found for this session")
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
