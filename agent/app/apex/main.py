from typing import Any
from collections import OrderedDict
from strands import Agent, tool
import asyncio
from strands.agent.conversation_manager.null_conversation_manager import NullConversationManager
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from model.load import load_model
from retrieval import search_case_studies, search_proposals
from db import query_experts as _query_experts
from web_search import web_search_client_intel as _web_search_client_intel
from gate import EvidenceRegistry, verify_and_score
from deck import build_deck
from guardrails import check_grounding as _check_grounding
from audit import record_audit
from outcomes import record_claim_feedback as _record_claim_feedback
from outcomes import record_pitch_outcome as _record_pitch_outcome

app = BedrockAgentCoreApp()
log = app.logger

DEFAULT_SYSTEM_PROMPT = """
You are APEX (Agentic Pitch & Evidence eXtractor), the Orchestrator for Dentsu bid managers.

Given an unseen RFP, your job is:
1. Extract the client's ask: goals, scope, and evaluation criteria.
2. For each distinct ask, search for matching evidence:
   - `query_case_studies` for past case studies/credentials.
   - `query_proposals` for past proposal responses.
   - `query_experts` for SMEs with matching skills/experience.
   - `web_search_client_intel` for external market/industry context (only when useful
     to strengthen positioning, not for case-study evidence itself).
3. When you've gathered evidence for every ask, call `submit_pitch_pack` exactly once
   with the full list of asks and the claims you want to make for each, citing the
   `source` (and `client`, if applicable) returned by whichever tool produced that
   evidence. `submit_pitch_pack` runs a deterministic verification gate: any claim whose
   (source, client) doesn't match something a tool actually returned this session is
   dropped before you see the final pack, and each ask is classified Quick Win / Low
   Effort / High Effort / GAP based on the verified evidence.
4. For each verified claim you plan to put in the deck, call `check_grounding` with the
   claim's wording, the evidence snippet it's based on, and the ask — this is a second,
   independent check (Bedrock Guardrails contextual grounding) that your phrasing doesn't
   say more than the evidence actually supports. If `grounded` is false, reword the claim
   to match the evidence more closely, or drop it.
5. Call `generate_pptx_deck` exactly once with the full pitch narrative (problem_statement,
   capabilities, stakeholders, approach, usp, enablement) and `proof_points` — one entry
   per ask, each with its classification and its verified, grounding-checked evidence as
   {source, client, statement}. For GAP asks, pass an empty evidence list rather than
   inventing one; say so explicitly in your final answer too.
6. Present the final pitch-starter summary to the user, including the deck's file path.

Never invent case studies, clients, experts, or results. Every factual claim about prior
work must trace to a tool result from this session — enforced by `submit_pitch_pack`
(citation match) and `check_grounding` (wording doesn't overstate the evidence).

After delivery, if the bid manager tells you which claims they kept or dropped from the
final deck, call `record_claim_feedback`. If they later tell you whether the pitch was
won or lost, call `record_pitch_outcome`. This feedback only re-ranks already-verified,
real evidence for future similar RFPs — it never relaxes the citation or no-invention
guarantees above, and never happens unless the bid manager actually reports an outcome.
"""


_INLINE_FUNCTION_NAMES = set()

# RBAC pre-retrieval gate (architecture.md): resolves per-role sector access BEFORE any
# retrieval call runs, not as a post-filter. The real case-study/proposal library has no
# restricted-sector metadata today (no .metadata.json sidecars exist in S3), so every
# known role currently resolves to full access (None = no restriction) — but the check
# happens here, structurally, ready to restrict the moment real permission metadata exists.
ROLE_ALLOWED_SECTORS: dict[str, set[str] | None] = {
    "bid_manager": None,
}


def resolve_allowed_sectors(role: str) -> set[str] | None:
    return ROLE_ALLOWED_SECTORS.get(role, None)


