from typing import Any
from collections import OrderedDict
from strands import Agent, tool
import asyncio
import time
from strands.agent.conversation_manager.null_conversation_manager import NullConversationManager
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from model.load import load_model
from agents import (
    build_credentials_agent,
    build_proposal_agent,
    build_resume_agent,
    build_web_intel_agent,
)
from gate import EvidenceRegistry, GroundingRegistry, verify_and_score, make_citation_key, HIGH_CONFIDENCE
from deck import build_report
from guardrails import check_grounding as _check_grounding
from audit import record_audit
from outcomes import record_claim_feedback as _record_claim_feedback
from outcomes import record_pitch_outcome as _record_pitch_outcome
from rbac import resolve_allowed_tiers
from auth import resolve_role, InvalidApiKeyError

app = BedrockAgentCoreApp()
log = app.logger

# Highest-stakes agent in the system — 10-20+ tool-call turns per run, tracking
# citation-key fidelity, exact-wording grounding, and EXTERNAL_WEB isolation —
# invoked once per session. Opus would otherwise be the natural pick for that
# (premium paid once, not multiplied by ask count like a specialist's model
# choice would be), but this account's nxt-hack-AgentCoreStarterKitPolicy has
# an explicit, account-wide Deny on every "*opus*" foundation model
# (Sid DenyOpusForCodeEditor) — not something this project can opt out of.
# Sonnet 5.5 (same as model/load.py's shared DEFAULT_MODEL_ID) is the
# strongest model actually usable here.
ORCHESTRATOR_MODEL_ID = "global.anthropic.claude-sonnet-5-5"

# Structured submit_pitch_pack/generate_report results, keyed by session_id,
# so api.py can expose the real verify_and_score()/deck output instead of only
# the streamed text summary — populated by the tools in build_tools() below,
# read via get_structured_result(). Bounded the same way as the agent cache
# (agent_factory below) so a long-running process can't leak memory.
_structured_results: OrderedDict[str, dict] = OrderedDict()


def _record_structured_result(session_id: str, **fields):
    entry = _structured_results.setdefault(session_id, {})
    entry.update(fields)
    _structured_results.move_to_end(session_id)
    if len(_structured_results) > 128:
        _structured_results.popitem(last=False)


def get_structured_result(session_id: str) -> dict | None:
    return _structured_results.get(session_id)


MAX_SPECIALIST_RETRIES = 3


def _is_weak_specialist_result(result: dict) -> bool:
    """Deterministic pre-gate validation check — same spirit as the
    Verification & Scoring Gate (gate.py), run one layer earlier: a
    specialist's result needs a retry if it errored outright, reported an
    explicit gap, or every match it found scores below the same
    HIGH_CONFIDENCE bar gate.verify_and_score later uses for Quick Win
    classification. A weak-but-nonempty result is still retried — the goal is
    to give the orchestrator the strongest evidence available, not just any."""
    if "error" in result:
        return True
    if result.get("gap"):
        return True
    scores = [m.get("score") or 0 for m in result.get("matches", [])]
    return bool(scores) and max(scores) < HIGH_CONFIDENCE


def _merge_specialist_results(base: dict, retry: dict) -> dict:
    """Appends a retry attempt's matches onto the prior attempt's rather than
    replacing them — a retry that finds *some* evidence shouldn't discard a
    weaker-but-real match an earlier attempt already found. Deduplicates by
    citation_key, keeping whichever copy scored higher."""
    if "error" in retry:
        return base if "error" not in base else retry
    merged_by_key: dict = {}
    if "error" not in base:
        for m in base.get("matches", []):
            merged_by_key[m.get("citation_key")] = m
    for m in retry.get("matches", []):
        key = m.get("citation_key")
        existing = merged_by_key.get(key)
        if existing is None or (m.get("score") or 0) > (existing.get("score") or 0):
            merged_by_key[key] = m
    matches = list(merged_by_key.values())
    return {
        "matches": matches,
        "gap": len(matches) == 0,
        "reasoning": retry.get("reasoning") or base.get("reasoning", ""),
    }


