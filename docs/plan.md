# Build Plan: APEX (Agentic Pitch & Evidence eXtractor)

This is the phased plan for turning [PRD.md](./PRD.md), [architecture.md](./architecture.md), and [flow.md](./flow.md) into a working system. **Today's session produced docs only** — no code or infra yet. Phases 1+ are for future build sessions.

## Source Data (S3)

The real case-study/proposal/resume library lives in **`s3://rfp-db-nxt/`**:

| Prefix | Contents | Count |
|---|---|---|
| `s3://rfp-db-nxt/CaseStudy/` | Case studies / credentials (`Credential-*.docx`) | 261 files |
| `s3://rfp-db-nxt/Proposal Responses/` | Past proposal responses (`ProposalResponse-*.docx`) | 41 files (corrected from this plan's original guess of `Proposal_Headstart/`) |
| `s3://rfp-db-nxt/Resumes/` | Employee resumes | 30 files |
| `s3://rfp-db-nxt/Testing RFPs/` | Held-out RFPs for testing the end-to-end flow | 5 files (`Request-for-Proposal-1..5.docx`) — uploaded after this plan was first written |

Phase 1 has been tested end to end against `Request-for-Proposal-1.docx` (a real CRM/email-delivery RFP) — see Phase 1 below.

Generated artifacts (decks, logs) go to a separate bucket, **`s3://apex-artifacts-751867116789/`** (us-west-2, public access blocked) — see Phase 5. `rfp-db-nxt` stays read-only source data.

Structured data (`experts`, `audit_log`, `outcomes`) lives in RDS Postgres instance **`apex-db`** (`db.t3.micro`, us-west-2, security-group-restricted) — see Phase 6.

## Phase 0 — Docs (this session, done)
- [PRD.md](./PRD.md) — problem, use case, capabilities, must-haves, deliverables, data sources.
- [architecture.md](./architecture.md) — full component diagram and mapping to `aws-agents` skills.
- [flow.md](./flow.md) — end-to-end sequence and explicit edge-case handling.
- `plan.md` (this file).

## Phase 1 — MVP (done)
Goal: prove the core retrieval + citation loop on real data, end to end, without the full fan-out.

- Scaffolded the AgentCore project (now `agent/agentcore/` + `agent/app/apex/`, renamed APEX during the Phase 5/6 restructuring below) with `agentcore create --framework Strands --model-provider Bedrock --build CodeZip --memory none` (CLI v0.31.1, found at `~/.nvm/versions/node/v22.23.5/bin/agentcore` — not on PATH by default).
- Built **one** agent: the Orchestrator (RFP analysis via system prompt) + a `query_case_studies` tool standing in for the Credentials & Case Study Agent.
- **Implementation decision:** retrieval uses Titan V2 embeddings (`amazon.titan-embed-text-v2:0`) + in-process cosine search (`agent/app/apex/retrieval.py`) over all 261 real case-study `.docx` files (synced to a local, gitignored `agent/data/` dir), instead of standing up a full Bedrock Knowledge Base + OpenSearch Serverless. Each doc's own Client/Case-study/Function table is used as ground truth to split multi-case-study docs into 463 individually-citable chunks. Same embedding model and same real source data as architecture.md specifies — this is a scope-reduction for speed, not a change in data or guarantees. Swapping in a real Bedrock KB later means changing `retrieval.py` only; the tool's call signature (`query_case_studies(query, top_k) -> [{source, client, title, sector, snippet, score}]`) stays the same.
- Verified end to end against `s3://rfp-db-nxt/Testing RFPs/Request-for-Proposal-1.docx` (a real CRM/email-delivery RFP): the agent extracted 8 evaluation areas, ran 13 `query_case_studies` searches, cited every case study by source filename + client (e.g. "Credential-23.docx, client: a Leading IT Solutions and Services Provider"), and explicitly called out gaps ("No matching case study found for...") instead of inventing matches.
- No scoring gate, no pptx yet — plain-text cited summary, per scope.

## Phase 2 — Core capabilities (done)
Goal: complete the multi-agent fan-out and add the no-hallucination guarantee structurally.

- Added Proposal Strategy Agent (`query_proposals`) — same Titan V2 + cosine search pattern as Credentials, over all 41 real proposals (192 chunks).
- Added Resume & SME Agent (`query_experts`) — SQL keyword matching over all 30 real resumes, originally in SQLite (`experts_db.py`) per architecture.md section 3's staging note, migrated to RDS Postgres in Phase 6 below (now `db.py`).
- Added Client & Market Web Agent (`web_search_client_intel`) — live DuckDuckGo lite search (POST to `lite.duckduckgo.com/lite/`), no API key needed.
- Built the **Deterministic Verification & Scoring Gate** (`gate.py`) — plain Python, not an LLM call. The Orchestrator submits all its claims via a new `submit_pitch_pack` tool; the gate checks every claim's `(source, client)` against an `EvidenceRegistry` of everything actually returned by a tool this session, drops anything that doesn't match, and classifies each RFP ask as Quick Win / Low Effort / High Effort / GAP from the surviving evidence.
- Added the RBAC pre-retrieval gate (`resolve_allowed_sectors` in `main.py`) — sector filtering happens inside the search call itself, before results return. Currently permissive for every role, since the real library has no restricted-sector metadata yet (no `.metadata.json` sidecars exist in S3) — the hook is structurally in place for when that metadata is added.
- Multi-agent orchestration is a single Strands Agent with 5 tools (4 specialists + the gate) rather than 4 separate agent processes — simpler to run/debug for the MVP and still gives the full fan-out behavior; true separate AgentCore Runtime agents per specialist is a Phase 3+ option if needed.
- Verified end to end against `Request-for-Proposal-1.docx`: 6 asks extracted, 23 tool calls across all four specialists, final pack scored 2 Quick Win / 4 Low Effort / 0 Gaps from verified evidence only.

## Phase 3 — Output & polish (done)
Goal: turn verified evidence into the actual pitch deck deliverable.

- Deck & Narrative Synthesizer (`deck.py`): structured args matching the pitch outline (problem statement, capabilities, stakeholders, approach, USP, enablement, proof points), rendered straight to `.pptx` with `python-pptx` in-process — a stand-in for the AgentCore Code Interpreter execution environment (same library, same output; swapping the execution environment later doesn't change the deck structure).
- `generate_pptx_deck` tool re-validates every proof point's citation against the session's evidence registry before rendering — defense in depth beyond `submit_pitch_pack`.
- Bedrock Guardrails contextual grounding check (`guardrails.py`): created a real dedicated Guardrail (id in `agent/agentcore/.env.local` as `APEX_GUARDRAIL_ID`, gitignored; later renamed `ApexGroundingGuardrail` during the Phase 5/6 restructuring) with a contextual grounding policy. `check_grounding` is a second, independent check — confirms a claim's wording doesn't overstate what the cited evidence snippet says, separate from the citation-match check in `gate.py`.
- Observability: OTel traces come from the AgentCore Runtime scaffold automatically (no extra wiring needed); `audit.py` adds an `audit_log` table (invoke / pitch_pack_submitted / deck_generated events per session+role), originally SQLite, migrated to RDS Postgres in Phase 6 below.
- End-to-end test against `Request-for-Proposal-1.docx`: 15 retrieval calls, `submit_pitch_pack` (0 gaps, 0 dropped claims), 9 `check_grounding` calls, then a real 13-slide `.pptx` with every proof point cited.

## Phase 4 — Stretch (done)
- **Feedback / memory loop** (`outcomes.py`): bid managers mark kept/dropped claims and record win/loss outcomes via `record_claim_feedback`/`record_pitch_outcome`; stored in an `outcomes` table, originally SQLite, migrated to RDS Postgres in Phase 6. `retrieval.py`'s `KnowledgeCorpus.search` applies the resulting boost/penalty to cosine scores before ranking — re-ranks only among chunks cosine search already found relevant, never adds or hides a match. Verified directly: marking a case study kept+won moved it to the top of a repeat search; marking another dropped correctly lowered its score without a later "won" signal masking that penalty (a bug the first test caught and a follow-up fix corrected — a dropped claim shouldn't be credited for a win it wasn't part of).
- Not yet done (true stretch, beyond this session): scalability roadmap (concurrency limits, KB re-indexing cadence), multi-tenant RBAC, sector/geography capability indexing surfaced in a UI, deeper external market-research integration beyond a single on-demand search pass.

## Phase 5 — Rename to APEX, repo split, API + S3 artifacts (done)

Goal: turn the single-repo MVP into a cleaner two-repo shape with a UI-facing API and durable artifact storage, and rebrand to **APEX (Agentic Pitch & Evidence eXtractor)**.

- **Rename:** AgentCore project/runtime renamed `ProposalHeadstart` → `APEX`; Python package `app/ProposalHeadstart/` → `agent/app/apex/`; env vars `PROPOSAL_HEADSTART_GUARDRAIL_*` → `APEX_GUARDRAIL_*`; deck/system-prompt titles updated; every doc title updated.
- **Repo split:** this repo (`apex-backend`) keeps the full prior git history (cloned, then restructured in new commits — `docs/` for PRD/architecture/flow/plan, `agent/` for the AgentCore project and Python app, `scripts/` for ops scripts). A sibling repo, `apex-ui`, was created fresh (`git init`, no shared history) as a **scaffold only** — folders and a README describing what it will call, no working UI code yet.
- **Cleanup:** removed unused scaffold cruft confirmed unreferenced by `main.py` — `mcp_client/` (example MCP client pointed at a public demo endpoint), `model/mantle_compat.py` (OpenAI-compat workaround, not applicable to our Bedrock model), `skills/` (unused `AgentSkills` fetcher), `AGENTS.md`, and two duplicate boilerplate `README.md` files (folded into one root `README.md`). Stale test-run artifacts (`data/index/*.sqlite`, `data/index/*.json`, `data/output/*.pptx`) were not copied into the new repo — only the real synced source `.docx` libraries were.
- **API layer (`agent/app/apex/api.py`, new):** a thin FastAPI wrapper around `main.invoke` — `main.py` itself didn't change. Endpoints:
  - `POST /pitch-packs` `{rfp_text, role}` → `{session_id}` (runs the agent, returns once finished — synchronous for this MVP, streaming is a later improvement).
  - `GET /pitch-packs/{session_id}` → cached summary/status.
  - `GET /pitch-packs/{session_id}/deck` → presigned S3 URL for the generated `.pptx`.
  - `GET /pitch-packs/{session_id}/logs` → audit log rows for that session, read from Postgres.
  - `POST /pitch-packs/{session_id}/feedback` → wraps `record_claim_feedback`/`record_pitch_outcome`.
  - Run locally: `uvicorn api:app --host 127.0.0.1 --port 8080` (exposed at `$WORKSHOP_URL/app/8080/` per the workshop's standing pattern).
- **S3 artifacts bucket:** `s3://apex-artifacts-<account-id>/` (separate from the read-only source bucket `s3://rfp-db-nxt/`), region `us-west-2`, public access blocked. Layout: `/decks/<session_id>/pitch-pack-<timestamp>.pptx`, `/logs/<session_id>/audit.jsonl`. `deck.py`'s `build_deck` now uploads the generated deck and returns `{local_path, s3_key}`; `audit.py`'s `record_audit` appends each event to the session's `audit.jsonl` in the same bucket, in addition to the Postgres row — a missing/unreachable bucket never blocks the agent's actual work (upload failures are swallowed, not raised).

## Phase 6 — RDS Postgres migration (done)

Goal: replace the SQLite stand-ins with the RDS Postgres instance architecture.md always intended (section 3), per explicit instruction to do this now rather than defer it further.

- **Provisioned:** `apex-db`, a `db.t3.micro` RDS Postgres instance, single-AZ, 20GB, in the default VPC (`vpc-254a4c5d`), security group `apex-db-sg` restricted to the workshop sandbox's own public IP on port 5432 only. Master credentials generated and stored only in `agent/agentcore/.env.local` (gitignored) as `APEX_DB_HOST`/`APEX_DB_PORT`/`APEX_DB_NAME`/`APEX_DB_USER`/`APEX_DB_PASSWORD` — never committed.
- **Schema:** `experts`, `audit_log`, `outcomes` — same shape as the former SQLite tables, created idempotently by `db.py`'s `init_schema()`.
- **Code changes:** new `agent/app/apex/db.py` centralizes the connection (`psycopg2`) and schema; `experts_db.py` was renamed to `db.py` and now exposes `query_experts`/`load_experts` against it; `audit.py` and `outcomes.py` were rewritten to use `db.get_connection()` instead of `sqlite3.connect()` directly, with Postgres-vs-SQLite placeholder/SQL differences (`%s` vs `?`, `SERIAL`/`BOOLEAN` vs `INTEGER`/`INTEGER`) abstracted behind `db.PLACEHOLDER`. None of `main.py`'s function calls into these modules changed.
- **Local-dev fallback:** `APEX_DB=sqlite` switches every module back to the old local SQLite path (`agent/data/index/apex.sqlite`) for offline work or before the RDS instance is reachable — `APEX_DB=postgres` is the default now that it's provisioned.
- `scripts/load_experts.py` (re)loads the `experts` table from `agent/data/resumes/*.docx` — replaces the old `experts_db.py build` CLI entry.
- **Cost note:** `apex-db` is a running, billable AWS resource (`db.t3.micro`) — it is **not** torn down automatically; stopping/deleting it is a separate, deliberate action the user should take when the project is done needing it.

## What's still a stand-in, not the real thing
Documented here so nothing is mistaken for production-ready:
- Retrieval uses Titan V2 embeddings + in-process cosine search, not a real Bedrock Knowledge Base + OpenSearch Serverless.
- `web_search_client_intel` scrapes DuckDuckGo's lite HTML endpoint directly — fine for a workshop MVP, but a production build should use a stable search API (Tavily, Bing, etc.) with an SLA.
- Deck generation runs `python-pptx` in-process, not via AgentCore Code Interpreter.
- RBAC pre-retrieval filtering is structurally wired (`resolve_allowed_sectors`) but currently permissive for every role — the real library has no restricted-sector metadata yet.
- The API (`api.py`) runs the agent synchronously per request and keeps session status in an in-memory dict — fine for a demo, not for concurrent production traffic; no `agentcore deploy` has been run yet, so there's no deployed Runtime URL either.
- `apex-ui` is a scaffold only — folders and a README, no working frontend code yet.

## When something breaks
Per the workshop's standing guidance: invoke `aws-agents:agents-debug` first for any error, wrong answer, or tool failure, rather than guessing. Use `aws-agents:agents-deploy` specifically for CDK/IAM/deploy failures once past local dev.