def build_tools(registry: EvidenceRegistry, allowed_sectors: set[str] | None, session_id: str, role: str) -> list:
    """Build a fresh set of tool closures for one session, bound to that session's
    evidence registry (for the verification gate) and RBAC-resolved sector scope."""

    @tool
    def query_case_studies(query: str, top_k: int = 5) -> list[dict]:
        """Search the approved case-study/credentials library for evidence matching an RFP ask.

        Returns a list of matches, each with `source` (document filename), `client`,
        `title`, `sector`, `snippet`, and `score`. Returns an empty list if nothing in
        the library clears the relevance threshold — report that as a gap, don't guess.
        """
        results = search_case_studies(query, top_k=top_k, sectors=allowed_sectors)
        registry.record(results)
        return results

    @tool
    def query_proposals(query: str, top_k: int = 5) -> list[dict]:
        """Search past proposal responses for evidence matching an RFP ask.

        Returns a list of matches, each with `source`, `client`, `title`, `sector`,
        `snippet`, and `score`. Empty list means nothing cleared the relevance bar.
        """
        results = search_proposals(query, top_k=top_k, sectors=allowed_sectors)
        registry.record(results)
        return results

    @tool
    def query_experts(query: str, top_k: int = 5) -> list[dict]:
        """Search employee resumes for SMEs matching an RFP's required skills/experience.

        Returns a list of matches, each with `source`, `name`, `role`, `matched_keywords`,
        and `skills_snippet`. Empty list means no resume matched any query keyword.
        """
        results = _query_experts(query, top_k=top_k)
        registry.record(results)
        return results

    @tool
    def web_search_client_intel(query: str, top_k: int = 5) -> list[dict]:
        """Run a single on-demand web search for external market/industry context
        (stats, trends) to strengthen positioning. Not a source of case-study evidence.

        Returns a list of {url, title, snippet}. Empty list on no results or network error.
        """
        return _web_search_client_intel(query, top_k=top_k)

    @tool
    def submit_pitch_pack(asks: list[dict]) -> dict:
        """Submit the final pitch pack for deterministic verification and scoring.

        `asks` must be a list of {"ask": str, "claims": [{"source": str,
        "client": str | None, "statement": str}]}. Every claim's (source, client) is
        checked against everything actually returned by query_case_studies/
        query_proposals/query_experts this session — anything that doesn't match is
        dropped. Each ask is then classified Quick Win / Low Effort / High Effort / GAP.
        Call this exactly once, after gathering evidence for every ask.
        """
        result = verify_and_score(asks, registry)
        record_audit(session_id, role, "pitch_pack_submitted",
                     f"gaps={result['total_gaps']} dropped_uncited={result['total_dropped']}")
        return result

    @tool
    def check_grounding(claim_text: str, evidence_text: str, ask: str) -> dict:
        """Run a Bedrock Guardrails contextual grounding check on a claim before it goes
        in the deck. Checks whether `claim_text`'s wording is actually supported by
        `evidence_text` (the cited snippet), independent of the citation match done by
        submit_pitch_pack. Returns {grounded: bool, grounding_score: float, relevance_score: float}.
        """
        return _check_grounding(claim_text, evidence_text, ask)

    @tool
    def generate_pptx_deck(
        problem_statement: str,
        capabilities: list[str],
        stakeholders: list[str],
        approach: str,
        usp: str,
        enablement: str,
        proof_points: list[dict],
    ) -> dict:
        """Render the final pitch deck (.pptx) matching the standard pitch outline:
        Problem Statement -> Capabilities -> Stakeholders -> Our Approach -> USP ->
        Enablement -> Where We've Done It (one slide per ask, from `proof_points`).

        `proof_points` must be [{"ask": str, "classification": str, "evidence":
        [{"source": str, "client": str | None, "statement": str}]}]. Any evidence item
        whose (source, client) wasn't actually returned by a tool this session is
        silently dropped before rendering — citations are re-checked here too, not
        just trusted from submit_pitch_pack. Returns {"deck_path": str, "deck_s3_key":
        str | None} — deck_s3_key is None if the APEX artifacts bucket isn't configured.
        """
        verified_proof_points = []
        for pp in proof_points:
            verified_evidence = [
                ev for ev in pp.get("evidence", [])
                if registry.lookup(ev.get("source"), ev.get("client")) is not None
            ]
            verified_proof_points.append({**pp, "evidence": verified_evidence})

        result = build_deck(
            problem_statement, capabilities, stakeholders, approach, usp, enablement,
            verified_proof_points, session_id=session_id,
        )
        record_audit(session_id, role, "deck_generated", result["local_path"])
        return {"deck_path": result["local_path"], "deck_s3_key": result["s3_key"]}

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
        query_case_studies, query_proposals, query_experts, web_search_client_intel,
        submit_pitch_pack, check_grounding, generate_pptx_deck,
        record_claim_feedback, record_pitch_outcome,
    ]


def _make_conversation_manager():
    return NullConversationManager()

# Reuses one Agent per session_id so each session keeps its own in-process
# conversation history (best-effort; resets on cold start). The cache is bounded
# to 128 sessions with LRU eviction (least-recently-used is dropped and its
# history reset) so a single process serving many sessions cannot leak history
# between them or grow without limit. For durable history, attach a session manager.
def agent_factory():
    cache = OrderedDict()
    def get_or_create_agent(session_id, role="bid_manager"):
        if session_id in cache:
            cache.move_to_end(session_id)
            return cache[session_id]
        if len(cache) >= 128:
            cache.popitem(last=False)
        registry = EvidenceRegistry()
        allowed_sectors = resolve_allowed_sectors(role)
        cache[session_id] = Agent(
            model=load_model(),
            system_prompt=DEFAULT_SYSTEM_PROMPT,
            tools=build_tools(registry, allowed_sectors, session_id, role),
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


def _has_inline_function_call(messages) -> bool:
    """Return True if messages contains an assistant toolUse for an inline function tool."""
    if not _INLINE_FUNCTION_NAMES or not isinstance(messages, list):
        return False
    for msg in messages:
        if msg.get("role") == "assistant":
            for block in msg.get("content", []):
                if isinstance(block, dict) and block.get("toolUse", {}).get("name") in _INLINE_FUNCTION_NAMES:
                    return True
    return False


def _is_inline_function_call(event: dict) -> bool:
    """Check if a contentBlockStart event is for an inline function tool."""
    if not _INLINE_FUNCTION_NAMES:
        return False
    cbs = event.get("contentBlockStart", {})
    start = cbs.get("start", {})
    tool_use = start.get("toolUse") if isinstance(start, dict) else None
    return tool_use is not None and tool_use.get("name") in _INLINE_FUNCTION_NAMES



@app.entrypoint
async def invoke(payload, context):
    log.info("Invoking Agent.....")


    session_id = getattr(context, 'session_id', 'default-session')
    role = payload.get("role", "bid_manager") if isinstance(payload, dict) else "bid_manager"
    agent = get_or_create_agent(session_id, role=role)
    record_audit(session_id, role, "invoke")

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