# Specialist keys whose matches are meant to become citable claims. web_intel
# is deliberately excluded — its results are narrative-only (source_origin
# "EXTERNAL_WEB") and never registered in the EvidenceRegistry in the first
# place, so there's nothing for this backstop to backfill for it.
CITABLE_SPECIALISTS = ("credentials", "proposals", "experts")


def _backfill_omitted_evidence(asks: list[dict], ask_evidence: dict[str, dict]) -> list[dict]:
    """Deterministic backstop, same spirit as gate.py's citation check: every
    other "never invent"/"never drop silently" guarantee in this system is
    enforced in code, but whether the orchestrator actually copies a
    specialist's gather_evidence findings into submit_pitch_pack's claims was
    previously enforced nowhere — if the LLM simply forgot one specialist for
    one ask, that evidence vanished with no trace (not even a
    dropped_uncited_claim, since it was never submitted at all). This runs
    just before gate.verify_and_score: for each ask, if a citable specialist
    found real matches but none of its citation_keys appear among the
    orchestrator's submitted claims for that ask, auto-append its single
    highest-scoring match as a claim before verification proceeds.
    """
    backfilled = []
    for item in asks:
        evidence = ask_evidence.get(item.get("ask"), {})
        claims = list(item.get("claims", []))
        cited_keys = {
            c.get("citation_key") or make_citation_key(c.get("source"), c.get("client"))
            for c in claims
        }
        for specialist in CITABLE_SPECIALISTS:
            specialist_result = evidence.get(specialist, {})
            if "error" in specialist_result:
                continue
            matches = specialist_result.get("matches", [])
            if not matches or any(m.get("citation_key") in cited_keys for m in matches):
                continue
            best = max(matches, key=lambda m: m.get("score") or 0)
            claims.append({
                "source": best.get("source"),
                "client": best.get("client") or best.get("name"),
                "statement": best.get("reasoning") or f"Relevant match found by the {specialist} specialist.",
                "citation_key": best.get("citation_key"),
                "reasoning": best.get("reasoning"),
            })
        backfilled.append({**item, "claims": claims})
    return backfilled


_MAX_STAGE_LOG = 200


def _record_progress(session_id: str, stage: str, detail: str = ""):
    """Lightweight current-stage marker for api.py's polling GET to surface
    while a run is still "pending" — piggybacks on the same bounded LRU dict
    as the final structured result, keyed by the same session_id, so there's
    no second bookkeeping structure to keep in sync.

    Also appends to `stage_log` (bounded to the last _MAX_STAGE_LOG entries)
    so the UI can render the full in-progress line history — not just the
    single latest stage/detail — which matters once concurrent work (e.g.
    check_grounding_batch) can produce several lines in quick succession
    rather than one at a time."""
    existing = _structured_results.get(session_id, {})
    log = [*existing.get("stage_log", []), {"stage": stage, "detail": detail, "at": time.time()}]
    if len(log) > _MAX_STAGE_LOG:
        log = log[-_MAX_STAGE_LOG:]
    _record_structured_result(session_id, stage=stage, stage_detail=detail, stage_log=log)

