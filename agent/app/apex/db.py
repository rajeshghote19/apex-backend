"""Shared relational connection + schema for APEX's Postgres-backed tables
(`experts`, `audit_log`, `outcomes` — architecture.md's always-intended design).

Real RDS Postgres is primary (`APEX_DB=postgres`, the default). A SQLite
fallback (`APEX_DB=sqlite`) stays available for local dev without a reachable
RDS instance (e.g. a fresh `agentcore dev` session before the instance is
provisioned, or offline work) — same tables, same call signatures either way.
Connection details come from `agentcore/.env.local` (gitignored):
APEX_DB_HOST, APEX_DB_PORT, APEX_DB_NAME, APEX_DB_USER, APEX_DB_PASSWORD.
"""
import os
import re
import sqlite3

from docx import Document

BACKEND = os.environ.get("APEX_DB", "postgres")

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
RESUME_DIR = os.path.join(DATA_DIR, "resumes")
SQLITE_PATH = os.path.join(DATA_DIR, "index", "apex.sqlite")

PLACEHOLDER = "%s" if BACKEND == "postgres" else "?"


def get_connection():
    if BACKEND == "postgres":
        import psycopg2
        return psycopg2.connect(
            host=os.environ["APEX_DB_HOST"],
            port=os.environ.get("APEX_DB_PORT", "5432"),
            dbname=os.environ.get("APEX_DB_NAME", "apex"),
            user=os.environ["APEX_DB_USER"],
            password=os.environ["APEX_DB_PASSWORD"],
        )
    os.makedirs(os.path.dirname(SQLITE_PATH), exist_ok=True)
    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_schema():
    """Create experts/audit_log/outcomes if they don't already exist. Idempotent."""
    conn = get_connection()
    cur = conn.cursor()
    if BACKEND == "postgres":
        cur.execute("""
            CREATE TABLE IF NOT EXISTS experts (
                source TEXT PRIMARY KEY,
                name TEXT,
                role TEXT,
                skills_text TEXT,
                full_text TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS audit_log (
                id SERIAL PRIMARY KEY,
                session_id TEXT,
                role TEXT,
                event TEXT,
                detail TEXT,
                timestamp DOUBLE PRECISION
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS outcomes (
                id SERIAL PRIMARY KEY,
                source TEXT,
                client TEXT,
                session_id TEXT,
                kept BOOLEAN,
                result TEXT,
                timestamp DOUBLE PRECISION
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS experts (
                source TEXT PRIMARY KEY, name TEXT, role TEXT, skills_text TEXT, full_text TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT,
                event TEXT, detail TEXT, timestamp REAL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS outcomes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, client TEXT,
                session_id TEXT, kept INTEGER, result TEXT, timestamp REAL
            )
        """)
    conn.commit()
    conn.close()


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


def load_experts(resume_dir: str = RESUME_DIR) -> int:
    """(Re)loads the experts table from the real resume .docx files. Idempotent
    (upserts by source). Used by scripts/load_experts.py and directly in tests."""
    init_schema()
    conn = get_connection()
    cur = conn.cursor()

    upsert = (
        "INSERT INTO experts (source, name, role, skills_text, full_text) "
        f"VALUES ({PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}) "
        "ON CONFLICT (source) DO UPDATE SET "
        "name = EXCLUDED.name, role = EXCLUDED.role, "
        "skills_text = EXCLUDED.skills_text, full_text = EXCLUDED.full_text"
    )
    if BACKEND != "postgres":
        upsert = (
            "INSERT OR REPLACE INTO experts (source, name, role, skills_text, full_text) "
            f"VALUES ({PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER})"
        )

    count = 0
    for fname in sorted(os.listdir(resume_dir)):
        if not fname.endswith(".docx"):
            continue
        r = _extract_resume(os.path.join(resume_dir, fname))
        cur.execute(upsert, (r["source"], r["name"], r["role"], r["skills_text"], r["full_text"]))
        count += 1
    conn.commit()
    conn.close()
    return count


def query_experts(query: str, top_k: int = 5) -> list[dict]:
    """Rank experts by how many query keywords appear in their role/skills/full text.

    Pure SQL LIKE-style keyword matching (no invented skills) — returns [] when
    nothing matches any keyword, which callers must report as a gap rather than
    guessing an SME.
    """
    keywords = [w for w in re.findall(r"[A-Za-z0-9+.]+", query) if len(w) > 2]
    if not keywords:
        return []

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT source, name, role, skills_text, full_text FROM experts")
    rows = cur.fetchall()
    conn.close()

    scored = []
    for row in rows:
        source, name, role, skills_text, full_text = row[0], row[1], row[2], row[3], row[4]
        haystack = f"{role} {skills_text} {full_text}".lower()
        match_count = sum(1 for kw in keywords if kw.lower() in haystack)
        if match_count > 0:
            scored.append((match_count, source, name, role, skills_text))

    scored.sort(key=lambda x: -x[0])
    return [
        {
            "source": source,
            "name": name,
            "role": role,
            "matched_keywords": match_count,
            "skills_snippet": (skills_text or "")[:300],
        }
        for match_count, source, name, role, skills_text in scored[:top_k]
    ]


if __name__ == "__main__":
    n = load_experts()
    print(f"Loaded {n} experts into {BACKEND} backend")
