"""Resume & SME retrieval: structured SQL skill/experience matching.

Stand-in for `query_experts_sql` against RDS Postgres (architecture.md) — same
real resume data, same SQL-matching approach, but backed by local SQLite for
the MVP per architecture.md section 3's own staging note. Swapping the
connection for RDS Postgres later does not change `query_experts`'s signature.
"""
import os
import re
import sqlite3

from docx import Document

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
RESUME_DIR = os.path.join(DATA_DIR, "resumes")
DB_PATH = os.path.join(DATA_DIR, "index", "experts.sqlite")


def _extract_resume(docx_path: str) -> dict:
    doc = Document(docx_path)
    cell_texts, seen = [], set()
    for row in doc.tables[0].rows:
        for cell in row.cells:
            if cell.text not in seen:
                seen.add(cell.text)
                cell_texts.append(cell.text)
    full_text = "\n".join(cell_texts)

    lines = cell_texts[0].split("\n") if cell_texts else []
    name = lines[0].strip() if lines else os.path.basename(docx_path)
    role = lines[1].strip() if len(lines) > 1 else ""

    skills_match = re.search(r"SKILLS\n(.+?)(?:\n[A-Z]{2,}|$)", full_text, re.DOTALL)
    skills = skills_match.group(1).strip() if skills_match else ""

    return {
        "source": os.path.basename(docx_path),
        "name": name,
        "role": role,
        "skills_text": skills,
        "full_text": full_text,
    }


def build_db(resume_dir: str = RESUME_DIR, db_path: str = DB_PATH) -> int:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("DROP TABLE IF EXISTS experts")
    conn.execute("""
        CREATE TABLE experts (
            source TEXT PRIMARY KEY,
            name TEXT,
            role TEXT,
            skills_text TEXT,
            full_text TEXT
        )
    """)

    count = 0
    for fname in sorted(os.listdir(resume_dir)):
        if not fname.endswith(".docx"):
            continue
        r = _extract_resume(os.path.join(resume_dir, fname))
        conn.execute(
            "INSERT INTO experts VALUES (?, ?, ?, ?, ?)",
            (r["source"], r["name"], r["role"], r["skills_text"], r["full_text"]),
        )
        count += 1
    conn.commit()
    conn.close()
    return count


def query_experts(query: str, top_k: int = 5) -> list[dict]:
    """Rank experts by how many query keywords appear in their role/skills/full text.

    Pure SQL LIKE matching (no invented skills) — returns [] when nothing matches
    any keyword, which callers must report as a gap rather than guessing an SME.
    """
    if not os.path.exists(DB_PATH):
        raise FileNotFoundError(f"No experts DB at {DB_PATH}. Run `python experts_db.py build` first.")

    keywords = [w for w in re.findall(r"[A-Za-z0-9+.]+", query) if len(w) > 2]
    if not keywords:
        return []

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM experts").fetchall()
    conn.close()

    scored = []
    for row in rows:
        haystack = f"{row['role']} {row['skills_text']} {row['full_text']}".lower()
        match_count = sum(1 for kw in keywords if kw.lower() in haystack)
        if match_count > 0:
            scored.append((match_count, row))

    scored.sort(key=lambda x: -x[0])
    return [
        {
            "source": row["source"],
            "name": row["name"],
            "role": row["role"],
            "matched_keywords": match_count,
            "skills_snippet": row["skills_text"][:300],
        }
        for match_count, row in scored[:top_k]
    ]


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "build":
        n = build_db()
        print(f"Loaded {n} experts -> {DB_PATH}")
    else:
        print("Usage: python experts_db.py build")
