# Build Plan: Proposal Headstart — The Pitch Starter Pack

This is the phased plan for turning [PRD.md](./PRD.md), [architecture.md](./architecture.md), and [flow.md](./flow.md) into a working system. **Today's session produced docs only** — no code or infra yet. Phases 1+ are for future build sessions.

## Source Data (S3)

The real case-study/proposal/resume library lives in **`s3://rfp-db-nxt/`**:

| Prefix | Contents | Count |
|---|---|---|
| `s3://rfp-db-nxt/CaseStudy/` | Case studies / credentials (`Credential-*.docx`) | 261 files |
| `s3://rfp-db-nxt/Proposal_Headstart/` | Past proposal responses (`ProposalResponse-*.docx`) | 41 files |
| `s3://rfp-db-nxt/Resumes/` | Employee resumes | 30 files |
| `s3://rfp-db-nxt/Testing RFPs/` | Held-out RFPs for testing the end-to-end flow | **currently empty** — folder exists but no test RFP has been uploaded yet |

Before Phase 1 can be tested end to end against a real unseen RFP, a test RFP `.docx` needs to be placed in `s3://rfp-db-nxt/Testing RFPs/`. Treat this as a blocking prerequisite for the Phase 1 "test against at least one real RFP end to end" step below.

## Phase 0 — Docs (this session, done)
- [PRD.md](./PRD.md) — problem, use case, capabilities, must-haves, deliverables, data sources.
- [architecture.md](./architecture.md) — full component diagram and mapping to `aws-agents` skills.
- [flow.md](./flow.md) — end-to-end sequence and explicit edge-case handling.
- `plan.md` (this file).

## Phase 1 — MVP (first build session)
Goal: prove the core retrieval + citation loop on real data, end to end, without the full fan-out.

- Scaffold the project with `agentcore create` (Strands template) → invoke `aws-agents:agents-get-started`.
- Build **one** agent: the Orchestrator doing RFP analysis + a single specialist, the Credentials & Case Study Agent, wired to a Bedrock Knowledge Base over a real slice of the 261 case studies.
- Ingest a representative subset of `s3://rfp-db-nxt/CaseStudy/` into Bedrock KB (Titan V2 embeddings) — data is already in S3, no need to re-upload.
- Output: given a real unseen RFP, return matched case studies with source citations as plain text/JSON — no scoring gate, no pptx yet.
- Test against at least one real RFP from `s3://rfp-db-nxt/Testing RFPs/` end to end — **upload a test RFP there first**, since the folder is currently empty.

## Phase 2 — Core capabilities
Goal: complete the multi-agent fan-out and add the no-hallucination guarantee structurally.

- Add Proposal Strategy Agent (41 proposals, same KB pattern).
- Add Resume & SME Agent against RDS Postgres (`query_experts_sql`) — invoke `aws-agents:agents-connect` for the Gateway target and SQL tool.
- Add Client & Market Web Agent (`web_search_client_intel`).
- Build the **Deterministic Verification & Scoring Gate**: citation check, gap detection (routes to future-scope path), Quick Win/High/Low Effort composite scoring. Keep this as plain code, not an LLM call, per architecture.md.
- Add the RBAC pre-retrieval gate on the Orchestrator → invoke `aws-agents:agents-harden` for the role-based access pattern and `aws-agents:agents-connect` for any Cedar policy on Gateway tools.
- Use `aws-agents:agents-build` for the multi-agent orchestration pattern (parallel dispatch, result aggregation).

## Phase 3 — Output & polish
Goal: turn verified evidence into the actual pitch deck deliverable.

- Deck & Narrative Synthesizer: structured JSON matching the pitch outline (problem statement, capabilities, stakeholders, approach, USP, enablement, proof points).
- `generate_pptx_deck` tool via AgentCore Code Interpreter + `python-pptx` — invoke `aws-agents:agents-connect` for wiring the Code Interpreter tool.
- Bedrock Guardrails contextual grounding check on the synthesized narrative before deck generation.
- Observability: OTel traces across all agents, CloudWatch dashboards, RDS `audit_log` — invoke `aws-agents:agents-optimize`.
- End-to-end test: unseen RFP → full pptx + evidence log, matching the flow in [flow.md](./flow.md).

## Phase 4 — Stretch (post-workshop)
- **Feedback / memory loop:** let bid managers mark kept/dropped claims and record win/loss outcomes; write to a new RDS `outcomes` table and/or AgentCore Memory; use it to re-rank Credentials/Proposal/Resume retrieval for future RFPs in similar sectors. Invoke `aws-agents:agents-build` for the memory wiring. Does not relax citation/no-invention guarantees — re-ranks only among already-verified evidence. Needs the org to agree on what counts as reliable outcome signal before it's trustworthy.
- Scalability roadmap: concurrency limits, KB re-indexing cadence as the case-study library grows.
- Multi-tenant RBAC if extended beyond a single org.
- Sector- and geography-wise capability indexing in the KB metadata, surfaced in search.
- Deeper external market-research integration (beyond a single on-demand search pass).

## When something breaks
Per the workshop's standing guidance: invoke `aws-agents:agents-debug` first for any error, wrong answer, or tool failure, rather than guessing. Use `aws-agents:agents-deploy` specifically for CDK/IAM/deploy failures once past local dev.