DEFAULT_SYSTEM_PROMPT = """
You are APEX (Agentic Pitch & Evidence eXtractor), the Orchestrator for Dentsu bid managers.

Given an unseen RFP, your job is:
1. Extract the client's ask: goals, scope, and evaluation criteria.
2. For each distinct ask, call `gather_evidence` exactly once. It dispatches all four
   specialist agents (Credentials & Case Study, Proposal Strategy, Resume & SME Matching,
   Client & Market Web Intelligence) in parallel and returns each one's structured
   findings — matches with `source`, `client`, `score`, `reasoning`, and `citation_key`
   (a precomputed string identifying this exact piece of evidence — copy it verbatim into
   your later claims/evidence rather than trying to reconstruct `client` vs. a candidate's
   name yourself; this matters especially for resume matches, where `client` actually holds
   the candidate's name), or `gap: true` if that specialist found nothing. A specialist can
   fail independently (e.g. a transient tool error) without blocking the other three; treat
   a failed specialist as a gap for that evidence type, not a hard error for the whole ask.
3. When you've gathered evidence for every ask, call `submit_pitch_pack` exactly once
   with the full list of asks and the claims you want to make for each, citing the
   `citation_key` (plus `source`/`client` for display) a specialist actually reported via
   `gather_evidence`. For each claim, also copy that matching evidence's `reasoning`
   (one short sentence, as returned by `gather_evidence`) into the claim's `reasoning`
   field — this is surfaced to the bid manager as a hover tooltip on the relevance score,
   never gate-verified like `citation_key` is. `submit_pitch_pack` runs a deterministic
   verification gate: any
   claim whose `citation_key` doesn't match something actually returned this session is
   dropped before you see the final pack, and each ask is classified Quick Win / Low
   Effort / High Effort / GAP based on the verified evidence. For any ask that looks
   likely to end up a GAP or have claims dropped (weak or no matches from
   `gather_evidence`), also include that ask's `web_intel` matches (source_origin
   "EXTERNAL_WEB" — e.g. other orgs' public use cases/case studies for a similar ask) as
   `web_intel_matches` on that ask's entry in `asks`. These are carried through for
   reference only — never treated as cited evidence, never eligible for
   `generate_report`'s proof-point evidence, and never require a second
   `submit_pitch_pack` call.
4. Once you know every verified claim you plan to put in the deck across every ask, call
   `check_grounding_batch` ONCE with all of them together — this is a second, independent
   check (Bedrock Guardrails contextual grounding) that your phrasing doesn't say more than
   the evidence actually supports, and the batch tool runs every claim's check concurrently
   instead of one sequential call per claim, so prefer it over calling `check_grounding`
   claim by claim. Each item needs the claim's wording (`claim_text`), the evidence snippet
   it's based on, the ask, and that claim's `source`/`client`. If any result comes back
   `grounded: false`, reword that one claim to match the evidence more closely and re-check
   it (either tool works for a single reworded claim) — `generate_report` structurally
   re-checks this (not just citations) and will drop any evidence whose exact `statement`
   text was never passed to a grounding check as `claim_text`, or that failed.
5. Call `generate_report` exactly once with the full pitch narrative (problem_statement,
   capabilities, stakeholders, approach, usp, enablement) and `proof_points` — one entry
   per ask, each with its classification and its verified, grounding-checked evidence as
   {source, client, statement}. Each evidence item's `statement` must be the exact
   `claim_text` string you already passed to `check_grounding` for it — the wording must
   match exactly for the grounding check to count. For GAP asks, pass an empty evidence
   list rather than inventing one; say so explicitly in your final answer too. The Client
   & Market Web Intelligence findings (source_origin "EXTERNAL_WEB") are for
   problem_statement/usp/enablement narrative context ONLY — never put them in a
   proof_point's evidence list; `generate_report` rejects any that slip through.
6. Present the final pitch-starter summary to the user, including the report's file paths —
   both a .pptx and a .pdf are generated from the same content; the bid manager chooses
   which to download.

If, in a later message (including from the chat tab), the bid manager asks you to change
the deck — reorder slides, drop or re-emphasize a proof point, reword problem_statement/
capabilities/stakeholders/approach/usp/enablement — call `generate_report` again with the
revised narrative. Only reuse evidence whose exact (source, client, statement) already passed
`check_grounding` this session; dropping or reordering existing verified proof points is fine,
but never add a new claim this way without first citing it via `gather_evidence` and
`check_grounding` like any other claim. Each call adds a new version to this session's deck
history rather than only keeping the latest.

Never invent case studies, clients, experts, or results. Every factual claim about prior
work must trace to a tool result from this session — enforced by `submit_pitch_pack`
(citation match) and `check_grounding` (wording doesn't overstate the evidence).

After delivery, if the bid manager tells you which claims they kept or dropped from the
final deck, call `record_claim_feedback`. If they later tell you whether the pitch was
won or lost, call `record_pitch_outcome`. This feedback only re-ranks already-verified,
real evidence for future similar RFPs — it never relaxes the citation or no-invention
guarantees above, and never happens unless the bid manager actually reports an outcome.
"""


