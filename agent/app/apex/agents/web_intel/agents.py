"""Client & Market Web Intelligence Agent — external web search via the
AgentCore Gateway, for narrative context only. Its tool deliberately never
calls `registry.record()`: external web results must never be citable as
internal case-study/proposal/resume evidence (see main.py's
`generate_pptx_deck` isolation check for the second layer of this guarantee)."""
import os

from strands import Agent, tool

from model.load import load_model
from web_search import web_search_client_intel_async as _web_search_client_intel_async
from agents.common import report_findings_tool

_PROMPT_PATH = os.path.join(os.path.dirname(__file__), "prompt.md")
with open(_PROMPT_PATH) as f:
    SYSTEM_PROMPT = f.read()

# Pure narrative summarization, score hardcoded 0, never cited as evidence —
# lowest stakes in the system, keep it cheap.
MODEL_ID = "global.anthropic.claude-haiku-5-5"


def build_web_intel_agent():
    box: dict = {}

    @tool
    async def web_search_client_intel(query: str, top_k: int = 5) -> list[dict]:
        """Run a single on-demand web search for external market/industry
        context. Results are tagged source_origin="EXTERNAL_WEB" and are for
        problem_statement/usp/enablement narrative context ONLY — they are
        never evidence for a proof-point citation (deliberately not
        cite-able: this tool never registers results in the session's
        citation registry). Returns [] on no results or a network error.
        """
        return await _web_search_client_intel_async(query, top_k=top_k)

    agent = Agent(
        model=load_model(MODEL_ID),
        system_prompt=SYSTEM_PROMPT,
        tools=[web_search_client_intel, report_findings_tool(box)],
    )
    return agent, box
