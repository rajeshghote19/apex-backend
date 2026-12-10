# PRD: Proposal Headstart — The Pitch Starter Pack

## 1. Problem Statement

When a bid manager receives an RFP, they must search for relevant past work experience, credentials, and experts across the org — and at an organization the size of Dentsu, that search gets hectic fast. Relevant case studies, proposals, and SMEs are scattered across teams, geographies, and sectors, with no single way to search and combine them into a pitch-ready starting point.

Bid managers need a solution that searches and combines relevant work experience quickly, and that they can trust — every claim it makes about past work has to be real and traceable.

## 2. Use Case

A pitch team uploads an unseen RFP (`.docx`). The assistant:
1. Reads the RFP and extracts the client's ask.
2. Searches an approved knowledge library for relevant past work, credentials, and case studies.
3. Suggests experts whose documented skills/experience match.
4. Drafts a story outline organized around the client's ask.
5. Returns all of this as a sourced "pitch starter pack," with every factual claim linked to an approved source.

If the knowledge library has no suitable evidence for a given ask, the solution must say so explicitly rather than inventing an answer — and may instead search external/future-scope material to propose a credible plan.

## 3. Capabilities

| Capability | Description |
|---|---|
| RFP Analysis | Extract goals, scope, and evaluation criteria from the uploaded RFP. |
| Knowledge Search | Retrieve relevant proposals and case studies from the approved library. |
| Expert Suggestions | Match documented skills and experience to the RFP's needs. |
| Story Outline | Organize a pitch narrative around the client's ask. |
| Evidence Links | Show the source for every claim, and show what's missing. |

## 4. Must-Haves (non-negotiable)

- Demonstrate an **unseen** RFP becoming a complete starter pack end to end.
- **Cite sources** for every case study, credential, and expert-experience claim.
- **Never invent** results, capabilities, or previous work that isn't in the approved library.
- **Respect document permissions** — restricted material must be excluded, not just hidden after the fact.

## 5. Additional Requirements (from stakeholder notes)

- Classify each RFP opportunity as **Quick Win**, **High Effort**, or **Low Effort** to help bid managers prioritize.
- **Edge case — no matching work experience:** if the library has no relevant case study/proposal for part of the RFP, search for and propose a **future scope** angle instead of fabricating a result.
- Show proposals and databank case studies with citations — not just summaries, but the underlying evidence.
- Surface capability coverage **by sector, by geography**, and other relevant dimensions.
- Incorporate **external research** (industry %, latest trends) to strengthen positioning.
- For capabilities the org hasn't actually delivered before, propose them as a **future plan**, clearly labeled as such — never presented as prior experience.

## 6. Deliverables

- Working prototype demonstrating the core workflow (target: within 24 hours of a build sprint).
- The pitch starter pack output (deck format: pptx/docs) plus the retrieval evidence behind it.
- A short demo and a one-page recommendation covering use, impact, and limitations.
- Source code, solution architecture, a scalability roadmap, and a pitch deck.

### Pitch deck structure (per stakeholder notes)
Problem statement (our understanding) → Capabilities → Stakeholders → Our approach → USP → Enablement → Where we've done it (proof points).

## 7. Data Sources

- RFP and requirements documents (input).
- Proposal and case-study library — **41 past proposals, 261 case studies/credentials** (real data, already available).
- Credentials and employee resumes — **30 employee resumes** (real data, already available).
- External research and market/industry trend data.

## 8. Out of Scope (for MVP)

- Polished, presentation-ready pptx styling (functional deck generation is in scope; design polish is not).
- Multi-tenant RBAC across multiple client organizations (single-org RBAC by user role is in scope).
- Continuous/live web monitoring — a single on-demand market-intel search pass is sufficient for MVP.
- The feedback/memory loop (section 9a below) — a post-MVP power-up, not part of the initial prototype.

## 9a. Power-Up: Feedback / Memory Loop (post-MVP)

To make the system improve over time rather than treating every RFP as a cold search, bid managers can mark which claims/case studies were kept vs. dropped in the final deck, and later record whether the pitch was won or lost. That signal feeds back into how the Credentials, Proposal, and Resume & SME search re-rank results for future, similar RFPs (by sector/client).

This strengthens the core value prop (faster, better-targeted starter packs) without weakening the must-haves — it only re-ranks among already-cited, real evidence, and never relaxes the "never invent" or source-citation requirements. It does add a dependency: someone has to actually close the loop (recording outcomes), and the org needs to agree on what counts as reliable signal (explicit bid-manager marks vs. inferred from deck edits).

## 9. Success Criteria

- Given a real, previously-unseen RFP, the system produces a starter pack where every claim about past work/expertise traces to a specific approved source document.
- Where no evidence exists, the system explicitly states the gap and (if applicable) proposes a future-scope angle instead of silently omitting it or fabricating one.
- A bid manager can go from RFP upload to a reviewable starter pack without manually searching the case-study/proposal/resume library themselves.