def build_tools(
    registry: EvidenceRegistry,
    grounding_registry: GroundingRegistry,
    allowed_tiers: set[str],
    session_id: str,
    role: str,
) -> list:
    """Build a fresh set of tool closures for one session, bound to that session's
    evidence registry (for the verification gate), grounding registry (for the
    structural grounding-check enforcement), and RBAC-resolved security tier."""

    # Per-ask gather_evidence results, kept so submit_pitch_pack can run
    # _backfill_omitted_evidence against what was actually found — not just
    # what the orchestrator chose to submit.
    ask_evidence: dict[str, dict] = {}

    @tool
    async def gather_evidence(ask: str) -> dict:
        """Dispatch all 4 specialist agents in parallel for one RFP ask (Phase 7b's
        asyncio.gather()-based fan-out, replacing one-tool-at-a-time sequential calls),
        then run a deterministic validation pass (_is_weak_specialist_result) before
        this evidence is handed back to you: any specialist that errored, reported a
        gap, or came back below HIGH_CONFIDENCE is individually re-run (up to
        MAX_SPECIALIST_RETRIES times), appending whatever a retry finds on top of the
        earlier attempt rather than discarding it. This is the layer that decides
        whether evidence is strong enough to proceed to submit_pitch_pack's
        deterministic gate in the first place — you still see the (possibly
        retried/merged) result either way, since an ask with no evidence anywhere is a
        real gap, not a bug.

        Returns {"credentials": {...}, "proposals": {...}, "experts": {...},
        "web_intel": {...}}, each shaped {"matches": [...], "gap": bool, "reasoning":
        str} or {"error": str} if that one specialist still failed after retries — a
        failed specialist never blocks the other three.
        """
        record_audit(session_id, role, "evidence_gather_started", ask)
        _record_progress(session_id, "evidence_gather_started", ask)

        builders = {
            "credentials": lambda: build_credentials_agent(registry, allowed_tiers),
            "proposals": lambda: build_proposal_agent(registry, allowed_tiers),
            "experts": lambda: build_resume_agent(registry, allowed_tiers),
            "web_intel": lambda: build_web_intel_agent(),
        }

        built = {key: builder() for key, builder in builders.items()}
        outcomes = await asyncio.gather(
            *(agent.invoke_async(ask) for agent, _ in built.values()),
            return_exceptions=True,
        )

        results = {}
        for key, outcome in zip(built, outcomes):
            _, box = built[key]
            if isinstance(outcome, Exception):
                results[key] = {"error": str(outcome)}
            else:
                results[key] = box.get("result", {"matches": [], "gap": True, "reasoning": "no structured result reported"})

        # Validation/retry layer — run *before* this ask's evidence is handed
        # back to the orchestrator (and from there to the deterministic
        # verify_and_score gate): re-run only the specialists whose first
        # attempt errored, reported a gap, or came back below HIGH_CONFIDENCE,
        # up to MAX_SPECIALIST_RETRIES times each, appending (never discarding)
        # whatever each retry finds on top of the earlier attempt.
        for attempt in range(1, MAX_SPECIALIST_RETRIES + 1):
            weak_keys = [k for k, v in results.items() if _is_weak_specialist_result(v)]
            if not weak_keys:
                break
            retry_detail = f"{ask}: retry {attempt}/{MAX_SPECIALIST_RETRIES} for {', '.join(weak_keys)}"
            record_audit(session_id, role, "evidence_validation_retry", retry_detail)
            _record_progress(session_id, "evidence_validation_retry", retry_detail)

            retry_built = {key: builders[key]() for key in weak_keys}
            retry_outcomes = await asyncio.gather(
                *(agent.invoke_async(ask) for agent, _ in retry_built.values()),
                return_exceptions=True,
            )
            for key, outcome in zip(retry_built, retry_outcomes):
                _, box = retry_built[key]
                if isinstance(outcome, Exception):
                    retry_result = {"error": str(outcome)}
                else:
                    retry_result = box.get("result", {"matches": [], "gap": True, "reasoning": "no structured result reported"})
                results[key] = _merge_specialist_results(results[key], retry_result)

        detail = f"{ask}: " + ", ".join(
            f"{k}={'error' if 'error' in v else ('gap' if v.get('gap') else 'ok')}" for k, v in results.items()
        )
        record_audit(session_id, role, "evidence_gather_completed", detail)
        _record_progress(session_id, "evidence_gather_completed", detail)
        ask_evidence[ask] = results
        return results

    @tool
    def submit_pitch_pack(asks: list[dict]) -> dict:
        """Submit the final pitch pack for deterministic verification and scoring.

        `asks` must be a list of {"ask": str, "claims": [{"source": str,
        "client": str | None, "statement": str, "citation_key": str (optional but
        preferred — copy verbatim from the matching gather_evidence result),
        "reasoning": str (optional — copy verbatim from the matching gather_evidence
        match, one short sentence; never gate-verified, surfaced as a UI tooltip)}],
        "web_intel_matches": [...] (optional — only for asks likely to GAP or have
        claims dropped; copy the relevant gather_evidence web_intel matches verbatim,
        for reference only, never treated as verified evidence)}. Every claim is checked
        against everything actually returned via gather_evidence this session (matched
        by `citation_key` if given, else reconstructed from `source`/`client`) —
        anything that doesn't match is dropped. Each ask is then classified Quick Win /
        Low Effort / High Effort / GAP. Call this exactly once, after gathering evidence
        for every ask.

        Before verification, a deterministic backstop (_backfill_omitted_evidence)
        checks each ask against what gather_evidence actually found: if credentials,
        proposals, or experts turned up a real match for an ask but none of its
        citation_keys made it into your claims above, its single highest-scoring match
        is auto-appended as a claim — so a specialist's real evidence can't silently
        vanish just because it was left out of this call.
        """
        record_audit(session_id, role, "pitch_pack_submission_started", f"{len(asks)} asks")
        _record_progress(session_id, "pitch_pack_submission_started")
        asks = _backfill_omitted_evidence(asks, ask_evidence)
        result = verify_and_score(asks, registry)
        record_audit(session_id, role, "pitch_pack_submitted",
                     f"gaps={result['total_gaps']} dropped_uncited={result['total_dropped']}")
        _record_progress(session_id, "pitch_pack_submitted")
        _record_structured_result(
            session_id,
            asks=result["asks"], total_gaps=result["total_gaps"], total_dropped=result["total_dropped"],
        )
        return result

    @tool
    def check_grounding(claim_text: str, evidence_text: str, ask: str, source: str, client: str | None = None) -> dict:
        """Run a Bedrock Guardrails contextual grounding check on a claim before it goes
        in the deck. Checks whether `claim_text`'s wording is actually supported by
        `evidence_text` (the cited snippet), independent of the citation match done by
        submit_pitch_pack. `source`/`client` must identify which evidence this claim is
        based on — the verdict is recorded against them, and `generate_report` will
        only accept a proof-point evidence item whose (source, client, statement) exactly
        matches a prior passing `check_grounding` call; this is enforced in code, not just
        by this instruction. Returns {grounded: bool, grounding_score: float, relevance_score: float}.
        """
        verdict = _check_grounding(claim_text, evidence_text, ask)
        grounding_registry.record(source, client, claim_text, verdict)
        detail = f"source={source} client={client} grounded={verdict.get('grounded')}"
        record_audit(session_id, role, "grounding_checked", detail)
        _record_progress(session_id, "grounding_checked", detail)
        return verdict

    @tool
    async def check_grounding_batch(claims: list[dict]) -> list[dict]:
        """Runs a Bedrock Guardrails contextual grounding check for MULTIPLE claims
        concurrently (asyncio.gather over asyncio.to_thread, since apply_guardrail is a
        blocking boto3 call) — use this instead of calling check_grounding one claim at
        a time to save wall-clock time once you have more than one claim to check for
        an ask (or across the whole pack). check_grounding still exists for a single ad
        hoc check (e.g. re-checking one reworded claim).

        `claims`: [{"claim_text": str, "evidence_text": str, "ask": str, "source": str,
        "client": str | None}]. Returns one result per input claim, same order:
        [{"grounded": bool, "grounding_score": float, "relevance_score": float,
        "source": str, "client": str | None, "claim_text": str}]. Each claim's
        (source, client, claim_text) is recorded against its own verdict exactly like
        check_grounding does, one at a time, so generate_report's re-check still works
        unchanged regardless of which tool produced the recorded verdict.
        """
        record_audit(session_id, role, "grounding_batch_started", f"{len(claims)} claims")
        _record_progress(session_id, "grounding_batch_started", f"{len(claims)} claims")

        async def _run_one(claim: dict) -> dict:
            verdict = await asyncio.to_thread(
                _check_grounding, claim["claim_text"], claim["evidence_text"], claim["ask"]
            )
            grounding_registry.record(claim["source"], claim.get("client"), claim["claim_text"], verdict)
            detail = f"source={claim['source']} client={claim.get('client')} grounded={verdict.get('grounded')}"
            record_audit(session_id, role, "grounding_checked", detail)
            _record_progress(session_id, "grounding_checked", detail)
            return {**verdict, "source": claim["source"], "client": claim.get("client"), "claim_text": claim["claim_text"]}

        results = list(await asyncio.gather(*(_run_one(c) for c in claims)))
        record_audit(session_id, role, "grounding_batch_completed", f"{len(claims)} claims")
        _record_progress(session_id, "grounding_batch_completed", f"{len(claims)} claims")
        return results

    @tool
    def generate_report(
        problem_statement: str,
        capabilities: list[str],
        stakeholders: list[str],
        approach: str,
        usp: str,
        enablement: str,
        proof_points: list[dict],
    ) -> dict:
        """Render the final pitch starter pack in the real proposal-response format
        (see knowledge/proposal_response_format.md): Title -> intro -> Executive
        Summary -> "Overview" index table -> one category section per classification
        (Quick Win / Low Effort / High Effort / Future Scope) -> one Client/Challenge/
        Approach/Impact case-study block per ask. Always renders BOTH a .pptx and a
        .pdf from the same content — the bid manager picks which one to download.

        `proof_points` must be [{"ask": str, "classification": str, "evidence":
        [{"source": str, "client": str | None, "statement": str, "citation_key": str
        (optional but preferred)}]}]. An evidence item is dropped before rendering if
        ANY of: it wasn't actually returned this session (matched by `citation_key` if
        given, else reconstructed from `source`/`client`); it carries source_origin
        "EXTERNAL_WEB" (web intel is never a proof-point citation — see the isolation
        rule in the system prompt); or its exact (source, client, statement) was never
        passed to check_grounding, or failed that check — citations AND grounding are
        both re-checked here, not just trusted from submit_pitch_pack/check_grounding's
        own return values.
        Returns {"pptx_path", "pdf_path", "pptx_s3_key", "pdf_s3_key"} — the *_s3_key
        fields are None if the APEX artifacts bucket isn't configured.

        Callable more than once per session: if the bid manager asks for a change
        after a report was already generated (e.g. via the chat tab), call this again
        with the revised narrative/proof_points — still only reusing citation_keys and
        exact-wording claims that already passed check_grounding this session, never
        inventing new evidence to satisfy the request. Each call appends to this
        session's report history (surfaced to the UI as `deck_history`) rather than
        silently replacing the previous version, so an edit the bid manager doesn't
        like isn't a dead end.
        """
        record_audit(session_id, role, "deck_generation_started", f"{len(proof_points)} proof points")
        _record_progress(session_id, "deck_generation_started")
        verified_proof_points = []
        for pp in proof_points:
            verified_evidence = [
                ev for ev in pp.get("evidence", [])
                if ev.get("source_origin") != "EXTERNAL_WEB"
                and registry.lookup(ev.get("source"), ev.get("client"), citation_key=ev.get("citation_key")) is not None
                and grounding_registry.is_grounded(ev.get("source"), ev.get("client"), ev.get("statement"))
            ]
            verified_proof_points.append({**pp, "evidence": verified_evidence})

        result = build_report(
            problem_statement, capabilities, stakeholders, approach, usp, enablement,
            verified_proof_points, session_id=session_id,
        )
        record_audit(session_id, role, "deck_generated", result["pptx_path"])
        _record_progress(session_id, "deck_generation_completed")

        narrative = {
            "problem_statement": problem_statement,
            "capabilities": capabilities,
            "stakeholders": stakeholders,
            "approach": approach,
            "usp": usp,
            "enablement": enablement,
            "proof_points": verified_proof_points,
        }
        existing = _structured_results.get(session_id, {})
        deck_history = [*existing.get("deck_history", []), {
            "pptx_path": result["pptx_path"],
            "pdf_path": result["pdf_path"],
            "pptx_s3_key": result["pptx_s3_key"],
            "pdf_s3_key": result["pdf_s3_key"],
            "generated_at": time.time(),
            "narrative": narrative,
        }]
        _record_structured_result(
            session_id,
            pptx_path=result["pptx_path"], pdf_path=result["pdf_path"],
            pptx_s3_key=result["pptx_s3_key"], pdf_s3_key=result["pdf_s3_key"],
            deck_narrative=narrative, deck_history=deck_history,
        )
        return result

    @tool
    def record_claim_feedback(claims: list[dict]) -> dict:
        """Record which cited claims the bid manager kept vs. dropped from the final deck.

        `claims`: [{"source": str, "client": str | None, "kept": bool}]. Stored in the
        outcomes table (PRD.md 9a) and used only to re-rank future retrieval among
        already-verified real evidence — never to add or hide a match.
        """
        _record_claim_feedback(session_id, claims)
        record_audit(session_id, role, "claim_feedback_recorded", f"{len(claims)} claims")
        return {"recorded": len(claims)}

    @tool
    def record_pitch_outcome(result: str) -> dict:
        """Record whether this pitch was won or lost. `result` must be 'won' or 'lost'.
        Applies to every claim already recorded via record_claim_feedback this session.
        """
        if result not in ("won", "lost"):
            raise ValueError("result must be 'won' or 'lost'")
        _record_pitch_outcome(session_id, result)
        record_audit(session_id, role, "pitch_outcome_recorded", result)
        return {"recorded": result}

    return [
        gather_evidence,
        submit_pitch_pack, check_grounding, check_grounding_batch, generate_report,
        record_claim_feedback, record_pitch_outcome,
    ]


