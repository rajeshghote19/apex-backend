"""Text extraction for uploaded RFP documents (item 2 of the 10-item pass).

Pure functions, one per format — the UI lets a bid manager upload a doc
*or* paste text; when a doc is uploaded, its extracted text is treated the
same as pasted text from here on (same api.py submission path).
"""
import io

from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from pptx import Presentation
from pypdf import PdfReader


def extract_text_from_docx(data: bytes) -> str:
    doc = DocxDocument(io.BytesIO(data))
    return "\n".join(p.text for p in doc.paragraphs if p.text)


def extract_text_from_pdf(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def extract_text_from_pptx(data: bytes) -> str:
    prs = Presentation(io.BytesIO(data))
    lines = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text:
                lines.append(shape.text_frame.text)
    return "\n".join(lines)


def extract_text_from_html(data: bytes) -> str:
    soup = BeautifulSoup(data.decode("utf-8", errors="ignore"), "html.parser")
    return soup.get_text(separator="\n")


_EXTRACTORS = {
    ".docx": extract_text_from_docx,
    ".doc": extract_text_from_docx,
    ".pdf": extract_text_from_pdf,
    ".pptx": extract_text_from_pptx,
    ".ppt": extract_text_from_pptx,
    ".html": extract_text_from_html,
    ".htm": extract_text_from_html,
}


def extract_text(filename: str, data: bytes) -> str:
    lower = filename.lower()
    for ext, fn in _EXTRACTORS.items():
        if lower.endswith(ext):
            return fn(data)
    if lower.endswith(".txt") or lower.endswith(".md"):
        return data.decode("utf-8", errors="ignore")
    raise ValueError(f"Unsupported file type: {filename}")
