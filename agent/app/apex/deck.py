"""Deck & Narrative Synthesizer: structured pitch JSON -> .pptx.

Stand-in for `generate_pptx_deck` via AgentCore Code Interpreter (architecture.md)
— builds the deck with python-pptx directly in-process instead of a sandboxed
Code Interpreter call, since the library and generated output are the same
either way; swapping to Code Interpreter later is an execution-environment
change, not a deck-structure change.

Slide order matches PRD.md's pitch deck structure: Problem statement -> Capabilities
-> Stakeholders -> Our approach -> USP -> Enablement -> Where we've done it (proof points).

Generated decks are also uploaded to the APEX artifacts S3 bucket
(s3://apex-artifacts-<account-id>/decks/<session_id>/...) so the UI's
GET /pitch-packs/{session_id}/deck endpoint can serve a presigned URL instead
of depending on local disk — see api.py and docs/plan.md Phase 5.
"""
import os
import time

import boto3
from pptx import Presentation
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Pt

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
OUTPUT_DIR = os.path.join(DATA_DIR, "output")

# A slide's placeholder autofit (MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE) only
# recomputes the next time PowerPoint *opens* the file, not at save time —
# so a manual, bullet-count-based font size is still needed for the deck to
# look right on first open in any renderer (PowerPoint, Keynote, Google
# Slides, LibreOffice).
MAX_BULLETS_PER_SLIDE = 6
MAX_TITLE_CHARS = 90


def _font_size_for_bullet_count(n: int) -> int:
    if n <= 3:
        return 24
    if n <= 6:
        return 20
    if n <= 9:
        return 16
    return 13


def _truncate_title(text: str, max_chars: int = MAX_TITLE_CHARS) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"

ARTIFACTS_BUCKET = os.environ.get("APEX_ARTIFACTS_BUCKET")

_s3 = None


def _s3_client():
    global _s3
    if _s3 is None:
        _s3 = boto3.client("s3")
    return _s3


def upload_deck_to_s3(local_path: str, session_id: str) -> str | None:
    """Uploads to decks/<session_id>/<filename>. Returns the S3 key, or None if
    APEX_ARTIFACTS_BUCKET isn't configured (local-only dev) — never raises, since
    a missing bucket shouldn't block deck delivery."""
    if not ARTIFACTS_BUCKET:
        return None
    key = f"decks/{session_id}/{os.path.basename(local_path)}"
    try:
        _s3_client().upload_file(local_path, ARTIFACTS_BUCKET, key)
    except Exception:
        return None
    return key


def _add_bullet_slide(prs: Presentation, title: str, bullets: list[str]):
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = _truncate_title(title)
    body = slide.placeholders[1].text_frame
    body.clear()
    body.word_wrap = True
    body.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
    font_size = Pt(_font_size_for_bullet_count(len(bullets) or 1))
    if not bullets:
        body.text = "(no content)"
        body.paragraphs[0].font.size = font_size
        return slide
    body.text = bullets[0]
    body.paragraphs[0].font.size = font_size
    for b in bullets[1:]:
        p = body.add_paragraph()
        p.text = b
        p.level = 0
        p.font.size = font_size
    return slide


def _add_bullet_slides_chunked(prs: Presentation, title: str, bullets: list[str]):
    """Splits `bullets` into MAX_BULLETS_PER_SLIDE-sized chunks, one slide per
    chunk, titled "<title> (cont. N)" past the first — avoids the cramped,
    overlapping text that an unbounded bullet count produced."""
    if len(bullets) <= MAX_BULLETS_PER_SLIDE:
        _add_bullet_slide(prs, title, bullets)
        return
    for i in range(0, len(bullets), MAX_BULLETS_PER_SLIDE):
        chunk = bullets[i : i + MAX_BULLETS_PER_SLIDE]
        chunk_title = title if i == 0 else f"{title} (cont. {i // MAX_BULLETS_PER_SLIDE + 1})"
        _add_bullet_slide(prs, chunk_title, chunk)


def build_deck(
    problem_statement: str,
    capabilities: list[str],
    stakeholders: list[str],
    approach: str,
    usp: str,
    enablement: str,
    proof_points: list[dict],
    deck_title: str = "APEX — Agentic Pitch & Evidence eXtractor",
    output_dir: str = OUTPUT_DIR,
    session_id: str | None = None,
) -> dict:
    """proof_points: [{"ask": str, "classification": str, "evidence": [{"source", "client", "statement"}]}]

    Every proof point's evidence must already be gate-verified by the caller
    (gate.verify_and_score) — this function renders what it's given, it does
    not re-check citations itself.

    Returns {"local_path": str, "s3_key": str | None} — s3_key is None when
    APEX_ARTIFACTS_BUCKET isn't configured (local-only dev).
    """
    prs = Presentation()

    title_slide = prs.slides.add_slide(prs.slide_layouts[0])
    title_slide.shapes.title.text = _truncate_title(deck_title)
    title_slide.placeholders[1].text = "Sourced, cited, gap-aware pitch starter — every claim traceable to an approved source"

    _add_bullet_slide(prs, "Problem Statement (Our Understanding)", [problem_statement])
    _add_bullet_slide(prs, "Capabilities", capabilities)
    _add_bullet_slide(prs, "Stakeholders", stakeholders)
    _add_bullet_slide(prs, "Our Approach", [approach])
    _add_bullet_slide(prs, "USP", [usp])
    _add_bullet_slide(prs, "Enablement", [enablement])

    for pp in proof_points:
        bullets = [f"Classification: {pp['classification']}"]
        for ev in pp.get("evidence", []):
            cite = f"{ev['source']}" + (f" ({ev['client']})" if ev.get("client") else "")
            bullets.append(f"{ev['statement']} — [{cite}]")
        if not pp.get("evidence"):
            bullets.append("GAP: no verified evidence found for this ask — propose as future scope.")
        _add_bullet_slides_chunked(prs, f"Where We've Done It: {pp['ask']}", bullets)

    os.makedirs(output_dir, exist_ok=True)
    fname = f"pitch-pack-{int(time.time())}.pptx"
    path = os.path.join(output_dir, fname)
    prs.save(path)

    s3_key = upload_deck_to_s3(path, session_id) if session_id else None
    return {"local_path": path, "s3_key": s3_key}
