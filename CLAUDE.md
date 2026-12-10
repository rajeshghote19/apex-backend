# APEX — Agent Instructions

This file guides Claude Code (or any agent) working in this repo. It builds on the workshop-level guidance in `../CLAUDE.md` (AgentCore allowed services, `aws-agents` skill routing, `$WORKSHOP_URL` app exposure) — read that first if it hasn't been loaded. This file adds project-specific rules.

## What this project is

**APEX (Agentic Pitch & Evidence eXtractor)** turns an unseen RFP into a sourced "pitch starter pack": extracted client ask, matched case studies/credentials, suggested experts, a story outline, and evidence links — every factual claim traceable to an approved source, with explicit gap-reporting when no evidence exists. Full spec lives in:

- [docs/PRD.md](./docs/PRD.md) — problem, use case, must-haves, success criteria
- [docs/architecture.md](./docs/architecture.md) — component diagram, data stores, skill mapping
- [docs/flow.md](./docs/flow.md) — end-to-end sequence and edge cases
- [docs/plan.md](./docs/plan.md) — phased build plan (current phase lives here — check before starting work)

Read the relevant doc before implementing anything in that area — don't re-derive scope from memory.

## Repo layout

- `agent/agentcore/` — AgentCore CLI project (runtime name `APEX`, CDK infra).
- `agent/app/apex/` — the Python agent (`main.py` entrypoint), plus `api.py` (FastAPI wrapper for the UI).
- `agent/data/` — real source docs synced from `s3://rfp-db-nxt/` (gitignored, not committed).
- `docs/` — PRD, architecture, flow, plan.
- `scripts/` — one-off ops scripts (e.g. `load_experts.py`).
- This is the **backend** repo only — the UI lives in a separate sibling repo (`apex-ui`), scaffold-only for now, calling this repo's `api.py`.

## Non-negotiable constraints (do not relax these while building)

- **Never invent** results, case studies, credentials, or expert experience. If the knowledge library has no match, say so explicitly (and optionally pivot to a clearly-labeled future-scope angle) — never fabricate a citation.
- **Every factual claim needs a source.** The Verification & Scoring Gate (architecture.md §2) must stay deterministic code, not an LLM call, so this guarantee doesn't depend on prompting.
- **RBAC is pre-retrieval, not post-filter.** Restricted documents must never reach a specialist agent's query in the first place.
- The feedback/memory loop (PRD.md §9a) only re-ranks among already-cited, real evidence — it must never be used to relax the above guarantees.

## Data

Real source library lives in S3 at `s3://rfp-db-nxt/` (see plan.md "Source Data" section for prefixes/counts) — synced locally to `agent/data/`, gitignored, not committed. `s3://rfp-db-nxt/Testing RFPs/` has 5 real test RFPs for end-to-end testing.

Generated artifacts (decks, logs) go to a **separate** bucket, `s3://apex-artifacts-<account-id>/` — never write generated output back into `rfp-db-nxt`, which is read-only source data.

## Data layer

- **RDS Postgres** (`apex-db`) is primary for `experts`, `audit_log`, `outcomes` — a documented, intentional deviation from the workshop's default SQLite/DuckDB (architecture.md §3), since this is treated as a production-oriented design. Connection details live in `agent/agentcore/.env.local` (gitignored).
- `agent/app/apex/db.py` centralizes the connection and falls back to local SQLite when `APEX_DB=sqlite` (e.g. no reachable RDS instance during offline dev) — same schema, same function signatures either way. Don't bypass `db.py` with a direct `sqlite3`/`psycopg2` call elsewhere.
- Retrieval (`retrieval.py`) uses a real Bedrock Knowledge Base (`apex-kb`, Titan V2 embeddings, OpenSearch Serverless). The KB's native metadata `filter` is broken for custom fields in this environment (AWS-side bug — see docs/plan.md Phase 7/7.1); RBAC/doc_type filtering is enforced as an in-process post-filter immediately after an unfiltered Retrieve call, before any result leaves the module, which is what still satisfies this file's "RBAC is pre-retrieval, not post-filter" rule.

## Workflow

- **Commit after each feature/increment completes**, not just at the end of a session — each working phase-step should be its own commit with a message describing the capability added, not just "wip".
- Follow `docs/plan.md`'s phases in order. Update `docs/plan.md` itself when scope changes, so it stays the source of truth for "what's next."
- Use the `aws-agents` skill routing table in architecture.md §4 before building each component.
- RDS and the S3 artifacts bucket are real, billable AWS resources already provisioned for this project (see docs/plan.md Phase 5/6 for identifiers) — don't tear them down without checking with the user first, and don't provision duplicates.
