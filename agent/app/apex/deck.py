"""Deck & Narrative Synthesizer: structured pitch JSON -> .pptx and .pdf.

Renders the final deliverable in the real proposal-response format captured
in `knowledge/proposal_response_format.md` (derived from all 41 real files
in `s3://rfp-db-nxt/Proposal Responses/`) instead of PRD.md's original
generic pitch outline — Title -> intro -> Executive Summary -> "Overview"
index table -> one H1 per classification "category" -> one H2 case study
per ask, each a literal Client/Challenge/Approach/Impact block. See
`knowledge/proposal_response_format.md` for the full spec and the
non-negotiables (never invent a client/challenge/approach/impact that
doesn't trace to real, gate-verified evidence).

Best-effort mapping onto today's data (bid-manager decision, 2026-12-11):
real case studies in the knowledge bank carry a `Function` category
(Customer and Marketing / Digital / ...) that nothing in this pipeline's
evidence currently captures, so H1 "category" sections use the one real
categorical axis APEX does have — gate.py's Quick Win / Low Effort / High
Effort / GAP classification — instead of that six-value taxonomy. Challenge
is the ask itself; Approach is the cited evidence statement(s); Impact is
whichever cited statements are quantified (contain a digit), falling back
to a classification-based summary when none are.

Both formats are generated on every call — the bid manager picks PPT or
PDF at download time (api.py's GET /pitch-packs/{id}/report?format=).

Generated reports are also uploaded to the APEX artifacts S3 bucket
(s3://apex-artifacts-<account-id>/reports/<session_id>/...) so the UI's
report-download endpoint can serve a presigned URL instead of depending on
local disk — see api.py and docs/plan.md Phase 5/9.
"""
import os
import re
import time

import boto3
from pptx import Presentation
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Inches, Pt
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
OUTPUT_DIR = os.path.join(DATA_DIR, "output")

# A slide's placeholder autofit (MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE) only
# recomputes the next time PowerPoint *opens* the file, not at save time —
# so a manual, bullet-count-based font size is still needed for the deck to
# look right on first open in any renderer (PowerPoint, Keynote, Google
# Slides, LibreOffice).
MAX_BULLETS_PER_SLIDE = 6
MAX_TITLE_CHARS = 90

# Fixed display order for the H1 "category" sections — mirrors gate.py's
# classification values; GAP rows get a plain-language label since "GAP" on
# its own means nothing to a bid manager reading the report.
_CATEGORY_ORDER = ["Quick Win", "Low Effort", "High Effort", "GAP"]
_CATEGORY_LABEL = {"GAP": "Future Scope (Gaps)"}
_HAS_DIGIT = re.compile(r"\d")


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


def upload_report_to_s3(local_path: str, session_id: str) -> str | None:
    """Uploads to reports/<session_id>/<filename>. Returns the S3 key, or None
    if APEX_ARTIFACTS_BUCKET isn't configured (local-only dev) — never raises,
    since a missing bucket shouldn't block report delivery."""
    if not ARTIFACTS_BUCKET:
        return None
    key = f"reports/{session_id}/{os.path.basename(local_path)}"
    try:
        _s3_client().upload_file(local_path, ARTIFACTS_BUCKET, key)
    except Exception:
        return None
    return key


def _cite(ev: dict) -> str:
    cite = f"{ev['source']}" + (f" ({ev['client']})" if ev.get("client") else "")
    return f"{ev['statement']} — [{cite}]"


