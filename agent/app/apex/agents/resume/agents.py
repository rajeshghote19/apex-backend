"""Resume & SME Matching Agent — ranks employee resumes via deterministic SQL
array-intersection, then blends an LLM fit judgment on top."""
import os

from strands import Agent, tool

from model.load import load_model
from db import query_experts_sql as _query_experts_sql
from agents.common import report_findings_tool

_PROMPT_PATH = os.path.join(os.path.dirname(__file__), "prompt.md")
with open(_PROMPT_PATH) as f:
    SYSTEM_PROMPT = f.read()


def build_resume_agent(registry):
    box: dict = {}

    @tool
    def query_experts_sql(query: str, top_k: int = 5) -> list[dict]:
        """Search employee resumes via deterministic SQL array-intersection
        against a controlled skills/certifications vocabulary. Returns matches
        with `source`, `name`, `role`, `sql_match_count`, `matched_skills`,
        `matched_certifications`. Returns [] when no vocabulary term in the
        query matches any resume.
        """
        results = _query_experts_sql(query, top_k=top_k)
        registry.record(results)
        return results

    agent = Agent(
        model=load_model(),
        system_prompt=SYSTEM_PROMPT,
        tools=[query_experts_sql, report_findings_tool(box)],
    )
    return agent, box
