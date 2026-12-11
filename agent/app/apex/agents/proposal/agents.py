"""Proposal Strategy Agent — searches the real Bedrock Knowledge Base for
past proposal responses matching one RFP ask at a time."""
import os

from strands import Agent, tool

from model.load import load_model
from retrieval import search_proposals
from agents.common import report_findings_tool

_PROMPT_PATH = os.path.join(os.path.dirname(__file__), "prompt.md")
with open(_PROMPT_PATH) as f:
    SYSTEM_PROMPT = f.read()

# Same pattern/complexity as the Credentials agent — pass-through KB score,
# high call volume -> cheapest/fastest model.
MODEL_ID = "global.anthropic.claude-haiku-5-5"


def build_proposal_agent(registry, allowed_tiers: set[str]):
    box: dict = {}

    @tool
    def query_proposals(query: str, top_k: int = 5) -> list[dict]:
        """Search past proposal responses (real Bedrock Knowledge Base) for
        evidence matching an RFP ask. Returns matches with `source` (an s3://
        URI), `client`, `title`, `sector`, `snippet`, and `score` (0-100 KB
        relevance). Returns [] when nothing clears the relevance bar.
        """
        results = search_proposals(query, top_k=top_k, allowed_tiers=allowed_tiers)
        registry.record(results)
        return results

    agent = Agent(
        model=load_model(MODEL_ID),
        system_prompt=SYSTEM_PROMPT,
        tools=[query_proposals, report_findings_tool(box)],
    )
    return agent, box
