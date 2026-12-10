"""Semantic retrieval over the case-study and proposal libraries: Titan V2 embeddings
+ in-process cosine search.

Stand-in for the full Bedrock Knowledge Base (architecture.md's `query_bedrock_kb`)
for Phase 1/2 — same embedding model (Titan V2), same real S3 source data, but
skipping OpenSearch Serverless infra so the loop can be proven end to end fast.
Swap `KnowledgeCorpus` for a real KB client later without changing tool signatures.
"""
import json
import os

import boto3
import numpy as np
from docx import Document

EMBED_MODEL_ID = "amazon.titan-embed-text-v2:0"
DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")

_bedrock_runtime = None


def _client():
    global _bedrock_runtime
    if _bedrock_runtime is None:
        _bedrock_runtime = boto3.client("bedrock-runtime")
    return _bedrock_runtime


def embed_text(text: str) -> list[float]:
    body = json.dumps({"inputText": text[:8000], "dimensions": 1024, "normalize": True})
    resp = _client().invoke_model(modelId=EMBED_MODEL_ID, body=body)
    return json.loads(resp["body"].read())["embedding"]


def extract_chunks(docx_path: str) -> list[dict]:
    """One chunk per case study/proposal entry, using the doc's own Client/Case
    study/Function table as ground truth (both libraries share this format)."""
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


class KnowledgeCorpus:
    """A named, embedded, searchable library of docx chunks (case studies or proposals)."""

    def __init__(self, name: str, docx_dir: str):
        self.name = name
        self.docx_dir = docx_dir
        self.index_path = os.path.join(DATA_DIR, "index", f"{name}-index.json")
        self._cache = None

    def build(self) -> int:
        chunks = []
        for fname in sorted(os.listdir(self.docx_dir)):
            if not fname.endswith(".docx"):
                continue
            chunks.extend(extract_chunks(os.path.join(self.docx_dir, fname)))

        vectors = [embed_text(c["text"]) for c in chunks]

        os.makedirs(os.path.dirname(self.index_path), exist_ok=True)
        with open(self.index_path, "w") as f:
            json.dump({"chunks": chunks, "vectors": vectors}, f)
        return len(chunks)

    def _load(self) -> dict:
        if self._cache is None:
            if not os.path.exists(self.index_path):
                raise FileNotFoundError(
                    f"No '{self.name}' index at {self.index_path}. "
                    f"Run `python retrieval.py build {self.name}` first."
                )
            with open(self.index_path) as f:
                raw = json.load(f)
            self._cache = {
                "chunks": raw["chunks"],
                "matrix": np.array(raw["vectors"], dtype=np.float32),
            }
        return self._cache

    def search(self, query: str, top_k: int = 5, min_score: float = 0.35, sectors: set[str] | None = None) -> list[dict]:
        """Return up to top_k chunks whose cosine similarity to `query` clears min_score.

        Returns [] (never invented matches) when nothing clears the bar — callers
        must report that explicitly rather than treating an empty list as "no
        results shown". `sectors`, if given, restricts results to that allowed
        set (the RBAC pre-retrieval filter) before scoring is even returned.
        """
        index = self._load()
        query_vec = np.array(embed_text(query), dtype=np.float32)
        query_vec = query_vec / (np.linalg.norm(query_vec) or 1.0)

        matrix = index["matrix"]
        norms = np.linalg.norm(matrix, axis=1)
        norms[norms == 0] = 1.0
        raw_scores = (matrix @ query_vec) / norms

        # Feedback-loop re-ranking (PRD.md 9a): only reorders among chunks that cosine
        # search already found relevant — never adds or hides a chunk, never substitutes
        # for the min_score relevance bar below.
        from outcomes import boost_map
        boosts = boost_map()
        scores = np.array([
            raw_scores[i] * boosts.get((c["source"], c["client"]), 1.0)
            for i, c in enumerate(index["chunks"])
        ])

        candidates = np.argsort(-scores)
        results = []
        for i in candidates:
            chunk = index["chunks"][i]
            if sectors is not None and chunk["sector"] not in sectors:
                continue
            score = float(scores[i])
            if score < min_score:
                continue
            results.append({
                "source": chunk["source"],
                "client": chunk["client"],
                "title": chunk["title"],
                "sector": chunk["sector"],
                "snippet": chunk["text"][:500],
                "score": round(score, 4),
            })
            if len(results) >= top_k:
                break
        return results


case_study_corpus = KnowledgeCorpus("case-study", os.path.join(DATA_DIR, "case-studies"))
proposal_corpus = KnowledgeCorpus("proposal", os.path.join(DATA_DIR, "proposals"))


def search_case_studies(query: str, top_k: int = 5, sectors: set[str] | None = None) -> list[dict]:
    return case_study_corpus.search(query, top_k=top_k, sectors=sectors)


def search_proposals(query: str, top_k: int = 5, sectors: set[str] | None = None) -> list[dict]:
    return proposal_corpus.search(query, top_k=top_k, sectors=sectors)


if __name__ == "__main__":
    import sys

    target = sys.argv[2] if len(sys.argv) > 2 else None
    if len(sys.argv) > 1 and sys.argv[1] == "build":
        corpora = {"case-study": case_study_corpus, "proposal": proposal_corpus}
        for name, corpus in corpora.items():
            if target and target != name:
                continue
            n = corpus.build()
            print(f"Indexed {n} '{name}' chunks -> {corpus.index_path}")
    else:
        print("Usage: python retrieval.py build [case-study|proposal]")
