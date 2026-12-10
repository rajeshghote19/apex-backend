"""Deterministic Verification & Scoring Gate (architecture.md section 2).

Plain Python, deliberately not an LLM call — this is what makes "never invent
results" a structural guarantee rather than a prompting hope. The agent's
tools (retrieval.py, db.py, web_search.py) populate an evidence
registry of everything actually returned during this session; this module
checks every claim submitted by the Orchestrator against that registry before
it's allowed into the final pitch pack.
"""

QUICK_WIN_THRESHOLD = 2  # verified claims with score >= HIGH_CONFIDENCE
LOW_EFFORT_THRESHOLD = 1
HIGH_CONFIDENCE = 50  # 0-100 scale (Phase 7a: KB relevance score * 100), not the old 0-1 cosine scale


def make_citation_key(source: str | None, client: str | None = None, name: str | None = None) -> str:
    """Canonical join key for 'this piece of evidence' — the one place this
    join logic lives, so EvidenceRegistry and the orchestrator's own claims
    can never drift on how `client` vs. a resume's `name` gets reconciled.
    (Some specialists' matches have no real `client` concept — e.g. resume
    matches use `name` — `client` wins if both happen to be present.)"""
    return f"{source}::{client or name or ''}"


class EvidenceRegistry:
    """Tracks every piece of evidence actually returned by a tool this
    session, keyed by make_citation_key(...)."""

    def __init__(self):
        self._entries = {}  # citation_key -> evidence dict

    def record(self, results: list[dict]):
        for r in results:
            key = make_citation_key(r.get("source"), r.get("client"), r.get("name"))
            self._entries[key] = {**r, "citation_key": key}

    def lookup(self, source: str | None = None, client: str | None = None, citation_key: str | None = None):
        """Look up by an explicit `citation_key` (preferred — the orchestrator
        should copy this verbatim from what gather_evidence returned) or,
        failing that, by reconstructing the key from `source`/`client`."""
        key = citation_key or make_citation_key(source, client)
        return self._entries.get(key)


class GroundingRegistry:
    """Tracks every grounding verdict actually computed this session (via
    guardrails.check_grounding), keyed by (source, client, claim_text).

    This exists so generate_pptx_deck (main.py) can structurally refuse to
    render a claim that was never grounding-checked, or that was checked and
    failed, instead of only trusting the system prompt's instruction to call
    check_grounding first — the same "don't just trust the LLM followed the
    prompt" principle EvidenceRegistry already applies to citations. Plain
    dict lookups, no LLM call — stays deterministic like the rest of this
    module.
    """

    def __init__(self):
        self._verdicts = {}  # (source, client, claim_text) -> verdict dict

    def record(self, source: str, client: str | None, claim_text: str, verdict: dict):
        self._verdicts[(source, client, claim_text)] = verdict

    def is_grounded(self, source: str, client: str | None, claim_text: str) -> bool:
        verdict = self._verdicts.get((source, client, claim_text))
        return bool(verdict) and verdict.get("grounded") is True


def verify_and_score(asks: list[dict], registry: EvidenceRegistry) -> dict:
    """asks: [{"ask": str, "claims": [{"source": str, "client": str|None,
    "statement": str, "citation_key": str (optional)}]}]

    For each ask, drops any claim that wasn't actually returned by a tool
    this session (matched by `citation_key` if the claim supplies one,
    else reconstructed from `source`/`client`), flags the ask as a gap if
    nothing survives, and computes a Quick Win / Low Effort / High Effort
    classification from the surviving evidence's tool-reported relevance score.
    """
    verified_asks = []
    for item in asks:
        ask = item["ask"]
        verified_claims = []
        dropped = []
        for claim in item.get("claims", []):
            evidence = registry.lookup(
                claim.get("source"), claim.get("client"), citation_key=claim.get("citation_key"),
            )
            if evidence is None:
                dropped.append(claim)
                continue
            # `reasoning` is the orchestrator's own carried-through wording (same
            # trust level as `statement`), surfaced as a UI hover tooltip — never
            # gate-verified, unlike `score`/`source` which come from `evidence`.
            verified_claims.append({**claim, "score": evidence.get("score"), "reasoning": claim.get("reasoning")})

        if not verified_claims:
            classification = "GAP — no verified evidence; route to future-scope/market-research"
        else:
            strong = [c for c in verified_claims if (c.get("score") or 0) >= HIGH_CONFIDENCE]
            if len(strong) >= QUICK_WIN_THRESHOLD:
                classification = "Quick Win"
            elif len(verified_claims) >= LOW_EFFORT_THRESHOLD:
                classification = "Low Effort"
            else:
                classification = "High Effort"

        verified_asks.append({
            "ask": ask,
            "verified_claims": verified_claims,
            "dropped_uncited_claims": dropped,
            "classification": classification,
            # Carried through verbatim from the orchestrator's input, never
            # gate-verified — external search results (source_origin
            # "EXTERNAL_WEB") offered as reference precedent for a gap/dropped
            # ask, never counted as cited evidence or deck proof points.
            "web_intel_matches": item.get("web_intel_matches", []),
        })

    return {
        "asks": verified_asks,
        "total_gaps": sum(1 for a in verified_asks if a["classification"].startswith("GAP")),
        "total_dropped": sum(len(a["dropped_uncited_claims"]) for a in verified_asks),
    }
