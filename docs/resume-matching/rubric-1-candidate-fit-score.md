# Rubric 1 — Candidate Fit Score (0-100)

**Status:** reference material only. Not wired into `agent/app/apex/agents/resume/prompt.md` or any code. This expands the one-line scoring instruction already in `prompt.md` ("blend `sql_match_count`/`matched_skills` with your own judgment... into a single 0-100 Candidate Fit Score") into explicit, checkable bands, for a human reviewer grading either the agent's output or a candidate directly against [skills.md](./skills.md).

**Scope:** one candidate, against one RFP response area, for one RFP.

## Non-negotiable precondition (before scoring)

Do not assign any score above 0 unless the skills/certifications being credited actually appear in `matched_skills` / `matched_certifications` returned by `query_experts_sql` (or, for manual review, literally appear in the candidate's resume text). Scoring a candidate on a skill they don't have — even one that "seems likely" given their role title — is exactly the fabrication the project's "never invent" rule exists to prevent (`apex-backend/CLAUDE.md`). If `query_experts_sql` returns `[]` for this ask, the correct output is a gap, not a score.

## Scoring bands

| Score | Label | Criteria |
|---|---|---|
| 85–100 | Strong direct fit | Candidate has ≥3 matched skills/certifications that are direct hits (not adjacent) on the RFP area's [skills.md](./skills.md) row, AND role/seniority is consistent with the leadership demands of the ask (e.g. area 5's "Leadership & continuous improvement" wants a senior/lead title, not a QA-only role). |
| 65–84 | Good fit, one gap | ≥2 direct-hit matched skills, but either (a) only 1-2 matches rather than 3+, or (b) role/seniority is a modest mismatch (e.g. a mid-level contributor for a leadership-facing ask). |
| 40–64 | Partial / adjacent fit | Matches exist but are mostly adjacent rather than direct (e.g. `basic machine learning` credited toward "personalisation/decisioning" in area 3, per skills.md's explicit caveat), or only 1 direct-hit match exists. |
| 15–39 | Weak fit | Only tangential matches (e.g. a certification corroborates but no core skill matches), or the match count is driven by a vocabulary term that's only loosely related to this specific ask. |
| 0–14 | No real fit | `matched_skills`/`matched_certifications` is empty or contains nothing relevant to this RFP area. This should normally produce a `gap=true` report per `prompt.md`, not a near-zero numeric score standing in for a gap. |

## YOE-aware adjustment (specific experience vs. total tenure)

**Why this exists:** `matched_skills`/`sql_match_count` are presence-only (see [skills.md](./skills.md)'s "Years-of-experience signal" section) — they say a skill appears, not how long or how deeply the candidate has used it. Without an explicit adjustment, two candidates with the same `matched_skills` set would score identically even if one has done the specific work for years and the other for months. That's a real fit difference the base scoring bands above don't capture on their own.

**Precedence rule:** when the RFP's ask names a specific skill with an explicit YOE threshold (e.g. "5 years of Python"), **skill-specific relevant experience outweighs total career tenure.** A longer career does not substitute for shorter, less-relevant time on the specific skill the ask requires. Score the overlap between what's actually asked and what's actually evidenced — not the candidate's seniority in general.

**Worked example** (matches the precise scenario this rubric is meant to resolve — ask: "5 years of Python"):

| Candidate | Resume facts | Assessment | Score impact vs. base band |
|---|---|---|---|
| A | Total YOE: 5 (per the resume's opening sentence). `matched_skills` includes Python, but the resume's free text only ties ~2 years to Python-specific work (the rest of the 5 years is in a different domain/skill). | Does **not** meet the "5 years of Python" threshold — the total YOE figure does not transfer to the specific skill. Treat as partial fit: credit the skill match, but do not credit it as satisfying a 5-year threshold it doesn't actually meet. | One band lower than the base band the raw match alone would imply (e.g. a base "85–100" match drops to "65–84") — and the justification must say explicitly that total YOE ≠ skill-specific YOE here. |
| B | Total YOE: 4. `matched_skills` includes Python, and the resume's free text shows ~4 years of continuous, substantive Python work (i.e., most/all of the career is Python-specific). | **Closer** to meeting the intent of a "5 years of Python" ask than Candidate A, despite a lower total-YOE number, because the specific, relevant experience is deeper and more directly on-point. | Should **not** automatically be scored lower than Candidate A just because total YOE (4) is less than the threshold (5) or less than A's total (5) — score on the specific-skill depth, within the band justified by that depth (e.g. "65–84," reflecting "close but short of the literal 5-year bar"). |

Neither candidate should be scored in the 85–100 band here: Candidate A because the matched skill doesn't actually carry the years the ask requires, and Candidate B because the literal threshold (5 years) isn't met either — 4 years of focused, on-point work is a **good fit with a stated gap**, not a perfect one. The score must say which fact is doing the work: "4 years, but all of it directly on [skill]" is a different, better claim than "5 years total, only ~2 of it on [skill]," even though 4 < 5 numerically.

**How to apply this when the resume doesn't state a skill-specific duration at all** (the common case per [skills.md](./skills.md)): do not guess a figure. Score the skill as matched (per the base bands), but state in the justification that skill-specific duration is not stated in the source document — e.g. *"65 — Python is a confirmed matched skill (Resource-14.docx), but the resume does not state how many of the candidate's 6 total years were spent on Python specifically; scored as a confirmed-but-undated match, not assumed to meet a stated YOE threshold."* Inventing a duration the resume never states is the same fabrication risk the [non-negotiable precondition](#non-negotiable-precondition-before-scoring) above already prohibits for skills themselves.

## Required justification format

Every score must ship with exactly one sentence citing the **specific** matched skill(s)/certification(s) that justify it — mirroring `prompt.md`'s existing requirement. A justification that says "strong CRM background" without naming a vocabulary term fails this rubric even if the number looks reasonable.

**Passes:** *"82 — direct matches on Salesforce Marketing Cloud, Journey Builder and AMPscript, plus Salesforce Certified Marketing Cloud Administrator corroborating area 2 fit."*

**Fails:** *"82 — this candidate has strong Salesforce experience and seems like a great fit."* (no named vocabulary terms, can't be checked against `matched_skills`)

## Cross-candidate consistency check

When scoring multiple candidates for the same RFP area, the ranking implied by the scores must match the ranking implied by raw `sql_match_count` unless the written justification explicitly explains the override (e.g. seniority, a certification tie-breaker per [skills.md](./skills.md), or the YOE-aware adjustment above — lower total tenure with deeper skill-specific depth outranking higher total tenure with shallow skill-specific depth). An unexplained score inversion (fewer matched skills scoring higher, or lower total YOE scoring higher with no stated reason) is a rubric failure — re-check the reasoning or the score.
