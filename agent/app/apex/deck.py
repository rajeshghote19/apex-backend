"""Deck & Narrative Synthesizer: structured pitch JSON -> .pptx.

Stand-in for `generate_pptx_deck` via AgentCore Code Interpreter (architecture.md)
— builds the deck with python-pptx directly in-process instead of a sandboxed
Code Interpreter call, since the library and generated output are the same
either way; swapping to Code Interpreter later is an execution-environment
change, not a deck-structure change.

Slide order matches PRD.md's pitch deck structure: Problem statement -> Capabilities
-> Stakeholders -> Our approach -> USP -> Enablement -> Where we've done it (proof points).
"""
import os
import time

from pptx import Presentation
from pptx.util import Inches, Pt

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
OUTPUT_DIR = os.path.join(DATA_DIR, "output")


def _add_bullet_slide(prs: Presentation, title: str, bullets: list[str]):
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = title
    body = slide.placeholders[1].text_frame
    body.clear()
    if not bullets:
        body.text = "(no content)"
        return slide
    body.text = bullets[0]
    for b in bullets[1:]:
        p = body.add_paragraph()
        p.text = b
        p.level = 0
    return slide


def build_deck(
    problem_statement: str,
    capabilities: list[str],
    stakeholders: list[str],
    approach: str,
    usp: str,
    enablement: str,
    proof_points: list[dict],
    deck_title: str = "Proposal Headstart — Pitch Starter Pack",
    output_dir: str = OUTPUT_DIR,
) -> str:
    """proof_points: [{"ask": str, "classification": str, "evidence": [{"source", "client", "statement"}]}]

    Every proof point's evidence must already be gate-verified by the caller
    (gate.verify_and_score) — this function renders what it's given, it does
    not re-check citations itself.
    """
    prs = Presentation()

    title_slide = prs.slides.add_slide(prs.slide_layouts[0])
    title_slide.shapes.title.text = deck_title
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
        _add_bullet_slide(prs, f"Where We've Done It: {pp['ask']}", bullets)

    os.makedirs(output_dir, exist_ok=True)
    fname = f"pitch-pack-{int(time.time())}.pptx"
    path = os.path.join(output_dir, fname)
    prs.save(path)
    return path
