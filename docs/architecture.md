# Architecture: APEX (Agentic Pitch & Evidence eXtractor)

This is the target architecture; the real build (see [plan.md](./plan.md) Phases 1-7.1) matches it closely but not literally everywhere — see plan.md's "What's still a stand-in" section for the precise deltas (KB ingestion is a standard S3 data source, not Bedrock Data Automation; deck generation runs `python-pptx` in-process, not via Code Interpreter; only web search is exposed through an AgentCore Gateway MCP tool — `query_bedrock_kb`/`query_experts_sql` are called directly in-process; RBAC is two-tier `standard_associate`/`executive_cleared` keyed by named client, not sector).

## 1. Diagram

```mermaid
flowchart TD
    UI["Frontend UI (Next.js / Streamlit)"] -->|"1. Upload Unseen RFP (.docx) + User Role"| ORCH

    subgraph Runtime["Bedrock AgentCore Runtime (Python / Strands Orchestrator)"]
        ORCH["Orchestrator Agent\n(RFP Decomposer, Task Router & RBAC Gate)"]

        ORCH -->|"Parallel Dispatch"| A_CRED["Credentials & Case Study Agent\n(261 Case Studies / Credentials)"]
        ORCH -->|"Parallel Dispatch"| A_PROP["Proposal Strategy Agent\n(41 Past Proposals)"]
        ORCH -->|"Parallel Dispatch"| A_RES["Resume & SME Agent\n(30 Employee Resumes)"]
        ORCH -->|"Parallel Dispatch"| A_WEB["Client & Market Web Agent\n(External Context & Trends)"]

        A_CRED & A_PROP & A_RES & A_WEB --> GATE["Deterministic Verification & Scoring Gate\n(Citation Check, Gap Detection & Composite Math)"]
        GATE --> DECK["Deck & Narrative Synthesizer\n(Structured JSON + python-pptx Builder)"]
    end

    subgraph Gateway["Bedrock AgentCore Gateway (MCP Tools)"]
        T_KB["MCP: query_bedrock_kb\n(Pre-Retrieval RBAC Filter)"]
        T_SQL["MCP: query_experts_sql\n(PostgreSQL Array & Skill Match)"]
        T_WEB["MCP: web_search_client_intel\n(Tavily / DuckDuckGo API)"]
        T_PPT["MCP: generate_pptx_deck\n(AgentCore Code Interpreter)"]
    end

    subgraph Data["AWS Data, Storage & Governance Layer"]
        S3[("Amazon S3\n332 .docx + .metadata.json\n& Generated .pptx Decks")]
        KB[("Bedrock Knowledge Base\nTitan V2 Embeddings + BDA")]
        RDS[("Amazon RDS PostgreSQL\nexperts, rfp_criteria,\nagent_scores, audit_log")]
        GRD["Bedrock Guardrails\n(Contextual Grounding Check)"]
        OBS["CloudWatch & AgentCore\nObservability (OTel Traces)"]
    end

    A_CRED & A_PROP <--> T_KB <--> KB <--> S3
    A_RES <--> T_SQL <--> RDS
    A_WEB <--> T_WEB
    DECK <--> T_PPT <--> S3
    ORCH & GATE <--> RDS
    DECK -.-> GRD
    Runtime -.-> OBS

    UI -->|"Outcome Feedback\n(kept/dropped claims, won/lost)"| MEM
    MEM[("AgentCore Memory +\nRDS outcomes table\n(Feedback Loop)")]
    MEM -.->|"Ranking signal"| A_CRED
    MEM -.->|"Ranking signal"| A_PROP
    MEM -.->|"Ranking signal"| A_RES
```

## 2. Component Notes

### Frontend UI
Next.js or Streamlit app. Takes the unseen RFP (`.docx`) plus the requesting user's role, which flows through to the RBAC gate below. Also the surface where the finished deck and evidence log are returned.

### Orchestrator Agent (Bedrock AgentCore Runtime, Strands)
- Decomposes the RFP into client ask, scope, and evaluation criteria.
- Applies the RBAC gate: resolves what the requesting role is permitted to see **before** any retrieval happens (not a post-filter).
- Dispatches to the four specialist agents in parallel and collects their results.

### Specialist Agents
| Agent | Data Source | Tool |
|---|---|---|
| Credentials & Case Study Agent | 261 case studies/credentials | `query_bedrock_kb` |
| Proposal Strategy Agent | 41 past proposals | `query_bedrock_kb` |
| Resume & SME Agent | 30 employee resumes | `query_experts_sql` |
| Client & Market Web Agent | External market/industry trends | `web_search_client_intel` |

