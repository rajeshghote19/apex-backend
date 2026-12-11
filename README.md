# APEX (Agentic Pitch & Evidence eXtractor)

APEX turns an unseen RFP into a sourced "pitch starter pack": the extracted client ask, matched case studies and credentials, suggested experts, a story outline, and evidence links — with every factual claim traceable to an approved source, and explicit gap-reporting when no evidence exists. Built for Dentsu bid managers, who otherwise have to search a large, scattered org for relevant past work by hand.

This is the **backend** repo: the Bedrock AgentCore agent, its API, and its data layer. The UI lives in a separate sibling repo, [`apex-ui`](../apex-ui) (currently a scaffold only).

## Architecture at a glance

An Orchestrator agent extracts the RFP's ask, fans out to four specialist tools (case studies, past proposals, expert resumes, external market search), runs every proposed claim through a deterministic Verification & Scoring Gate (plain Python, not an LLM call — this is what makes "never invent evidence" a structural guarantee), checks the wording of each surviving claim against its evidence with Bedrock Guardrails, then renders a real proposal-response-formatted report as both `.pptx` and `.pdf`. Full detail: [docs/architecture.md](docs/architecture.md), [docs/flow.md](docs/flow.md), [docs/PRD.md](docs/PRD.md), and the phased build history in [docs/plan.md](docs/plan.md).

```
apex-backend/
├── docs/              PRD, architecture, flow, build plan
├── agent/
│   ├── agentcore/     AgentCore CLI project (runtime name "APEX") + CDK infra
│   ├── app/apex/      the agent itself: main.py, retrieval.py, db.py, deck.py, api.py, ...
│   │   └── agents/    the 4 specialist agents, one subpackage each (builder + prompt.md)
│   └── data/          real source .docx library synced from S3 (gitignored)
├── scripts/           one-off ops scripts (e.g. load_experts.py)
└── CLAUDE.md          agent-facing project instructions
```

## Prerequisites

- AWS credentials with Bedrock access (model invocation + Guardrails) in `us-west-2`.
- `uv` for Python dependency management, `node`/`agentcore` CLI (v0.9.0+) if you want to run `agentcore dev`/`deploy`.
- Two provisioned AWS resources this project depends on (see [docs/plan.md](docs/plan.md) Phases 5–6 for exact identifiers):
  - An RDS Postgres instance (`apex-db`) for `experts`/`audit_log`/`outcomes`.
  - An S3 bucket (`apex-artifacts-<account-id>`) for generated decks and logs — separate from the read-only source bucket `s3://rfp-db-nxt/`.
- A Bedrock Guardrail with a contextual grounding policy (id configured via `APEX_GUARDRAIL_ID`).

All of the above are read from `agent/agentcore/.env.local` (gitignored — never commit real credentials there).

## Setup

```bash
cd agent/app/apex
uv sync
```

Required env vars (set in `agent/agentcore/.env.local`, or export directly):

| Var | Purpose |
|---|---|
| `APEX_GUARDRAIL_ID`, `APEX_GUARDRAIL_VERSION` | Bedrock Guardrails contextual grounding check |
| `APEX_DB` | `postgres` (default) or `sqlite` for local-only dev without RDS reachable |
| `APEX_DB_HOST`, `APEX_DB_PORT`, `APEX_DB_NAME`, `APEX_DB_USER`, `APEX_DB_PASSWORD` | RDS Postgres connection (ignored if `APEX_DB=sqlite`); the deployed Runtime instead resolves the password from `APEX_DB_PASSWORD_SECRET_ARN` (Secrets Manager) |
| `APEX_ARTIFACTS_BUCKET` | S3 bucket for generated decks/logs; omit to skip S3 upload (local-only) |
| `APEX_KB_ID` | Bedrock Knowledge Base ID (`scripts/provision_kb.py` prints it) |

Load the real source data (needed before the agent can find anything):

```bash
aws s3 sync "s3://rfp-db-nxt/CaseStudy/" agent/data/case-studies/
aws s3 sync "s3://rfp-db-nxt/Proposal Responses/" agent/data/proposals/
aws s3 sync "s3://rfp-db-nxt/Resumes/" agent/data/resumes/
aws s3 sync "s3://rfp-db-nxt/Testing RFPs/" agent/data/test-rfps/
```

Provision the Bedrock Knowledge Base (one-time; prints `APEX_KB_ID` etc. for `.env.local`), then ingest the source library and load the experts table:

```bash
uv run python scripts/provision_kb.py
uv run python scripts/build_kb_source.py
cd agent/app/apex
uv run python ../../../scripts/load_experts.py
```

## Running locally

```bash
cd agent/app/apex
uv run agentcore dev --port 8090        # the agent itself, AgentCore Runtime protocol
# or, for the UI-facing REST API:
uv run uvicorn api:app --host 127.0.0.1 --port 8080
```

See [docs/plan.md](docs/plan.md) Phase 5 for the full `api.py` endpoint list (`POST /pitch-packs`, `GET /pitch-packs/{id}`, `GET /pitch-packs/{id}/deck`, `GET /pitch-packs/{id}/logs`, `POST /pitch-packs/{id}/feedback`).

## Testing

There's no automated test suite yet — verification so far has been running a real, previously-unseen RFP from `agent/data/test-rfps/` end to end and checking the output:

```bash
cd agent/app/apex
uv run python -c "
import asyncio
from docx import Document
import main

async def run():
    doc = Document('../../data/test-rfps/Request-for-Proposal-1.docx')
    rfp_text = '\n'.join(p.text for p in doc.paragraphs if p.text.strip())
    payload = {'prompt': rfp_text, 'role': 'bid_manager'}
    ctx = type('Ctx', (), {'session_id': 'manual-test-1'})()
    async for event in main.invoke(payload, ctx):
        delta = event.get('event', {}).get('contentBlockDelta', {}).get('delta', {})
        if 'text' in delta:
            print(delta['text'], end='')

asyncio.run(run())
"
```

The expected shape of a correct run: the agent extracts several distinct asks, calls `query_case_studies`/`query_proposals`/`query_experts`/`web_search_client_intel` per ask, calls `submit_pitch_pack` exactly once (verified claims only, gaps called out explicitly), `check_grounding` on each surviving claim, then `generate_report` exactly once — producing a real `.pptx` and `.pdf`, in the proposal-response format (`agent/app/apex/knowledge/proposal_response_format.md`), with every claim cited.

## Known stand-ins (not yet production-grade)

See [docs/plan.md](docs/plan.md)'s "What's still a stand-in" section — in short: Bedrock Knowledge Base's native metadata `filter` doesn't work in this environment, so RBAC/doc_type filtering happens as an in-process post-filter instead of inside the KB query itself (functionally equivalent, not the literal mechanism); deck generation runs `python-pptx` in-process rather than via AgentCore Code Interpreter; the API keeps session state in memory rather than a durable queue; `apex-ui` has no working frontend yet — fine for a demo, not for concurrent production traffic.

## Release history

See [RELEASE.md](RELEASE.md).
