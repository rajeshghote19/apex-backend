"""Shared helper for every specialist agent's structured-output tool."""
from strands import tool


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
        box["result"] = {"matches": matches, "gap": gap, "reasoning": reasoning}
        return {"recorded": True}

    return report_findings