Each specialist returns candidate evidence with explicit source pointers (document ID, section) — never a bare claim.

### Deterministic Verification & Scoring Gate
Intentionally **not** an LLM step — plain code that:
- Checks every claim surfaced by a specialist has a citation; drops or flags anything that doesn't.
- Detects gaps (an ask with no matching evidence) and routes those to the future-scope path instead of silently dropping them.
- Computes composite scores, including the Quick Win / High Effort / Low Effort classification.

This is the component that enforces the PRD's "never invent results" requirement structurally, rather than relying on prompting alone.

### Deck & Narrative Synthesizer
Takes the gate's verified, scored output, assembles it into structured JSON (problem statement, capabilities, stakeholders, approach, USP, enablement, proof points), and builds the `.pptx` via `generate_pptx_deck` (AgentCore Code Interpreter + `python-pptx`).

### Gateway (MCP Tools)
- `query_bedrock_kb` — semantic search over the Bedrock Knowledge Base, with the pre-retrieval RBAC filter applied.
- `query_experts_sql` — structured skill/experience matching against RDS Postgres.
- `web_search_client_intel` — external market/trend lookups.
- `generate_pptx_deck` — invokes the Code Interpreter to build the pptx from structured JSON.

### Data, Storage & Governance Layer
- **Amazon S3** — raw `.docx` source library (332 files = 261 case studies + 41 proposals + 30 resumes, each with a `.metadata.json` sidecar for permissions/sector/geo tags) and generated `.pptx` decks.
- **Bedrock Knowledge Base** — Titan V2 embeddings over the S3 library, ingested via Bedrock Data Automation (BDA).
- **Amazon RDS PostgreSQL** — `experts`, `rfp_criteria`, `agent_scores`, `audit_log` tables, plus a new `outcomes` table for the feedback loop (below).
- **Bedrock Guardrails** — contextual grounding check on the synthesized narrative before it reaches the deck.
- **CloudWatch + AgentCore Observability** — OTel traces across the orchestrator and all specialist agents.

### Feedback / Memory Loop (power-up — Phase 4)
A learning loop layered on top of the above, not a new pipeline stage:
- After a starter pack is delivered, the UI lets the bid manager mark which claims/case studies were kept vs. dropped, and later record win/loss outcome once the pitch resolves.
- That signal is written to the RDS `outcomes` table and/or AgentCore Memory, keyed by sector/client/case-study ID.
- The Credentials, Proposal, and Resume & SME agents read this signal to **re-rank** retrieval results — case studies and experts that have historically been kept/won score higher for similar future RFPs.
- This does not relax the citation/no-invention guarantees — it only re-ranks among already-cited, real evidence. It requires someone to close the loop (recording outcomes), and a decision on what counts as reliable ground truth (explicit bid-manager action vs. inferred from deck edits).

## 3. Note on RDS vs. the workshop's default stack

This workshop's standing guidance defaults to **DuckDB/SQLite** for relational data and avoids RDS to keep infrastructure local and workshop-scoped. This architecture **deliberately keeps RDS Postgres** as originally diagrammed, per the participant's explicit decision — this design is being treated as a production-oriented proposal (Dentsu's actual expert/skill data, audit logging, and RFP-criteria tracking), not a throwaway workshop demo. The MVP began against local SQLite and switched to a real provisioned RDS Postgres instance (`apex-db`) in docs/plan.md Phase 6 — `agent/app/apex/db.py` still supports the SQLite path behind `APEX_DB=sqlite` for offline/local-only dev.

## 4. Mapping to `aws-agents` skills (for build time)

| Architecture piece | Skill to invoke |
|---|---|
| Scaffold orchestrator + first agent | `aws-agents:agents-get-started` |
| Multi-agent fan-out, memory across sessions | `aws-agents:agents-build` |
| Gateway tools (`query_bedrock_kb`, `query_experts_sql`, `web_search_client_intel`, `generate_pptx_deck`), Cedar policies | `aws-agents:agents-connect` |
| Deploying to AWS | `aws-agents:agents-deploy` |
| RBAC gate, Guardrails, inbound auth, production hardening | `aws-agents:agents-harden` |
| OTel traces, CloudWatch dashboards, eval of citation accuracy | `aws-agents:agents-optimize` |
| Debugging broken retrieval/tool calls | `aws-agents:agents-debug` |
| Feedback/memory loop (outcome capture, re-ranking signal) | `aws-agents:agents-build` |
