# Build Plan: Proposal Headstart — The Pitch Starter Pack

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

## Phase 0 — Docs (this session, done)
- [PRD.md](./PRD.md) — problem, use case, capabilities, must-haves, deliverables, data sources.
- [architecture.md](./architecture.md) — full component diagram and mapping to `aws-agents` skills.
- [flow.md](./flow.md) — end-to-end sequence and explicit edge-case handling.
- `plan.md` (this file).

## Phase 1 — MVP (done)
Goal: prove the core retrieval + citation loop on real data, end to end, without the full fan-out.

- Scaffolded `ProposalHeadstart/` with `agentcore create --framework Strands --model-provider Bedrock --build CodeZip --memory none` (CLI v0.31.1, found at `~/.nvm/versions/node/v22.23.5/bin/agentcore` — not on PATH by default).
- Built **one** agent: the Orchestrator (RFP analysis via system prompt) + a `query_case_studies` tool standing in for the Credentials & Case Study Agent.
- **Implementation decision:** retrieval uses Titan V2 embeddings (`amazon.titan-embed-text-v2:0`) + in-process cosine search (`app/ProposalHeadstart/retrieval.py`) over all 261 real case-study `.docx` files (synced to a local, gitignored `data/` dir), instead of standing up a full Bedrock Knowledge Base + OpenSearch Serverless. Each doc's own Client/Case-study/Function table is used as ground truth to split multi-case-study docs into 463 individually-citable chunks. Same embedding model and same real source data as architecture.md specifies — this is a scope-reduction for speed, not a change in data or guarantees. Swapping in a real Bedrock KB later means changing `retrieval.py` only; the tool's call signature (`query_case_studies(query, top_k) -> [{source, client, title, sector, snippet, score}]`) stays the same.
- Verified end to end against `s3://rfp-db-nxt/Testing RFPs/Request-for-Proposal-1.docx` (a real CRM/email-delivery RFP): the agent extracted 8 evaluation areas, ran 13 `query_case_studies` searches, cited every case study by source filename + client (e.g. "Credential-23.docx, client: a Leading IT Solutions and Services Provider"), and explicitly called out gaps ("No matching case study found for...") instead of inventing matches.
- No scoring gate, no pptx yet — plain-text cited summary, per scope.

## Phase 2 — Core capabilities (done)
Goal: complete the multi-agent fan-out and add the no-hallucination guarantee structurally.

- Added Proposal Strategy Agent (`query_proposals`) — same Titan V2 + cosine search pattern as Credentials, over all 41 real proposals (192 chunks).
- Added Resume & SME Agent (`query_experts`) — SQL keyword matching over all 30 real resumes in SQLite (`experts_db.py`), per architecture.md section 3's staging note (RDS Postgres is a later swap, not a Phase 2 blocker).
- Added Client & Market Web Agent (`web_search_client_intel`) — live DuckDuckGo lite search (POST to `lite.duckduckgo.com/lite/`), no API key needed.
- Built the **Deterministic Verification & Scoring Gate** (`gate.py`) — plain Python, not an LLM call. The Orchestrator submits all its claims via a new `submit_pitch_pack` tool; the gate checks every claim's `(source, client)` against an `EvidenceRegistry` of everything actually returned by a tool this session, drops anything that doesn't match, and classifies each RFP ask as Quick Win / Low Effort / High Effort / GAP from the surviving evidence.
- Added the RBAC pre-retrieval gate (`resolve_allowed_sectors` in `main.py`) — sector filtering happens inside the search call itself, before results return. Currently permissive for every role, since the real library has no restricted-sector metadata yet (no `.metadata.json` sidecars exist in S3) — the hook is structurally in place for when that metadata is added.
- Multi-agent orchestration is a single Strands Agent with 5 tools (4 specialists + the gate) rather than 4 separate agent processes — simpler to run/debug for the MVP and still gives the full fan-out behavior; true separate AgentCore Runtime agents per specialist is a Phase 3+ option if needed.
- Verified end to end against `Request-for-Proposal-1.docx`: 6 asks extracted, 23 tool calls across all four specialists, final pack scored 2 Quick Win / 4 Low Effort / 0 Gaps from verified evidence only.

