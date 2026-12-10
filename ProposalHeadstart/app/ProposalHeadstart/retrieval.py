"""Credentials & Case Study retrieval: Titan V2 embeddings + in-process cosine search.

Stand-in for the full Bedrock Knowledge Base (architecture.md's `query_bedrock_kb`)
for the Phase 1 MVP — same embedding model (Titan V2), same real S3 source data,
but skipping OpenSearch Serverless infra so the loop can be proven end to end fast.
Swap for a real KB in Phase 2+ without changing the tool's call signature.
"""
import json
import os

import boto3
import numpy as np
from docx import Document

EMBED_MODEL_ID = "amazon.titan-embed-text-v2:0"
DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
CASE_STUDY_DIR = os.path.join(DATA_DIR, "case-studies")
INDEX_PATH = os.path.join(DATA_DIR, "index", "case-study-index.json")

_bedrock_runtime = None
_index_cache = None


def _client():
    global _bedrock_runtime
    if _bedrock_runtime is None:
        _bedrock_runtime = boto3.client("bedrock-runtime")
    return _bedrock_runtime


def embed_text(text: str) -> list[float]:
    body = json.dumps({"inputText": text[:8000], "dimensions": 1024, "normalize": True})
    resp = _client().invoke_model(modelId=EMBED_MODEL_ID, body=body)
    return json.loads(resp["body"].read())["embedding"]


def extract_case_studies(docx_path: str) -> list[dict]:
    """One chunk per case study, using the doc's own Client/Case study/Function table as ground truth."""
    doc = Document(docx_path)
    source = os.path.basename(docx_path)

    rows = []
    if doc.tables:
        for row in doc.tables[0].rows[1:]:
            cells = [c.text.strip() for c in row.cells]
            if len(cells) >= 3 and cells[0]:
                rows.append({"client": cells[0], "title": cells[1], "sector": cells[2]})

    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    client_line_idx = [i for i, p in enumerate(paragraphs) if p.startswith("Client:")]

    chunks = []
    for i, row in enumerate(rows):
        if i >= len(client_line_idx):
            break
        start = client_line_idx[i]
        end = client_line_idx[i + 1] if i + 1 < len(client_line_idx) else len(paragraphs)
        body = "\n".join(paragraphs[start:end])
        chunks.append({
            "source": source,
            "client": row["client"],
            "title": row["title"],
            "sector": row["sector"],
            "text": f"{row['title']}\n{body}",
        })
    return chunks


def build_index(case_study_dir: str = CASE_STUDY_DIR, index_path: str = INDEX_PATH) -> int:
    """Extract every case study chunk, embed it, and write the index to disk. Returns chunk count."""
    chunks = []
    for name in sorted(os.listdir(case_study_dir)):
        if not name.endswith(".docx"):
            continue
        chunks.extend(extract_case_studies(os.path.join(case_study_dir, name)))

    vectors = [embed_text(c["text"]) for c in chunks]

    os.makedirs(os.path.dirname(index_path), exist_ok=True)
    with open(index_path, "w") as f:
        json.dump({"chunks": chunks, "vectors": vectors}, f)
    return len(chunks)


def _load_index() -> dict:
    global _index_cache
    if _index_cache is None:
        if not os.path.exists(INDEX_PATH):
            raise FileNotFoundError(
                f"No case-study index at {INDEX_PATH}. Run `python retrieval.py build` first."
            )
        with open(INDEX_PATH) as f:
            raw = json.load(f)
        _index_cache = {
            "chunks": raw["chunks"],
            "matrix": np.array(raw["vectors"], dtype=np.float32),
        }
    return _index_cache


def search_case_studies(query: str, top_k: int = 5, min_score: float = 0.35) -> list[dict]:
    """Return up to top_k case-study chunks whose cosine similarity to `query` clears min_score.

    Returns [] (never invented matches) when nothing clears the bar — callers must
    report that explicitly rather than treating an empty list as "no results shown".
    """
    index = _load_index()
    query_vec = np.array(embed_text(query), dtype=np.float32)
    query_vec = query_vec / (np.linalg.norm(query_vec) or 1.0)

    matrix = index["matrix"]
    norms = np.linalg.norm(matrix, axis=1)
    norms[norms == 0] = 1.0
    scores = (matrix @ query_vec) / norms

    ranked = np.argsort(-scores)[:top_k]
    results = []
    for i in ranked:
        score = float(scores[i])
        if score < min_score:
            continue
        chunk = index["chunks"][i]
        results.append({
            "source": chunk["source"],
            "client": chunk["client"],
            "title": chunk["title"],
            "sector": chunk["sector"],
            "snippet": chunk["text"][:500],
            "score": round(score, 4),
        })
    return results


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "build":
        n = build_index()
        print(f"Indexed {n} case-study chunks -> {INDEX_PATH}")
    else:
        print("Usage: python retrieval.py build")
