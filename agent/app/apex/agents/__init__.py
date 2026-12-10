"""The four specialist worker agents (Phase 7b): Credentials & Case Study,
Proposal Strategy, Resume & SME Matching, Client & Market Web Intelligence —
each in its own subpackage with its system prompt in `prompt.md` alongside
its builder code.

Built fresh per (session_id, ask) in `main.py`'s `gather_evidence` tool —
stateless beyond the shared `EvidenceRegistry` — and dispatched concurrently
via `asyncio.gather()`, matching the target architecture's "Orchestrator
dispatches 4 agents in parallel" design.
"""
from agents.credentials import build_credentials_agent
from agents.proposal import build_proposal_agent
from agents.resume import build_resume_agent
from agents.web_intel import build_web_intel_agent

__all__ = [
    "build_credentials_agent",
    "build_proposal_agent",
    "build_resume_agent",
    "build_web_intel_agent",
]
