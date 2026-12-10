# Build Plan: Proposal Headstart — The Pitch Starter Pack

This is the phased plan for turning [PRD.md](./PRD.md), [architecture.md](./architecture.md), and [flow.md](./flow.md) into a working system. **Today's session produced docs only** — no code or infra yet. Phases 1+ are for future build sessions.

## Source Data (S3)

The real case-study/proposal/resume library lives in **`s3://rfp-db-nxt/`**:

| Prefix | Contents | Count |
|---|---|---|
| `s3://rfp-db-nxt/CaseStudy/` | Case studies / credentials (`Credential-*.docx`) | 261 files |
| `s3://rfp-db-nxt/Proposal_Headstart/` | Past proposal responses (`ProposalResponse-*.docx`) | 41 files |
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