def _case_study_from_proof_point(pp: dict) -> dict:
    """Maps one verified proof point onto the Client/Challenge/Approach/Impact
    block shape — see this module's docstring for the mapping rules. Never
    fabricates a client, outcome, or metric that isn't in `pp['evidence']`."""
    evidence = pp.get("evidence", [])
    challenge = pp["ask"]

    if not evidence:
        return {
            "title": pp["ask"],
            "client": "Not available — no verified evidence for this ask",
            "challenge": challenge,
            "approach": ["No verified case study or proposal evidence was found for this ask."],
            "impact": ["GAP: propose as future scope rather than citing unverified prior work."],
        }

    clients = []
    for ev in evidence:
        c = ev.get("client")
        if c and c not in clients:
            clients.append(c)
    client_val = "; ".join(clients) if clients else "Not specified in cited evidence"

    approach = [_cite(ev) for ev in evidence]
    quantified = [ev["statement"] for ev in evidence if _HAS_DIGIT.search(ev["statement"])]
    impact = quantified or [
        f"Classification: {pp['classification']} (based on {len(evidence)} verified source(s))."
    ]

    return {
        "title": pp["ask"],
        "client": client_val,
        "challenge": challenge,
        "approach": approach,
        "impact": impact,
    }


def _group_by_category(proof_points: list[dict]) -> list[tuple[str, list[dict]]]:
    """Buckets case studies by classification, in the fixed display order,
    skipping empty buckets. Returns [(category_label, [case_study, ...])]."""
    buckets: dict[str, list[dict]] = {key: [] for key in _CATEGORY_ORDER}
    for pp in proof_points:
        key = "GAP" if pp["classification"].startswith("GAP") else pp["classification"]
        buckets.setdefault(key, [])
        buckets[key].append(_case_study_from_proof_point(pp))
    return [
        (_CATEGORY_LABEL.get(key, key), buckets[key])
        for key in _CATEGORY_ORDER
        if buckets.get(key)
    ]


def _overview_rows(sections: list[tuple[str, list[dict]]]) -> list[tuple[str, str, str]]:
    return [
        (cs["client"], cs["title"], category)
        for category, case_studies in sections
        for cs in case_studies
    ]


# ---------------------------------------------------------------------------
# PPTX rendering
# ---------------------------------------------------------------------------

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


def _add_overview_table_slide(prs: Presentation, rows: list[tuple[str, str, str]]):
    slide = prs.slides.add_slide(prs.slide_layouts[5])  # title-only layout
    slide.shapes.title.text = "Overview"
    n_rows = len(rows) + 1
    table_shape = slide.shapes.add_table(
        n_rows, 3, Inches(0.5), Inches(1.4), Inches(9), Inches(0.4 * n_rows)
    )
    table = table_shape.table
    for col, header in enumerate(["Client", "Case study", "Function"]):
        table.cell(0, col).text = header
    for r, (client, case_study, function) in enumerate(rows, start=1):
        table.cell(r, 0).text = client
        table.cell(r, 1).text = case_study
        table.cell(r, 2).text = function
    for row in table.rows:
        for cell in row.cells:
            for p in cell.text_frame.paragraphs:
                p.font.size = Pt(11)


def _render_pptx(deck_title: str, intro: str, exec_summary: list[str],
                  sections: list[tuple[str, list[dict]]], output_dir: str) -> str:
    prs = Presentation()

    title_slide = prs.slides.add_slide(prs.slide_layouts[0])
    title_slide.shapes.title.text = _truncate_title(deck_title)
    title_slide.placeholders[1].text = intro

    if exec_summary:
        _add_bullet_slides_chunked(prs, "Executive Summary", exec_summary)

    _add_overview_table_slide(prs, _overview_rows(sections))

    for category, case_studies in sections:
        _add_bullet_slide(prs, category, [cs["title"] for cs in case_studies])
        for cs in case_studies:
            bullets = [f"Client: {cs['client']}", f"Challenge: {cs['challenge']}", "Approach:"]
            bullets += [f"• {b}" for b in cs["approach"]]
            bullets.append("Impact:")
            bullets += [f"• {b}" for b in cs["impact"]]
            _add_bullet_slides_chunked(prs, cs["title"], bullets)

    os.makedirs(output_dir, exist_ok=True)
    fname = f"pitch-pack-{int(time.time())}.pptx"
    path = os.path.join(output_dir, fname)
    prs.save(path)
    return path


# ---------------------------------------------------------------------------
# PDF rendering
# ---------------------------------------------------------------------------

