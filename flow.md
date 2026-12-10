# Flow: Proposal Headstart — The Pitch Starter Pack

## 1. End-to-End Sequence

```mermaid
sequenceDiagram
    actor User as Bid Manager
    participant UI as Frontend UI
    participant ORCH as Orchestrator Agent
    participant SPEC as Specialist Agents<br/>(Credentials, Proposal, Resume, Web)
    participant GATE as Verification & Scoring Gate
    participant DECK as Deck & Narrative Synthesizer
    participant GRD as Bedrock Guardrails
    participant OBS as Observability (OTel)
    participant MEM as Feedback Memory (RDS outcomes + AgentCore Memory)

    User->>UI: Upload unseen RFP (.docx) + role
    UI->>ORCH: Submit RFP + user role
    ORCH->>ORCH: Extract goals, scope, evaluation criteria
    ORCH->>ORCH: Resolve RBAC permissions for role (pre-retrieval)
    par Parallel dispatch
        ORCH->>SPEC: Credentials & Case Study query
        ORCH->>SPEC: Proposal Strategy query
        ORCH->>SPEC: Resume & SME query
        ORCH->>SPEC: Client & Market Web query
    end
    SPEC-->>ORCH: Candidate evidence + source pointers (or "no match")
    ORCH->>GATE: Pass all candidate claims
    GATE->>GATE: Citation check (drop/flag uncited claims)
    GATE->>GATE: Gap detection (no evidence found)
    alt Gap found
        GATE->>SPEC: Route to future-scope / market-research path
    end
    GATE->>GATE: Composite scoring (Quick Win / High / Low Effort)
    GATE->>DECK: Verified, scored, cited results
    DECK->>DECK: Assemble structured JSON (problem, capabilities, approach, USP, proof points)
    DECK->>DECK: Build .pptx via Code Interpreter (python-pptx)
    DECK->>GRD: Contextual grounding check
    GRD-->>DECK: Pass / flag ungrounded content
    DECK-->>UI: Pitch starter pack (.pptx) + retrieval evidence log
    UI-->>User: Deliver starter pack
    Note over ORCH,OBS: Every step traced via OTel; audit_log records who ran what, when
    User->>UI: Mark kept/dropped claims; later record win/loss
    UI->>MEM: Write outcome signal
    MEM-->>SPEC: Re-ranking signal for future RFPs
```

## 2. Step-by-Step Narrative

1. **Upload.** The bid manager uploads an unseen RFP (`.docx`) and their user role through the frontend UI.
2. **RFP Analysis.** The Orchestrator Agent extracts the client's goals, scope, and evaluation criteria from the RFP.
3. **RBAC Gate (pre-retrieval).** The Orchestrator resolves what the requesting role is permitted to search *before* any retrieval runs — restricted material is excluded at the query layer, not filtered out after the fact.
4. **Parallel dispatch.** The Orchestrator fans out to four specialist agents simultaneously:
   - Credentials & Case Study Agent → Bedrock KB (261 case studies/credentials)
   - Proposal Strategy Agent → Bedrock KB (41 past proposals)
   - Resume & SME Agent → RDS Postgres (30 employee resumes)
   - Client & Market Web Agent → external web search
5. **Evidence collection.** Each specialist returns candidate matches, every one tagged with a source pointer (document ID/section, or resume record). If a specialist finds nothing relevant, it returns an explicit "no match" rather than a best-effort guess.
6. **Verification & Scoring Gate (deterministic).**
   - Confirms every surfaced claim carries a valid citation; anything uncited is dropped or flagged, never passed through silently.
   - Detects gaps — asks in the RFP with no matching evidence.
   - Computes the composite effort score (Quick Win / High Effort / Low Effort).
7. **Edge case — no matching work experience.** When the gate detects a gap, it routes that portion of the RFP back through the Client & Market Web Agent to build a *future scope* angle (clearly labeled as proposed, not delivered work) instead of fabricating a case study.
8. **Edge case — restricted material.** Any document outside the requester's RBAC scope never reaches the specialists in the first place (enforced in step 3), so it can't surface even as a near-miss.
9. **Synthesis.** The Deck & Narrative Synthesizer assembles the verified, scored, cited results into structured JSON matching the pitch deck outline (problem statement, capabilities, stakeholders, approach, USP, enablement, proof points).
10. **Deck generation.** The structured JSON is rendered into a `.pptx` via the AgentCore Code Interpreter (`python-pptx`).
11. **Grounding check.** Bedrock Guardrails runs a contextual grounding check on the narrative before it's considered final.
12. **Delivery.** The UI returns the finished pitch starter pack (`.pptx`) alongside the retrieval evidence log, so the bid manager can verify every claim's source directly.
13. **Observability & audit.** Every step is traced via CloudWatch/AgentCore Observability (OTel), and the RDS `audit_log` table records who ran the RFP and when, for compliance.
14. **Feedback loop (power-up).** The bid manager marks which claims/case studies were kept vs. dropped in the final deck, and later records the win/loss outcome once the pitch resolves. This is written to the RDS `outcomes` table / AgentCore Memory and used to re-rank retrieval for future RFPs in similar sectors — it never bypasses the citation or no-invention guarantees, it only re-prioritizes among already-verified evidence.

## 3. Explicit Edge Cases

| Edge case | Handling |
|---|---|
| No relevant case study/proposal for an RFP ask | Verification Gate flags the gap → Client & Market Web Agent proposes a *future scope* angle, clearly labeled as not-yet-delivered work. |
| Restricted/permissioned document | Excluded at the RBAC gate before retrieval — never reaches a specialist agent, so it can't leak even as a partial match. |
| Claim without a valid citation | Dropped or flagged by the Verification Gate; never reaches the Deck Synthesizer. |
| Ambiguous RFP (poorly scoped ask) | Orchestrator's RFP Analysis step should surface what it could and couldn't extract, rather than guessing at missing scope — flagged for the plan.md build phases as a scenario to test explicitly. |
