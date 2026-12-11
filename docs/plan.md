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

## Phase 7 — Close the remaining gaps vs. the full target architecture (done)

Goal: a pasted architecture spec (Orchestrator + 4 parallel worker agents, real Bedrock KB with metadata-filtered hierarchical chunking, two-tier RBAC, structured SQL skill-matching, Gateway-exposed web search with provenance tagging) prompted a component-by-component gap review against the Phase 1-6 build. This phase closed every gap that review found, as a real rearchitecture rather than incremental patches.

- **Real Bedrock Knowledge Base + OpenSearch Serverless** (`apex-kb`, replaces Titan+cosine): `scripts/provision_kb.py` creates the OpenSearch Serverless collection (`apex-kb-collection`, faiss/HNSW vector index with `doc_type`/`client`/`sector`/`security_tier` keyword fields), the KB itself (Titan V2 embeddings), and two data sources (case-study/proposal) with **HIERARCHICAL** chunking (1500/300 token parent/child levels). `scripts/build_kb_source.py` writes a real `.metadata.json` sidecar per source docx (using the same doc-table parsing `retrieval.py` always used) and uploads docx+sidecar to `s3://apex-artifacts-<account-id>/kb-source/`. All 302 real source docs (261 case studies + 41 proposals) ingested successfully. `retrieval.py` now calls `bedrock-agent-runtime.retrieve()`; `source` is a real `s3://` URI and `score` is a 0-100 normalized KB relevance score (`gate.py`'s `HIGH_CONFIDENCE` threshold rescaled from `0.5` to `50` to match).
  - **Known AWS-side limitation:** the KB's native metadata `filter` parameter (the "correct" pre-retrieval filtering mechanism) was tested extensively — `equals`/`in`/`andAll`, `HYBRID` vs `SEMANTIC` search, via boto3 and the raw AWS CLI — and consistently returns zero results for every custom metadata field, while the same query with no filter, or filtered on a *reserved* field, returns correctly. The underlying OpenSearch index has the right keyword fields with the right values (confirmed via direct OpenSearch queries). Until AWS resolves this, `retrieval.py` over-fetches unfiltered (`numberOfResults = top_k * 6`, capped at 100) and applies the `doc_type`/`security_tier` filter in Python immediately on the raw Retrieve response, before any result leaves the module — a restricted chunk still never reaches a specialist agent's tool result, which is what `CLAUDE.md`'s RBAC rule actually requires; it's enforced one layer later than originally designed, not skipped.
- **Real multi-agent dispatch** (`agents.py`, new): four focused Strands `Agent`s — Credentials & Case Study, Proposal Strategy, Resume & SME Matching, Client & Market Web Intelligence — each with one bound search tool plus a `report_findings` structured-output tool (adds the spec's per-match "evaluation reasoning" string, previously missing). `main.py`'s new `gather_evidence` tool builds all four fresh per ask and dispatches them concurrently via `asyncio.gather(..., return_exceptions=True)` — a literal implementation of the spec's parallel-dispatch design, with one specialist's failure never blocking the other three. The orchestrator now calls `gather_evidence` once per ask instead of 4 separate sequential tool calls.
- **Two-tier RBAC on real data** (`rbac.py`, new): the case-study/proposal library has **no real client names** — `client` is always an anonymized descriptor (confirmed via a full scan of all 261+41 docs: 296 distinct values, all phrases like "a Leading Fortune 500 Bank"). `RESTRICTED_CLIENTS` is a locked set of 11 real, existing descriptor values with a financial/banking/insurance theme; `ROLE_ALLOWED_TIERS` maps `standard_associate` → `{standard}`, `executive_cleared` → `{standard, executive_cleared}` (plus a `bid_manager` → `{standard}` back-compat alias). Verified directly: a `standard_associate` query for "Fortune 500 Bank marketing" returns zero restricted-tier matches; the same query under `executive_cleared` returns them.
- **Structured SQL skill-matching** (`vocab.py` + `db.py`, replaces keyword counting): a controlled vocabulary of 68 skills + 14 certifications, extracted directly from the real `SKILLS`/`CERTIFICATIONS` sections across all 30 resumes (not invented — the closed set of values that actually occur; `industries` stays an empty vocabulary since the resumes have no industry field at all). `experts` gained `skills`/`certifications`/`industries` array columns (Postgres `TEXT[]`, SQLite JSON-encoded fallback). `query_experts_sql` does real array-overlap matching (Postgres `unnest(...) WHERE ... = ANY(...)`) and returns `sql_match_count` + matched terms; the Resume & SME worker agent blends that with one LLM judgment call into a 0-100 Candidate Fit Score — the spec's hybrid design, kept out of `gate.py` so the deterministic citation gate itself stays non-LLM.
- **Gateway-exposed web search + provenance isolation** (`web_search.py`, `apex-web-gateway`): web search now runs through a real AgentCore Gateway (`apex-web-gateway`, MCP protocol, AWS_IAM auth) with AWS's managed `web-search` connector target — not a hand-rolled Lambda scraper. `web_search.py` is an MCP client against the deployed Gateway URL (`AGENTCORE_GATEWAY_APEX_WEB_GATEWAY_URL`, injected by AgentCore Runtime after deploy), falling back to the original direct DuckDuckGo scrape when that env var is unset (local `agentcore dev` without a deploy). Every result is tagged `source_origin: "EXTERNAL_WEB"`. `generate_pptx_deck` now explicitly rejects any proof-point evidence carrying that tag — on top of the pre-existing implicit protection (the web worker's tool never calls `registry.record()`), the isolation rule is now explicit and visible in code.
- **First real `agentcore deploy`**: the APEX Runtime and `apex-web-gateway` are both live (previously undeployed). The deployed Runtime's DB password is resolved from a new Secrets Manager secret (`apex-db-password`) via `APEX_DB_PASSWORD_SECRET_ARN` — `agentcore.json` is git-tracked, so the raw RDS password couldn't go there directly; local dev keeps using the plaintext `.env.local` password unchanged. A customer-managed IAM policy (`apex-runtime-extra-permissions`) grants the Runtime's execution role `secretsmanager:GetSecretValue`, `bedrock-agent-runtime:Retrieve` (KB), `bedrock:ApplyGuardrail`, and S3 access to the artifacts bucket.
- End-to-end verified against `Request-for-Proposal-1.docx`: all 6 RFP requirements resolved with real evidence (0 gaps, 27 verified claims), a real 13-slide `.pptx` uploaded to S3, audit rows in RDS Postgres — all through the new 4-agent parallel pipeline against the real KB.

## Phase 7.1 — Deployed Runtime → RDS connectivity (VPC mode) + agent restructuring (done)

- **Problem:** the first `agentcore deploy` (Phase 7) used `networkMode: PUBLIC`, so the Runtime couldn't reach `apex-db` — its security group only allowed `apex-db-sg`'s original `/32` dev-machine CIDR, and a `PUBLIC`-mode Runtime egresses from an AWS-managed IP outside that allow-list (`agentcore invoke` failed with a Postgres connection timeout).
- **Fix — real VPC deploy:** switched the Runtime to `networkMode: VPC` in `agentcore.json` (3 of the VPC's 4 subnets — `subnet-ee6379c5`/`usw2-az4` dropped, since AgentCore's `bedrock-agent-runtime`/`bedrock-agentcore` VPC endpoints don't support that AZ), with a new dedicated `apex-runtime-sg`. `apex-db-sg` gained a second ingress rule scoped to `apex-runtime-sg` (not a CIDR widening) alongside the original dev-machine rule.
- **VPC mode's internet-access gap:** AgentCore ENIs get no internet access in public subnets regardless of route-table/IGW presence (confirmed via `aws-agents:agents-build`'s VPC reference) — the Runtime also needs to reach Bedrock, S3, Secrets Manager, and the Gateway. Rather than a NAT gateway (continuous per-hour + data-processing cost), the VPC got **interface VPC endpoints** instead: `ecr.api`, `ecr.dkr`, `logs`, `monitoring`, `sts`, `secretsmanager`, `bedrock-runtime`, `bedrock-agent-runtime`, `bedrock-agentcore`, `bedrock-agentcore-control`, `bedrock-agentcore.gateway`, plus a free S3 Gateway endpoint — all behind a new `apex-vpc-endpoints-sg` (inbound 443 scoped to `apex-runtime-sg` only).
- **Verified:** redeployed (`agentcore deploy -y`), then `agentcore invoke` against the live Runtime ran a real `query_experts_sql` SQL query against RDS Postgres and returned real resume matches — confirming the deployed (not just locally-invoked) Runtime now has full RDS connectivity, plus continued Bedrock/Gateway reachability through the new endpoints.
- **Re-confirmed the KB metadata-filter bug with stronger evidence:** `equals`/`in` on custom fields (`doc_type`, `security_tier`) still return 0 regardless of value; `notEquals` on the same fields is a silent no-op (passes everything through unfiltered); the identical filter shape on a *reserved* field works correctly. The OpenSearch index itself is independently confirmed correct — `faiss` engine (the one AWS's own docs require; `nmslib` is the documented failure mode), `doc_type`/`client`/`sector`/`security_tier` mapped as top-level `keyword` fields, and a direct filtered k-NN query against the same index returns real hits. This rules out an index/config mistake and narrows it to Bedrock Retrieve's own handling of custom-field filters for this KB — `retrieval.py`'s in-process post-filter workaround (Phase 7a) stands unchanged.
- **Agent restructuring:** `agents.py` (one flat module with all four specialist builders) split into `agents/` — one subpackage per specialist (`agents/credentials/`, `agents/proposal/`, `agents/resume/`, `agents/web_intel/`), each with its builder in `__init__.py` and its system prompt as a standalone `prompt.md` sitting next to it (easier to review/edit prompts without touching code). `agents/common.py` holds the shared `report_findings_tool` helper. The package's top-level `__init__.py` re-exports all four `build_*` functions, so `main.py`'s `from agents import build_credentials_agent, ...` needed no changes.

## Phase 8 — Validation/retry gate, model upgrade, chat + deck-revision UI (done)

- **Model:** `model/load.py` moved from `global.anthropic.claude-sonnet-4-5-20250929-v1:0` to `global.anthropic.claude-sonnet-5-5` (Claude Sonnet 5.5's global cross-Region inference ID per Bedrock's model card) for every agent (orchestrator + all 4 specialists share `load_model()`).
- **Pre-gate validation/retry layer (`main.py`'s `gather_evidence`):** after the existing parallel fan-out to all 4 specialists, a new deterministic check (`_is_weak_specialist_result`) flags any specialist that errored, reported a gap, or came back with every match below `gate.HIGH_CONFIDENCE`. Only the flagged specialists are individually re-run, up to `MAX_SPECIALIST_RETRIES = 3` times each; each retry's matches are appended (deduplicated by `citation_key`, keeping the higher score) onto the prior attempt via `_merge_specialist_results`, never discarding a weaker-but-real match outright. This runs *before* `submit_pitch_pack`'s deterministic verify_and_score gate sees the evidence — a second, earlier checkpoint, not a replacement for it. Audited as `evidence_validation_retry` events.
- **Reasoning-on-hover and parallel dispatch were already in place** (per-claim `reasoning` carried through `gate.verify_and_score` into `AskCard.tsx`'s `title` attribute on the relevance-score badge; `gather_evidence` already fanned out via `asyncio.gather`) — confirmed rather than rebuilt.
- **Deck preview + prompt-based revision:** `generate_pptx_deck` now also records the full slide narrative (`deck_narrative`) and appends every version to a per-session `deck_history` list (instead of only the latest `deck_path`/`deck_s3_key`), surfaced through `get_structured_result`/`api.py` to the UI. The system prompt documents that a later chat message asking for a deck change should re-call `generate_pptx_deck` with the revised narrative — reusing only already-grounding-checked citations, never adding a new uncited claim. `apex-ui`'s new `DeckPreview.tsx` renders the slides as text cards and a revise-by-prompt box (wired to the new chat message endpoint below).
- **Chat endpoint:** new `POST /pitch-packs/{session_id}/messages` (`api.py`) sends a free-form follow-up into an *existing* session — `main.get_or_create_agent`'s per-session Agent cache keeps conversation history, so this is what lets both open-ended chat Q&A and "revise the deck" prompts continue a run instead of starting a fresh one.
- **Chat UI:** `apex-ui` gained a `ChatPanel.tsx` (upload-or-paste an RFP, same review-generation path as the Starter Pack tab, rendered as condensed chat bubbles) and a nav toggle (`App.tsx`) that opens it as a fixed-width right-hand split pane — the existing document workflow (Starter Pack / Review / Audit Log tabs) stays on the left at all times rather than being replaced by a separate page.
- **Not done in this phase:** actual slide-image rendering (preview is structured text per slide, matching PRD.md's "functional deck generation is in scope; design polish is not" — no LibreOffice/Code-Interpreter dependency added); the retry layer's `MAX_SPECIALIST_RETRIES` and `HIGH_CONFIDENCE` reuse are deliberately conservative defaults, not yet tuned against real eval data (see `aws-agents:agents-optimize` for that follow-up).

## Phase 9 — Proposal-response format guideline (done)

Goal: analyze the real `Proposal Responses` knowledge bank once and store a
reusable format spec, instead of re-parsing the 41-file library on every
future "end report" request (bid-manager ask, 2026-12-11; the deck deliverable
is also moving from `.pptx` to `.pdf` per the same conversation — not yet
implemented, tracked separately).

- Verified structurally against **all 41** `ProposalResponse-*.docx` files
  (not a sample): fixed skeleton (Title → intro paragraph → empty "Overview"
  heading whose real content is a derived `Client | Case study | Function`
  table → one or more `Heading 1` category sections → `Heading 2` case-study
  subsections, each a literal 4-block `Client:`/`Challenge:`/`Approach:`/`Impact:`
  pattern). Zero exceptions found across 192 case-study subsections.
- Stored at `agent/app/apex/knowledge/proposal_response_format.md` (full
  schema, the closed 6-value category taxonomy, and the non-negotiables for
  generating new content in this format) plus a style-reference skeleton
  `agent/app/apex/knowledge/proposal_response_template.docx` with the real
  Word styles (`Title`/`Heading 1`/`Heading 2`/`Normal`/`List Bullet`)
  already applied around `{{PLACEHOLDER}}` tokens.
- **Wired in (follow-up, same day):** `deck.py`'s renderer (now `build_report`,
  called via `main.py`'s renamed `generate_report` tool) was rewritten to
  actually produce this shape instead of PRD.md's original pitch-deck outline
  — see RELEASE.md v0.4.0. `capabilities`/`stakeholders`/`approach`/`usp`/
  `enablement` are folded into an "Executive Summary" section ahead of the
  "Overview" table, since the stored format has no slot for them; H1
  "category" sections use `gate.py`'s Quick Win/Low Effort/High Effort/GAP
  classification rather than the real library's 6-value `Function` taxonomy,
  since no part of this pipeline's evidence carries that tag today (a
  documented best-effort mapping, not the literal 6-value taxonomy from
  `proposal_response_format.md`). `generate_report` now renders both `.pptx`
  and `.pdf` on every call (new `reportlab` dependency for the PDF); the bid
  manager picks which to download via `GET /pitch-packs/{id}/deck?format=`.

## What's still a stand-in, not the real thing
Documented here so nothing is mistaken for production-ready:
- Bedrock KB's native metadata `filter` doesn't work in this environment (see Phase 7/7.1 notes above) — RBAC/doc_type filtering is enforced in Python immediately after an unfiltered Retrieve call instead of inside the KB query itself. Functionally equivalent (nothing restricted ever leaves `retrieval.py`), but not the literal "pre-retrieval filter parameter" mechanism the architecture originally specified.
- Deck generation runs `python-pptx` in-process, not via AgentCore Code Interpreter.
- The API (`api.py`) runs the agent synchronously per request and keeps session status in an in-memory dict — fine for a demo, not for concurrent production traffic.
- Deck preview is structured text per slide (title + bullets), not a rendered image of the actual `.pptx` — there's no LibreOffice/headless-renderer dependency in this environment, so "preview" means the same content the deck will contain, not a pixel-accurate look.
- `industries` is an always-empty vocabulary/column for `experts` — the real resume library has no industry signal in its text at all; populating it would mean inventing data that isn't there.
- The generated report's H1 "category" sections use classification (Quick Win/Low Effort/High Effort/GAP) as a stand-in for the real knowledge bank's 6-value `Function` taxonomy (Customer and Marketing/Digital/Sales and Operations/Center of Excellence/Product and Pricing/Other) — no retrieval metadata today carries that tag per evidence item (see Phase 9).

## When something breaks
Per the workshop's standing guidance: invoke `aws-agents:agents-debug` first for any error, wrong answer, or tool failure, rather than guessing. Use `aws-agents:agents-deploy` specifically for CDK/IAM/deploy failures once past local dev.
