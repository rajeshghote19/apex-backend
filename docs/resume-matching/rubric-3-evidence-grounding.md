# Rubric 3 — Evidence & Citation Grounding

**Status:** reference material only. Not wired into `gate.py`, `check_grounding`, or any code. This is a reviewer-facing checklist version of the same guarantees `apex-backend/CLAUDE.md` and the Deterministic Verification & Scoring Gate (`architecture.md` §2) already enforce in code — use it to audit a candidate-matching or starter-pack output by hand, independent of whether the Gate ran.

**Scope:** every factual claim made about a candidate's experience, skills, or certifications in a resume-matching output for a given RFP.

## Pass/fail checklist (apply to every claim)

| # | Check | Pass condition | Fail condition |
|---|---|---|---|
| 1 | **Source exists** | The claim names a real `source` filename from `agent/data/resumes/` (e.g. `Resource-14.docx`) that actually exists. | The claim has no named source, or names a file that doesn't exist in the resume library. |
| 2 | **Skill/certification is real** | Every skill or certification attributed to the candidate appears verbatim in [vocab.py](../../agent/app/apex/vocab.py)'s `SKILLS`/`CERTIFICATIONS` set AND in that candidate's `matched_skills`/`matched_certifications` from `query_experts_sql`. | A skill is inferred from job title, years of experience, or "similar roles typically have X" rather than being an actual matched term. |
| 3 | **Candidate identity is traceable** | The claim is keyed by `(source, name)` exactly as `EvidenceRegistry` requires per `prompt.md` — a real candidate name, not null, not a placeholder. | `client`/`name` field is null, generic ("the candidate"), or doesn't match the real name on the named source document. |
| 4 | **No invented prior work** | Claims about what the candidate has "delivered before" trace to the resume's actual content — not to a plausible-sounding capability the org wants to pitch. | A capability is described as prior experience when it should be labeled future scope per PRD.md §5 ("for capabilities the org hasn't actually delivered before, propose them as a future plan... never presented as prior experience"). |
| 5 | **Gaps are explicit, not silent** | Where `query_experts_sql` returned `[]` for an ask, the output explicitly states "no matching candidate found" (or equivalent) rather than omitting that ask entirely or quietly reusing an unrelated candidate. | The ask disappears from the output with no explanation, or a weak/unrelated match is presented without flagging the mismatch. |
| 6 | **RBAC boundary respected** | Any candidate data surfaced was retrievable under the requesting user's role in the first place. | A candidate or detail appears that should have been excluded pre-retrieval for this role (post-hoc redaction doesn't cure this — see `apex-backend/CLAUDE.md`'s "RBAC is pre-retrieval, not post-filter"). |

## Scoring the output as a whole

- **Grounded (pass):** every claim in the output passes checks 1-4, every real gap is flagged per check 5, and check 6 holds. This is the only state in which the output can be handed to a bid manager as-is.
- **Needs correction:** one or more individual claims fail 1-4, but the overall structure is sound (sources/names mostly present, gaps mostly flagged). Fix the specific failing claims; don't discard the whole output.
- **Reject and re-run:** systemic failure — e.g. multiple invented skills, or gaps silently dropped rather than flagged. This indicates the underlying agent run (not just one claim) is unreliable for this RFP and should be re-run rather than hand-patched.

## Spot-check procedure

For any output being graded against this rubric, pull at least 3 claims at random and manually re-open the named source `.docx` in `agent/data/resumes/` to confirm the skill/certification text is actually present. This rubric is about catching plausible-but-false claims — a skill that "sounds right" for the role is exactly the failure mode checks 2 and 4 exist to catch, and that only surfaces by checking the primary source, not by re-reading the agent's own output.
