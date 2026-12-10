# Release History

## v0.2.0

Closes the remaining gaps between the Phase 1-6 build and the full target architecture, and gets the Runtime actually deployed and working end to end on AWS (not just invoked locally).

- **Real Bedrock Knowledge Base** (`apex-kb`, OpenSearch Serverless, Titan V2 embeddings, hierarchical chunking) replaces the Titan+cosine stand-in — all 302 real source docs ingested. Confirmed, reproducible AWS-side bug in the KB's native custom-metadata `filter` (works for reserved fields, broken for custom ones, independent of index/engine config); RBAC is enforced as an in-process post-filter instead, with the same "never leaves the module" guarantee.
- **True parallel multi-agent dispatch**: four separate Strands agents (Credentials & Case Study, Proposal Strategy, Resume & SME Matching, Client & Market Web Intelligence), dispatched via `asyncio.gather()` from a new `gather_evidence` orchestrator tool — replaces the earlier single-sequential-agent design. Each specialist now lives in its own `agents/<name>/` subpackage with its system prompt as a standalone `prompt.md`.
- **Two-tier RBAC** (`standard_associate` / `executive_cleared`) restricting 11 real, anonymized "sensitive" client descriptor values — not invented names, not sector-based.
- **Structured SQL skill-matching**: resumes parsed against a real, closed skills/certifications vocabulary into Postgres array columns; `query_experts_sql` does deterministic array-overlap matching, blended with one LLM fit-judgment call per candidate.
- **Gateway-exposed web search**: external market/industry search now runs through a real AgentCore Gateway (AWS's managed `web-search` connector, AWS_IAM-authed) instead of a direct scrape; every result is tagged `source_origin: "EXTERNAL_WEB"`, with an explicit (not just incidental) isolation check in deck generation.
- **First real deployment**: the APEX Runtime and `apex-web-gateway` are live on AWS, in `VPC` network mode so the Runtime can reach `apex-db` (RDS Postgres) — the VPC's internet access for Bedrock/S3/Secrets Manager/Gateway comes from interface VPC endpoints rather than a NAT gateway. Verified via `agentcore invoke` against the deployed Runtime, not just local invocation.

### Known limitations

See [docs/plan.md](docs/plan.md)'s "What's still a stand-in" section: the KB's native metadata filter workaround, deck generation still in-process (not AgentCore Code Interpreter), the API's in-memory session state, `apex-ui` still a scaffold, and an intentionally-empty `industries` vocabulary (no industry signal in the real resume data).

## v0.1.0

First tagged release — a working, end-to-end APEX pipeline against the real Dentsu case-study/proposal/resume library, restructured into a two-repo, API-fronted, Postgres-backed shape.

### Core pipeline (Phases 1–4)

- **Orchestrator + Credentials & Case Study Agent** — RFP analysis, retrieval over all 261 real case studies (Titan V2 embeddings + cosine search, 463 individually-citable chunks).
- **Full specialist fan-out** — Proposal Strategy Agent (41 proposals), Resume & SME Agent (30 resumes), Client & Market Web Agent (live search).
- **Deterministic Verification & Scoring Gate** — plain Python, not an LLM call; drops any claim not actually returned by a tool this session; classifies every RFP ask Quick Win / Low Effort / High Effort / GAP.
- **RBAC pre-retrieval hook** — sector filtering happens inside the search call itself, structurally ready for restricted-sector metadata once it exists.
- **Deck & Narrative Synthesizer** — renders a real multi-slide `.pptx` matching the standard pitch outline (Problem Statement → Capabilities → Stakeholders → Our Approach → USP → Enablement → Where We've Done It).
- **Bedrock Guardrails grounding check** — a second, independent check that a claim's wording doesn't overstate its cited evidence.
- **Feedback / memory loop** — bid managers mark kept/dropped claims and win/loss outcomes; re-ranks future retrieval among already-verified evidence only, never adds or hides a match.

Verified end to end against a real, previously-unseen RFP (`Request-for-Proposal-1.docx`): asks extracted, specialists queried, pitch pack verified and scored, claims grounding-checked, a real cited `.pptx` produced.

### This release: rename + restructure (Phases 5–6)

- Rebranded the project **APEX (Agentic Pitch & Evidence eXtractor)** throughout — AgentCore project/runtime name, package path, env vars, deck/system-prompt text, all docs.
- Split into two repos: this one (`apex-backend`, keeps full prior git history) and `apex-ui` (fresh repo, scaffold only — no UI code yet).
- Cleaned up unused scaffold cruft (`mcp_client/`, `model/mantle_compat.py`, `skills/`, duplicate `README.md`s/`AGENTS.md`) and stale test-run artifacts.
- Added `api.py` — a FastAPI wrapper giving the (future) UI a stable REST contract instead of requiring it to speak AgentCore Runtime's native protocol.
- Added a dedicated S3 artifacts bucket (`apex-artifacts-<account-id>`) for generated decks and audit logs, separate from the read-only source bucket.
- Migrated `experts`, `audit_log`, and `outcomes` from local SQLite to a real provisioned RDS Postgres instance (`apex-db`), with a `APEX_DB=sqlite` fallback kept for offline/local-only dev.

### Known limitations

See [docs/plan.md](docs/plan.md)'s "What's still a stand-in" section: retrieval isn't a managed Bedrock Knowledge Base yet, web search isn't a paid/SLA'd API, deck generation isn't via AgentCore Code Interpreter, the API holds session state in memory rather than a durable queue, and `apex-ui` has no working frontend yet. No `agentcore deploy` has been run — everything so far has been tested by invoking the agent in-process.