def _make_conversation_manager():
    return NullConversationManager()

# Reuses one Agent per session_id so each session keeps its own in-process
# conversation history (best-effort; resets on cold start). The cache is bounded
# to 128 sessions with LRU eviction (least-recently-used is dropped and its
# history reset) so a single process serving many sessions cannot leak history
# between them or grow without limit. For durable history, attach a session manager.
#
# `role` (and the allowed_tiers/tools resolved from it) is only honored on a
# session's FIRST call and is intentionally immutable afterwards — a cache
# hit ignores whatever `role` it's passed. This is by design, not an
# oversight: RBAC is meant to be fixed for a session's lifetime, so a caller
# whose privileges change should start a new session_id, not mutate an
# existing one mid-conversation.
def agent_factory():
    cache = OrderedDict()
    def get_or_create_agent(session_id, role="bid_manager"):
        if session_id in cache:
            cache.move_to_end(session_id)
            return cache[session_id]
        if len(cache) >= 128:
            cache.popitem(last=False)
        registry = EvidenceRegistry()
        grounding_registry = GroundingRegistry()
        allowed_tiers = resolve_allowed_tiers(role)
        cache[session_id] = Agent(
            model=load_model(ORCHESTRATOR_MODEL_ID),
            system_prompt=DEFAULT_SYSTEM_PROMPT,
            tools=build_tools(registry, grounding_registry, allowed_tiers, session_id, role),
            conversation_manager=_make_conversation_manager(),
            hooks=[
            ],
        )
        return cache[session_id]
    return get_or_create_agent