## Phase 3 — Output & polish (done)
Goal: turn verified evidence into the actual pitch deck deliverable.

- Deck & Narrative Synthesizer (`deck.py`): structured args matching the pitch outline (problem statement, capabilities, stakeholders, approach, USP, enablement, proof points), rendered straight to `.pptx` with `python-pptx` in-process — a stand-in for the AgentCore Code Interpreter execution environment (same library, same output; swapping the execution environment later doesn't change the deck structure).
- `generate_pptx_deck` tool re-validates every proof point's citation against the session's evidence registry before rendering — defense in depth beyond `submit_pitch_pack`.
- Bedrock Guardrails contextual grounding check (`guardrails.py`): created a real dedicated Guardrail (`ProposalHeadstartGroundingGuardrail`, id in `agentcore/.env.local`, gitignored) with a contextual grounding policy. `check_grounding` is a second, independent check — confirms a claim's wording doesn't overstate what the cited evidence snippet says, separate from the citation-match check in `gate.py`.
- Observability: OTel traces come from the AgentCore Runtime scaffold automatically (no extra wiring needed); `audit.py` adds a SQLite `audit_log` (invoke / pitch_pack_submitted / deck_generated events per session+role) as the architecture's RDS-staged audit trail.
- End-to-end test against `Request-for-Proposal-1.docx`: 15 retrieval calls, `submit_pitch_pack` (0 gaps, 0 dropped claims), 9 `check_grounding` calls, then a real 13-slide `.pptx` with every proof point cited.

## Phase 4 — Stretch (done)
- **Feedback / memory loop** (`outcomes.py`): bid managers mark kept/dropped claims and record win/loss outcomes via `record_claim_feedback`/`record_pitch_outcome`; stored in a SQLite `outcomes` table (RDS-staged like `experts_db.py`/`audit.py`). `retrieval.py`'s `KnowledgeCorpus.search` applies the resulting boost/penalty to cosine scores before ranking — re-ranks only among chunks cosine search already found relevant, never adds or hides a match. Verified directly: marking a case study kept+won moved it to the top of a repeat search; marking another dropped correctly lowered its score without a later "won" signal masking that penalty (a bug the first test caught and a follow-up fix corrected — a dropped claim shouldn't be credited for a win it wasn't part of).
- Not yet done (true stretch, beyond this session): scalability roadmap (concurrency limits, KB re-indexing cadence), multi-tenant RBAC, sector/geography capability indexing surfaced in a UI, deeper external market-research integration beyond a single on-demand search pass.

## What's still a stand-in, not the real thing
Documented here so nothing is mistaken for production-ready:
- Retrieval uses Titan V2 embeddings + in-process cosine search, not a real Bedrock Knowledge Base + OpenSearch Serverless.
- Resume/expert matching and the audit log use local SQLite, not RDS Postgres (architecture.md section 3 anticipated this staging).
- `web_search_client_intel` scrapes DuckDuckGo's lite HTML endpoint directly — fine for a workshop MVP, but a production build should use a stable search API (Tavily, Bing, etc.) with an SLA.
- Deck generation runs `python-pptx` in-process, not via AgentCore Code Interpreter.
- RBAC pre-retrieval filtering is structurally wired (`resolve_allowed_sectors`) but currently permissive for every role — the real library has no restricted-sector metadata yet.
- No frontend UI yet — everything is tested by invoking the agent's `main.py` entrypoint directly in-process; no `agentcore deploy` has been run.

## When something breaks
Per the workshop's standing guidance: invoke `aws-agents:agents-debug` first for any error, wrong answer, or tool failure, rather than guessing. Use `aws-agents:agents-deploy` specifically for CDK/IAM/deploy failures once past local dev.
