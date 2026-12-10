"""Shared helper for every specialist agent's structured-output tool."""
from strands import tool

from gate import make_citation_key


def report_findings_tool(box: dict):
    @tool
    def report_findings(matches: list[dict], gap: bool, reasoning: str) -> dict:
        """Call this exactly once, after searching, to report this agent's
        structured findings for the ask it was given.

        `matches`: list of {"source": str, "client": str | None, "score":
        float (0-100), "reasoning": str} — `reasoning` explains, in a sentence,
        why this specific match is relevant and what it demonstrates. `gap` is
        true if nothing relevant was found (an empty `matches` list is not
        enough on its own — always set `gap` explicitly). `reasoning` here is
        your overall one-sentence summary of this search.
        """
        # Computed here, in code, not by the LLM — every match gets a
        # citation_key the orchestrator can copy verbatim into its later
        # claims/evidence instead of having to correctly reconstruct
        # client-vs-name semantics itself (the resume specialist's matches
        # use `client` to carry the candidate's name; this derives the same
        # join key make_citation_key always uses, regardless of which field
        # a given specialist happens to populate).
        enriched = [
            {**m, "citation_key": make_citation_key(m.get("source"), m.get("client"), m.get("name"))}
            for m in matches
        ]
        box["result"] = {"matches": enriched, "gap": gap, "reasoning": reasoning}
        return {"recorded": True}

    return report_findings
