"""Bedrock Guardrails contextual grounding check (architecture.md).

Runs the synthesized narrative against a dedicated Guardrail
(`ApexGroundingGuardrail`, id in agentcore/.env.local as APEX_GUARDRAIL_ID)
with a contextual grounding policy — checks whether a claim is actually
supported by the cited evidence text, independent of the deterministic
citation-matching in gate.py. This is a second, different check: gate.py
confirms the (source, client) pair was really returned by a tool; this
confirms the claim's *wording* doesn't say more than the evidence text
supports.
"""
import logging
import os

import boto3

logger = logging.getLogger(__name__)

GUARDRAIL_ID = os.environ.get("APEX_GUARDRAIL_ID")
GUARDRAIL_VERSION = os.environ.get("APEX_GUARDRAIL_VERSION")

_client = None


def _bedrock_runtime():
    global _client
    if _client is None:
        _client = boto3.client("bedrock-runtime")
    return _client


def check_grounding(claim_text: str, evidence_text: str, ask: str) -> dict:
    """Returns {grounded: bool, grounding_score: float, relevance_score: float}.

    `grounded` is based only on the GROUNDING filter (does the evidence support
    the claim) — the RELEVANCE filter (does this answer the query) is informational
    only here, since a deck bullet legitimately restates evidence rather than
    directly answering the ask as a question.
    """
    if not GUARDRAIL_ID or not GUARDRAIL_VERSION:
        raise RuntimeError(
            "APEX_GUARDRAIL_ID / APEX_GUARDRAIL_VERSION are not set — configure "
            "the ApexGroundingGuardrail in agentcore/.env.local"
        )
    resp = _bedrock_runtime().apply_guardrail(
        guardrailIdentifier=GUARDRAIL_ID,
        guardrailVersion=GUARDRAIL_VERSION,
        source="OUTPUT",
        content=[
            {"text": {"text": evidence_text, "qualifiers": ["grounding_source"]}},
            {"text": {"text": ask, "qualifiers": ["query"]}},
            {"text": {"text": claim_text, "qualifiers": ["guard_content"]}},
        ],
    )
    grounding_score = relevance_score = None
    # Fail closed: a claim is only "grounded" if we actually saw a GROUNDING
    # filter say so. A misconfigured/degraded Guardrail (missing its
    # contextual grounding policy, an API shape change, etc.) must not be
    # silently treated as "passed" — that would defeat the whole point of
    # this being a second, independent safety check.
    grounded = False
    found_grounding_filter = False
    for assessment in resp.get("assessments", []):
        for f in assessment.get("contextualGroundingPolicy", {}).get("filters", []):
            if f["type"] == "GROUNDING":
                found_grounding_filter = True
                grounding_score = f["score"]
                grounded = not f["detected"]
            elif f["type"] == "RELEVANCE":
                relevance_score = f["score"]
    if not found_grounding_filter:
        logger.error(
            "apply_guardrail returned no GROUNDING filter assessment — "
            "failing closed (grounded=False). Check the guardrail's "
            "contextual grounding policy is configured. response=%r", resp,
        )
    return {"grounded": grounded, "grounding_score": grounding_score, "relevance_score": relevance_score}