def _pdf_styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle("APEXTitle", parent=styles["Title"], fontSize=22, spaceAfter=14))
    styles.add(ParagraphStyle("APEXH1", parent=styles["Heading1"], spaceBefore=18, spaceAfter=8))
    styles.add(ParagraphStyle("APEXH2", parent=styles["Heading2"], spaceBefore=12, spaceAfter=6))
    styles.add(ParagraphStyle("APEXLabel", parent=styles["Normal"], spaceBefore=4, spaceAfter=2,
                               fontName="Helvetica-Bold"))
    return styles


def _render_pdf(deck_title: str, intro: str, exec_summary: list[str],
                 sections: list[tuple[str, list[dict]]], output_dir: str) -> str:
    os.makedirs(output_dir, exist_ok=True)
    fname = f"pitch-pack-{int(time.time())}.pdf"
    path = os.path.join(output_dir, fname)

    styles = _pdf_styles()
    doc = SimpleDocTemplate(path, pagesize=LETTER, topMargin=0.75 * inch, bottomMargin=0.75 * inch)
    flow = [Paragraph(deck_title, styles["APEXTitle"]), Paragraph(intro, styles["Normal"]), Spacer(1, 10)]

    if exec_summary:
        flow.append(Paragraph("Executive Summary", styles["APEXH1"]))
        flow.append(ListFlowable(
            [ListItem(Paragraph(b, styles["Normal"])) for b in exec_summary], bulletType="bullet"
        ))

    flow.append(Paragraph("Overview", styles["APEXH1"]))
    rows = [["Client", "Case study", "Function"]] + [list(r) for r in _overview_rows(sections)]
    table = Table(rows, colWidths=[1.8 * inch, 3.2 * inch, 1.5 * inch], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
    ]))
    flow.append(table)

    for category, case_studies in sections:
        flow.append(Paragraph(category, styles["APEXH1"]))
        for cs in case_studies:
            flow.append(Paragraph(cs["title"], styles["APEXH2"]))
            flow.append(Paragraph(f"Client: {cs['client']}", styles["Normal"]))
            flow.append(Paragraph(f"Challenge: {cs['challenge']}", styles["Normal"]))
            flow.append(Paragraph("Approach:", styles["APEXLabel"]))
            flow.append(ListFlowable(
                [ListItem(Paragraph(b, styles["Normal"])) for b in cs["approach"]], bulletType="bullet"
            ))
            flow.append(Paragraph("Impact:", styles["APEXLabel"]))
            flow.append(ListFlowable(
                [ListItem(Paragraph(b, styles["Normal"])) for b in cs["impact"]], bulletType="bullet"
            ))
            flow.append(Spacer(1, 6))

    doc.build(flow)
    return path


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def build_report(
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

    Renders the real proposal-response format (see this module's docstring)
    in both .pptx and .pdf — the bid manager picks the format to download at
    request time, so both are always produced from the same content.

    Returns {"pptx_path", "pdf_path", "pptx_s3_key", "pdf_s3_key"} — the
    *_s3_key fields are None when APEX_ARTIFACTS_BUCKET isn't configured
    (local-only dev).
    """
    exec_summary = [f"Our Approach: {approach}", f"USP: {usp}", f"Enablement: {enablement}"]
    exec_summary += [f"Capability: {c}" for c in capabilities]
    exec_summary += [f"Stakeholder: {s}" for s in stakeholders]

    sections = _group_by_category(proof_points)

    pptx_path = _render_pptx(deck_title, problem_statement, exec_summary, sections, output_dir)
    pdf_path = _render_pdf(deck_title, problem_statement, exec_summary, sections, output_dir)

    pptx_s3_key = upload_report_to_s3(pptx_path, session_id) if session_id else None
    pdf_s3_key = upload_report_to_s3(pdf_path, session_id) if session_id else None

    return {
        "pptx_path": pptx_path, "pdf_path": pdf_path,
        "pptx_s3_key": pptx_s3_key, "pdf_s3_key": pdf_s3_key,
    }
