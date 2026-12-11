# Release History

## v0.4.0

Switches the final deliverable from a generic pitch-outline `.pptx` to the real proposal-response format found in the knowledge bank, and adds a `.pdf` download alongside it.

- **Real format, not the generic outline**: `deck.py`'s renderer now follows `knowledge/proposal_response_format.md` — a structural spec derived from all 41 real files in `s3://rfp-db-nxt/Proposal Responses/` (Title → intro → Executive Summary → "Overview" index table → one category section per classification → one Client/Challenge/Approach/Impact case-study block per ask) — instead of PRD.md's original Problem Statement → Capabilities → ... → Proof Points outline. Best-effort mapping onto today's evidence shape (no per-ask Challenge/Approach/Impact breakdown, no `Function`/sector tag) is documented in `deck.py`'s module docstring.
- **Two formats, one generation**: `generate_report` (renamed from `generate_pptx_deck`) renders both a `.pptx` and a `.pdf` from the same verified content on every call — `GET /pitch-packs/{id}/deck?format=pptx|pdf` serves whichever the bid manager picks; `apex-ui`'s Deliverables panel now shows two separate download buttons. PDF rendering uses `reportlab` (new dependency), kept as a direct document build rather than a LibreOffice/headless-converter dependency.
- Artifacts moved from `s3://apex-artifacts-<account-id>/decks/<session_id>/...` to `.../reports/<session_id>/...` to hold both formats per session.
- Added `agent/app/apex/knowledge/` — the format spec above plus a style-reference `.docx` skeleton (`proposal_response_template.docx`) with the real Word styles applied, so this structure doesn't need re-deriving from the 41-file library again.

## v0.3.0

Closes 12 findings from a full security/reliability/performance code review, and gets `apex-ui` actually wired to and verified against the live backend end to end (not just mock fixtures).

- **Auth + IDOR fix**: replaces the self-asserted RBAC `role` field with a server-side API-key allowlist (`auth.py`, `APEX_API_KEYS`); session-scoped GET routes now 404 on an ownership mismatch instead of returning any caller's session.
- **Guardrails fail-closed**: `check_grounding` now defaults to `grounded = False` and logs an error if Bedrock Guardrails' response has no `GROUNDING` filter assessment, instead of silently reporting success.
- **Structural grounding enforcement**: a new `GroundingRegistry` (mirroring the existing `EvidenceRegistry` pattern) makes `generate_pptx_deck` refuse any claim that was never passed to `check_grounding`, or that failed it — enforced in code, not just by system-prompt instruction.
- **`citation_key`**: a single deterministic join key computed once in `gate.py`, removing the fragile convention where the resume specialist's matches overload `client` to mean "candidate name."
- Fixed an N+1 full-table-scan in retrieval re-ranking, a write-race in audit-log S3 writes, a silently-swallowed exception in the Gateway web-search fallback, and removed dead code and hardcoded region/Guardrail-ID fallbacks.
- **`apex-ui` wired to the live backend**: `api.py`'s `GET /pitch-packs/{id}` now returns the real structured `verify_and_score()`/deck output (previously discarded — only the raw streamed text summary reached the UI); `POST /pitch-packs` is now asynchronous (returns immediately, runs the agent as a background task polled via `GET .../{id}`) because a real run regularly exceeds this workshop's CloudFront proxy's connection-hold timeout; that background task runs in a dedicated thread so boto3/Postgres's blocking calls don't starve the event loop handling the UI's polling requests. Added CORS and `Cache-Control: no-store` on every response (a GET with no cache header was getting cached at the CloudFront edge, serving the first "pending" poll result forever).
- Verified live end to end through the actual browser UI (not just direct API calls) against the real `Request-for-Proposal-1.docx` test RFP: 2 Quick Win / 4 Low Effort / 0 Gaps / 0 Dropped, every claim cited with its real source and relevance score, a working deck download link, and a real audit log.

### Known limitations

Same as v0.2.0's list, plus: `api.py`'s in-memory `_sessions` dict is still not durable (lost on restart), and `apex-ui`'s static demo build is served from this workshop instance rather than a real static-hosting deploy — both match the architecture `docs/plan.md` Phase 5 describes, not a gap introduced this release.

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