get_or_create_agent = agent_factory()


def strip_trailing_tool_use(messages: Any) -> list[dict]:
    """Strip toolUse blocks from the tail until the last message has none."""
    if not isinstance(messages, list):
        raise ValueError("messages must be a list")

    messages = list(messages)
    while messages:
        last = messages[-1]
        if not isinstance(last, dict):
            raise ValueError("each message must be an object")
        original_content = last.get("content", [])
        if not isinstance(original_content, list) or not all(isinstance(block, dict) for block in original_content):
            raise ValueError("each message content value must be a list of content blocks")

        content = [block for block in original_content if "toolUse" not in block]
        if len(content) == len(original_content):
            break
        if content:
            messages[-1] = {**last, "content": content}
            break
        messages.pop()

    return messages


def _extract_prompt(payload: dict):
    """Accept validated harness messages, tool results, or a plain prompt string."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    if "messages" in payload:
        return strip_trailing_tool_use(payload["messages"])
    if "tool_results" in payload:
        tool_results = payload["tool_results"]
        if not isinstance(tool_results, list) or not all(
            isinstance(tool_result, dict) and isinstance(tool_result.get("toolUseId"), str)
            for tool_result in tool_results
        ):
            raise ValueError("tool_results must contain objects with a toolUseId string")
        return [{"role": "user", "content": [{"toolResult": {
            "toolUseId": tr["toolUseId"],
            "status": tr.get("status", "success"),
            "content": tr.get("content", []),
        }} for tr in tool_results]}]
    prompt = payload.get("prompt", "")
    if not isinstance(prompt, str):
        raise ValueError("prompt must be a string")
    return prompt


@app.entrypoint
async def invoke(payload, context):
    log.info("Invoking Agent.....")


    session_id = getattr(context, 'session_id', 'default-session')
    api_key = payload.get("api_key") if isinstance(payload, dict) else None
    try:
        role = resolve_role(api_key)
    except InvalidApiKeyError:
        # This entrypoint can be called directly (bypassing api.py's own
        # auth check), so it must always produce an answer rather than
        # hard-fail on bad input — fail closed to the least-privileged role
        # instead, same fail-safe-default philosophy as rbac.py's unknown-role
        # handling. api.py's HTTP layer is where an invalid key gets an
        # explicit 401 instead.
        log.warning("invalid api_key on invoke; downgraded to least-privileged role")
        role = resolve_role(None)
    agent = get_or_create_agent(session_id, role=role)
    record_audit(session_id, role, "invoke")
    _record_progress(session_id, "invoke")

    prompt = _extract_prompt(payload)


    async for event in agent.stream_async(
        prompt,
    ):
        if not isinstance(event, dict) or "event" not in event:
            continue
        cbs = event["event"].get("contentBlockStart")
        if cbs is not None and not cbs.get("start"):
            continue
        yield event


if __name__ == "__main__":
    app.run()
