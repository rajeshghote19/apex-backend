# Proposal Headstart — Agent Instructions

This file guides Claude Code (or any agent) working in this repo. It builds on the workshop-level guidance in `../CLAUDE.md` (AgentCore allowed services, `aws-agents` skill routing, `$WORKSHOP_URL` app exposure) — read that first if it hasn't been loaded. This file adds project-specific rules.

## What this project is

An AI assistant that turns an unseen RFP into a sourced "pitch starter pack": extracted client ask, matched case studies/credentials, suggested experts, a story outline, and evidence links — every factual claim traceable to an approved source, with explicit gap-reporting when no evidence exists. Full spec lives in:

- [PRD.md](./PRD.md) — problem, use case, must-haves, success criteria
- [architecture.md](./architecture.md) — component diagram, data stores, skill mapping
- [flow.md](./flow.md) — end-to-end sequence and edge cases
- [plan.md](./plan.md) — phased build plan (current phase lives here — check before starting work)

Read the relevant doc before implementing anything in that area — don't re-derive scope from memory.

## Non-negotiable constraints (do not relax these while building)

- **Never invent** results, case studies, credentials, or expert experience. If the knowledge library has no match, say so explicitly (and optionally pivot to a clearly-labeled future-scope angle) — never fabricate a citation.
- **Every factual claim needs a source.** The Verification & Scoring Gate (architecture.md §2) must stay deterministic code, not an LLM call, so this guarantee doesn't depend on prompting.
- **RBAC is pre-retrieval, not post-filter.** Restricted documents must never reach a specialist agent's query in the first place.
- The feedback/memory loop (PRD.md §9a) only re-ranks among already-cited, real evidence — it must never be used to relax the above guarantees.

## Data

Real source library lives in S3 at `s3://rfp-db-nxt/` (see plan.md "Source Data" section for prefixes/counts). This is real data, not synthetic — treat it as such when designing ingestion and don't commit it into this git repo (see `.gitignore`). `s3://rfp-db-nxt/Testing RFPs/` must have a real test RFP uploaded before any end-to-end test can run — check it's there before claiming a test passed.

## Workflow

- **Commit after each feature/increment completes**, not just at the end of a session — each working phase-step (e.g., "Credentials agent returns cited matches", "Verification Gate drops uncited claims") should be its own commit with a message describing the capability added, not just "wip".
- Follow `plan.md`'s phases in order (Phase 1 MVP → Phase 2 core capabilities → Phase 3 output/polish → Phase 4 stretch). Update `plan.md` itself when scope changes, so it stays the source of truth for "what's next."
- Architecture deliberately uses **Amazon RDS Postgres**, not the workshop's default SQLite/DuckDB — this is a documented, intentional deviation (architecture.md §3). Don't "fix" it back to SQLite without checking with the user first.
- Use the `aws-agents` skill routing table in architecture.md §4 before building each component — it maps every architecture piece to the matching skill (`agents-get-started`, `agents-build`, `agents-connect`, `agents-harden`, `agents-optimize`, `agents-debug`).
