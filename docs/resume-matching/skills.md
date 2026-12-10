# Skills Map — Resume & SME Matching for Request-for-Proposal-1.docx

**Status:** reference material only. Not wired into `agent/app/apex/agents/resume/prompt.md`, `agents.py`, `db.py`, or `vocab.py`. Nothing here changes runtime behavior — it's a human-readable map a bid manager or reviewer can use to sanity-check (or manually extend) what the Resume & SME agent should be finding, and why.

**Anchor RFP:** `agent/data/test-rfps/Request-for-Proposal-1.docx` — "CRM Email Delivery Service," a Leading Supermarket Retailer client, built on Salesforce Data 360 and Salesforce Marketing Cloud. This is the project's canonical end-to-end test RFP (see `docs/plan.md`).

**Vocabulary source:** every term below is pulled verbatim from `agent/app/apex/vocab.py` (`SKILLS` / `CERTIFICATIONS`) — the closed, controlled set actually extracted from the 30 real resumes in `agent/data/resumes/`. Nothing on this list is invented, per the project's non-negotiable "never invent" rule (see `apex-backend/CLAUDE.md`).

## How to read this

For each of the RFP's 6 response areas, this maps the client's ask to the controlled vocabulary terms a resume would need to carry to be a real match. This is the same shape of signal `query_experts_sql` returns (`matched_skills`, `matched_certifications`) — this file just makes the mapping explicit and reviewable ahead of/alongside any agent run, so a human can spot-check the agent's `sql_match_count` against expectation.

| RFP response area | Client's ask (verbatim intent) | Relevant controlled-vocabulary terms (`vocab.py`) |
|---|---|---|
| 1. Creative & email production | Email creative/copy/design, responsive email development, modular/reusable templates, dynamic/personalised content, QA/accessibility/brand consistency, email design system | `Figma`, `HTML`, `CSS`, `email QA` |
| 2. Data, campaign build & automation | Salesforce Data 360 and Marketing Cloud; Journey Builder, Automation Studio, Email Studio; data ingestion/prep/audience creation; SQL, AMPscript, dynamic content; behavioural triggers/multi-step journeys; segmentation/suppression/contact rules | `Salesforce Marketing Cloud`, `Data360`, `Journey Builder`, `AMPscript`, `SQL`, `Data Analysis` — certifications: `Salesforce Certified Marketing Cloud Administrator`, `Salesforce Certified Marketing Cloud Email Specialist`, `Salesforce Data Cloud Consultant` |
| 3. Personalisation & third-party integration | Integrating third-party data/tech into CRM (product feeds, recommendation engines, loyalty platforms, personalisation/decisioning, dynamic content services) | `Salesforce Marketing Cloud`, `AMPscript`, `Data360`, `basic machine learning` (decisioning/recommendation-adjacent — flag as adjacent, not a direct hit) |
| 4. Delivery model & SLAs | End-to-end process ownership (brief → creative/data → build → QA → approval → deployment → reporting), team/roles, governance, SLAs for simple vs. complex sends | `email QA`, `campaign reporting`, `push and email campaign reporting` — certification: `Certified Scrum Master` (delivery/process governance signal) |
| 5. Leadership & continuous improvement | Drive automation/reuse, increase Salesforce Data 360/Marketing Cloud adoption, more sophisticated personalisation/journeys, apply AI where it helps, bring cross-account innovation | `Salesforce Marketing Cloud`, `Data360`, `Journey Builder`, `basic machine learning` — any AWS/cloud or automation certification is a secondary leadership/seniority signal, not a direct topical match |
| 6. Measurement | Measure CRM effectiveness and service performance | `campaign reporting`, `push and email campaign reporting`, `Data Analysis`, `Tableau`, `Power BI`, `Looker Studio` |

## Years-of-experience (YOE) signal — where it lives, and where it doesn't

`query_experts_sql` / `matched_skills` / `matched_certifications` are **presence-only** signals — `vocab.py`'s controlled vocabulary has no YOE field, and the SQL array-overlap match (`db.py`) cannot distinguish a candidate who has used a skill for 6 months from one who has used it for 6 years. Checked directly against the real resume text (`agent/data/resumes/Resource-1.docx`, `-5.docx`, `-12.docx`, `-20.docx`):

- Every resume opens with one free-text sentence stating a **total** YOE figure, scoped to a domain, not a specific skill — e.g. *"With 5+ years of experience in marketing campaign analytics..."* (Resource-1), *"With 8 years of experience in marketing campaign operations..."* (Resource-12). This is a **career/domain** YOE, not a per-skill YOE.
- The `SKILLS` section itself is a flat, undated list (e.g. Resource-1: *"AI & Data: SQL, Python, Data360, basic machine learning"*) — it never states how long the candidate has used any individual skill in that list.
- `PROJECTS`/`KEY EXPERTISE` free text occasionally implies how central a specific skill was (e.g. a project built entirely around one platform), but this is inconsistent across resumes and is **not** a reliable, extractable YOE-per-skill figure — don't treat project prominence as a stated number of years.

**Rule when an RFP specifies a minimum YOE for a specific skill** (e.g. "5 years of Python," rather than this project's actual RFP-1 asks, which don't specify numeric YOE thresholds): treat the opening sentence's total YOE and any individual skill as **two separate, non-substitutable facts**. Do not assume a skill in the flat `SKILLS` list has been practiced for the candidate's full total YOE — that is an invented fact the resume never states. If the resume's free text doesn't explicitly tie a duration to that specific skill, the correct extraction is "total YOE: N (domain: X); skill-specific YOE: not stated" — not "N years of [skill]." See [Rubric 1](./rubric-1-candidate-fit-score.md)'s "YOE-aware adjustment" section for how this feeds the fit score.

## Notes for whoever uses this

- **`SMS and push messaging` / `SMS`** appear in the vocabulary but are not asked for anywhere in RFP-1 (email-only scope) — do not credit a candidate extra fit for these against this RFP; they'd matter for a multi-channel RFP, not this one.
- **No direct vocabulary term exists** for "product feeds," "recommendation engines," or "loyalty platforms" (RFP area 3) — if `query_experts_sql` returns nothing for that ask, that is a real gap, not a tooling failure. Per `apex-backend/CLAUDE.md`'s non-negotiable rules, this should surface as an explicit gap (and, if applicable, a future-scope angle) — never be papered over by stretching an adjacent skill like `basic machine learning` into a direct claim.
- **Certifications are a tie-breaker, not a primary signal** — RFP-1 doesn't ask for certifications explicitly, but `Salesforce Certified Marketing Cloud Administrator/Email Specialist` and `Salesforce Data Cloud Consultant` corroborate area 2 and should raise confidence in a borderline fit score, per the blended scoring approach already described in `agents/resume/prompt.md`.
- This map is specific to RFP-1. If the same exercise is repeated for `Request-for-Proposal-2..5.docx`, the right-hand column needs to be re-derived from that RFP's actual asks against the same closed vocabulary — don't reuse this table for a different RFP without re-checking it.
