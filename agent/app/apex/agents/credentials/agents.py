"""Credentials & Case Study Agent — searches the real Bedrock Knowledge Base
for approved case-study evidence matching one RFP ask at a time."""
import os

from strands import Agent, tool

from model.load import load_model
from retrieval import search_case_studies
from agents.common import report_findings_tool

_PROMPT_PATH = os.path.join(os.path.dirname(__file__), "prompt.md")
with open(_PROMPT_PATH) as f:
    SYSTEM_PROMPT = f.read()

# `score` is the KB's raw vector-similarity score passed through verbatim —
# this agent only writes a one-sentence relevance justification, called once
# per ask (+ retries), the highest call volume in the system. Low reasoning
# depth + high volume -> cheapest/fastest model.
MODEL_ID = "global.anthropic.claude-haiku-5-5"


def build_credentials_agent(registry, allowed_tiers: set[str]):
    box: dict = {}

    @tool
    def query_case_studies(query: str, top_k: int = 5) -> list[dict]:
        """Search the approved case-study/credentials library (real Bedrock
        Knowledge Base) for evidence matching an RFP ask. Returns matches with
        `source` (an s3:// URI), `client`, `title`, `sector`, `snippet`, and
        `score` (0-100 KB relevance). Returns [] when nothing clears the
        relevance bar — report that as a gap, don't guess.
        """
        results = search_case_studies(query, top_k=top_k, allowed_tiers=allowed_tiers)
        registry.record(results)
        return results

    agent = Agent(
        model=load_model(MODEL_ID),
        system_prompt=SYSTEM_PROMPT,
        tools=[query_case_studies, report_findings_tool(box)],
    )
    return agent, box
