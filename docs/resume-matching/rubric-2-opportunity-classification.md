# Rubric 2 — Opportunity Classification (Quick Win / High Effort / Low Effort)

**Status:** reference material only. Not wired into `gate.py` or any code. PRD.md §5 requires each RFP opportunity area be classified as **Quick Win**, **High Effort**, or **Low Effort**; `architecture.md` assigns that computation to the deterministic Verification & Scoring Gate, not an LLM. This rubric gives the explicit decision criteria a reviewer can use to check the Gate's classification (or classify manually) per RFP response area.

**Scope:** one RFP response area (e.g. one of RFP-1's 6 numbered sections), using the evidence already gathered for it — resume matches ([skills.md](./skills.md) / rubric 1), case studies, proposals, and any explicit gaps.

## Classification criteria

| Classification | Criteria (all must hold) |
|---|---|
| **Quick Win** | (a) At least one candidate scores ≥65 on [rubric 1](./rubric-1-candidate-fit-score.md) for this area, AND (b) at least one directly-cited case study/proposal exists for this area with no gap flagged, AND (c) the ask itself doesn't require new tooling/process the org hasn't delivered before (e.g. RFP-1 area 2 — Salesforce Data 360/Marketing Cloud — where multiple resumes hold direct certifications). |
| **Low Effort** | Evidence exists (candidate and/or case study match) but is thinner than Quick Win — e.g. only one weak signal (rubric 1 score 40-64), or evidence exists for part of the ask but not all of it. Effort here is about *closing a documentation/packaging gap in the pitch*, not about the org needing to build new capability. |
| **High Effort** | Either (a) no case study/proposal evidence exists and candidate fit scores are all below 40 (per rubric 1) for this area, requiring the future-scope path per PRD.md §5's "edge case — no matching work experience," or (b) the ask explicitly requires combining disparate capabilities that have never been delivered together before (e.g. RFP-1 area 3's third-party decisioning/recommendation integration, which [skills.md](./skills.md) already flags as having no direct vocabulary match). |

## Decision checklist (apply per RFP area, in order)

1. Pull every candidate's rubric-1 score and every case-study/proposal citation already gathered for this area.
2. If **zero** evidence sources exist (no candidate ≥15, no cited case study) → **High Effort**, and this area must also carry an explicit gap statement (never silently dropped — PRD.md §4 "Must-Haves").
3. If evidence exists but is capped at rubric-1 scores of 40-64 and/or only partial case-study coverage → **Low Effort**.
4. If evidence is strong (≥65 candidate fit AND a clean case-study citation) → **Quick Win**.
5. Record which specific evidence (candidate name + source doc, or case study filename) drove the classification — a classification with no cited evidence behind it fails this rubric, since it can't be distinguished from a guess.

## Common misclassification failure modes to check for

- **Confusing "Low Effort" with "no effort needed."** Low Effort still requires real, cited evidence — it is not a default bucket for anything that isn't obviously High Effort.
- **Marking an area Quick Win on certification strength alone**, with no actual skill match. Per [rubric 1](./rubric-1-candidate-fit-score.md), certifications are a tie-breaker, not a primary signal — a Quick Win classification resting only on certifications should be downgraded to Low Effort.
- **Marking an area High Effort when evidence actually exists but is scattered across multiple weaker matches.** Check whether combining 2+ Low-Effort-grade matches into one area's picture should actually net out to Low Effort rather than High Effort — High Effort should be reserved for genuine capability gaps, not fragmentation of real evidence.
