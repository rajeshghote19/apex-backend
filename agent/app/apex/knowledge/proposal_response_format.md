# Proposal Response Format Guideline

Derived from a full structural analysis of all 41 real files in
`s3://rfp-db-nxt/Proposal Responses/` (`ProposalResponse-1.docx` … `-41.docx`,
synced locally to `agent/data/proposals/`). This is a closed-form, rigid
format with **zero exceptions** across all 41 source documents — every rule
below was mechanically verified against every file, not sampled.

**Why this file exists:** so the agent/dev don't have to re-download and
re-parse the 41-file knowledge bank to rediscover this structure on every
request. Read this file instead. If the source library changes (more
proposals added), re-verify against `references/analysis-notes.md`-style
spot checks before trusting this doc blindly — see "Revalidation" at the
bottom.

A ready-to-open style skeleton with the exact Word styles already applied
lives next to this file: [`proposal_response_template.docx`](./proposal_response_template.docx).

## Document skeleton (top to bottom)

```
Title                              <- paragraph style "Title"
Normal (1 paragraph)               <- intro/scope sentence(s), no heading
Heading 1: "Overview"              <- always empty — no body text under it
Table (3 cols: Client | Case study | Function)   <- the Overview's real content
Heading 1: <Category A>
  Heading 2: <Case study 1 title>
    Normal: "Client: <anonymized descriptor>"
    Normal: "Challenge: <problem statement>"
    Normal: "Approach:"
      List Bullet (2-5 items)
    Normal: "Impact:"
      List Bullet (1-5 items)
  Heading 2: <Case study 2 title>
    ... same 4-block pattern ...
Heading 1: <Category B>
  Heading 2: <Case study N>
    ... same 4-block pattern ...
```

Nothing follows the last case study — no closing/appendix section.

## 1. Title

Paragraph style `Title`. Title-Case, names the engagement type, usually
ends in "Proposal", "Scope", "Brief", or a descriptive noun phrase (e.g.
*"Regional CRM and Creative Engagement Proposal"*, *"Marketing Platform
Licensing and Support Services"*, *"Platform Support Requirements
Questionnaire"*).

## 2. Intro paragraph

Exactly one `Normal` paragraph, no heading above it, 1–3 sentences. States
what the document covers at a scope level (not case-study level) — e.g.
*"This proposal covers licensing, billing, operations and support, and
optional professional services for Adobe Campaign Standard and Adobe
Journey Optimizer."*

## 3. "Overview" section = the summary table, not prose

`Heading 1` literally titled **"Overview"**. In all 41 files this heading
has **no body paragraphs** — the table immediately following it *is* the
overview. Do not write prose under "Overview"; populate the table instead.

### The table

- Exactly one table, 3 columns, header row `Client | Case study | Function`.
- One data row per `Heading 2` case-study subsection in the whole document,
  **in the same order the subsections appear later**.
- Column values are never independently authored — they are mechanically
  derived from the case-study blocks below:
  - `Case study` = the exact `Heading 2` text.
  - `Function` = the exact `Heading 1` category text the subsection sits under.
  - `Client` = the exact value from that subsection's `Client:` line.
- Verified across all 41 files / 192 case-study rows: 0 mismatches between
  table rows and their source subsections.

## 4. Category taxonomy (`Heading 1`, closed set)

Every `Heading 1` after "Overview" is one of exactly these six values.
**Never invent a new category** — if a case study doesn't obviously fit,
pick the closest one below (judgment calls observed in the real data are
noted).

| Category | What goes here (observed usage) |
|---|---|
| **Customer and Marketing** | CRM/lifecycle strategy, personalization, loyalty programs, creative production/intelligence, personas/segmentation, campaign strategy and journeys. |
| **Digital** | Platform integration & governance (Adobe/Salesforce/etc.), licensing & billing management, support/maintenance/patching, measurement & attribution, campaign execution tooling (email, WhatsApp), analytics & reporting/dashboards. |
| **Sales and Operations** | Delivery/operating model & governance, campaign execution management across markets, forecasting, managed-service takeovers, SLAs for day-to-day ops. |
| **Center of Excellence** | Strategic/COE-level operating model and governance, predictive analytics programs, test-and-learn optimization, deliverability protection & QA. |
| **Product and Pricing** | Commercial/pricing structures, rate cards, reward/earn economics redesign, discovery-phase-then-pricing models. |
| **Other** | Catch-all for commercial/operating-model/partnership structures that don't cleanly fit the above — modular commercial structures, standalone SLA sections, platform discovery/selection, shared-investment partnership models, phased efficiency/team plans. |

A document can have one category or several; categories appear in no fixed
order relative to each other (order follows narrative flow of the specific
proposal).

## 5. Case study subsection (`Heading 2`)

Title-Case, outcome/initiative-oriented name — not generic ("Six-Week
Journey Redesign for a Core Persona", not "CRM Improvement"). One `Heading
2` = one citable case study.

Each subsection has **exactly four blocks, always in this order, always
with this literal label prefix** (verified: 192/192 subsections across all
41 files follow this with zero deviation):

1. `Client: <anonymized descriptor>` — one line. Never a real company name
   — always an anonymized descriptor pattern, e.g. *"a Leading Enterprise
   Client"*, *"a Global Beverage Brand"*, *"a Global Consumer Electronics
   Manufacturer"*. (The real source library has no real client names at
   all — confirmed separately in `rbac.py`'s audit of 296 distinct
   `client` values.)
2. `Challenge: <1-3 sentence problem statement>` — the client's pain point,
   in plain prose, no bullets.
3. `Approach:` on its own line, followed by 2-5 `List Bullet` paragraphs —
   concrete actions/mechanisms, not vague claims.
4. `Impact:` on its own line, followed by 1-5 `List Bullet` paragraphs —
   outcomes; quantify with a real metric when the evidence has one (e.g.
   "30%+ reduction in production costs"), otherwise state the qualitative
   outcome plainly. Never invent a number that isn't in the source evidence.

## 6. Non-negotiables when generating a new report in this format

These mirror `CLAUDE.md`'s project-wide rules and are not special to this
template — stated here because template-filling can tempt a generator to
"smooth over" a gap by inventing plausible-looking content:

- Every `Client:` / `Challenge:` / `Approach:` / `Impact:` block must trace
  to real, gate-verified evidence (a real case study, credential, or
  proposal chunk already returned by retrieval this session) — never
  fabricated to make a category look fuller.
- If no real evidence exists for a given ask, do **not** force a case-study
  block into this format. Follow the existing gap-handling pattern instead
  (state the gap explicitly; optionally propose a clearly-labeled
  future-scope angle) rather than padding the Overview table with an
  unsupported row.
- `Client:` values must follow the anonymized-descriptor convention above,
  even when the real client name is known from the source doc's metadata.
- The Overview table is generated *from* the finished list of case-study
  blocks, never authored separately — build the category/case-study
  content first, then derive the table mechanically (see §3) so the two
  can never drift out of sync.

## Revalidation

If more files are added to `s3://rfp-db-nxt/Proposal Responses/` later,
spot-check a handful of the new files against §3–§5 above (table/subsection
row-count match, 4-block order, category taxonomy membership) before
continuing to trust this doc as authoritative — it was derived from exactly
41 files as of 2026-12-11.
