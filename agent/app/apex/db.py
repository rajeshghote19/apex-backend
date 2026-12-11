"""Shared relational connection + schema for APEX's Postgres-backed tables
(`experts`, `audit_log`, `outcomes` — architecture.md's always-intended design).

Real RDS Postgres is primary (`APEX_DB=postgres`, the default). A SQLite
fallback (`APEX_DB=sqlite`) stays available for local dev without a reachable
RDS instance (e.g. a fresh `agentcore dev` session before the instance is
provisioned, or offline work) — same tables, same call signatures either way.
Connection details come from `agentcore/.env.local` for local dev (gitignored):
APEX_DB_HOST, APEX_DB_PORT, APEX_DB_NAME, APEX_DB_USER, APEX_DB_PASSWORD. The
deployed Runtime instead gets the password via APEX_DB_PASSWORD_SECRET_ARN (a
Secrets Manager ARN, set in agentcore.json's non-secret envVars) since
agentcore.json is git-tracked and can't hold the raw password.
"""
import json
import os
import re
import sqlite3

from docx import Document

import vocab

BACKEND = os.environ.get("APEX_DB", "postgres")

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
RESUME_DIR = os.path.join(DATA_DIR, "resumes")
SQLITE_PATH = os.path.join(DATA_DIR, "index", "apex.sqlite")

# Same bucket/prefix scripts/build_kb_source.py uploads resumes to for KB
# ingestion — pointing a resume's `source` at that real s3:// object (instead
# of a bare filename) is what lets api.py's _add_source_urls presign a real
# citation link for resume claims, the same way it already does for
# KB-sourced credentials/proposals claims.
ARTIFACTS_BUCKET = os.environ.get("APEX_ARTIFACTS_BUCKET")
RESUME_KB_PREFIX = "kb-source/resumes/"


def _resume_source_uri(fname: str) -> str:
    """Falls back to the bare filename when APEX_ARTIFACTS_BUCKET isn't set
    (offline/local-only dev) — unresolvable either way without the bucket,
    same fail-soft philosophy as deck.py's upload_deck_to_s3."""
    if ARTIFACTS_BUCKET:
        return f"s3://{ARTIFACTS_BUCKET}/{RESUME_KB_PREFIX}{fname}"
    return fname

PLACEHOLDER = "%s" if BACKEND == "postgres" else "?"

_db_password = None


def _resolve_db_password() -> str:
    global _db_password
    if _db_password is not None:
        return _db_password
    if "APEX_DB_PASSWORD" in os.environ:
        _db_password = os.environ["APEX_DB_PASSWORD"]
    else:
        import boto3
        secret_arn = os.environ["APEX_DB_PASSWORD_SECRET_ARN"]
        _db_password = boto3.client("secretsmanager").get_secret_value(SecretId=secret_arn)["SecretString"]
    return _db_password


def get_connection():
    if BACKEND == "postgres":
        import psycopg2
        return psycopg2.connect(
            host=os.environ["APEX_DB_HOST"],
            port=os.environ.get("APEX_DB_PORT", "5432"),
            dbname=os.environ.get("APEX_DB_NAME", "apex"),
            user=os.environ["APEX_DB_USER"],
            password=_resolve_db_password(),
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
                full_text TEXT,
                skills TEXT[],
                certifications TEXT[],
                industries TEXT[]
            )
        """)
        for col, typ in (("skills", "TEXT[]"), ("certifications", "TEXT[]"), ("industries", "TEXT[]")):
            cur.execute(f"ALTER TABLE experts ADD COLUMN IF NOT EXISTS {col} {typ}")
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
                source TEXT PRIMARY KEY, name TEXT, role TEXT, skills_text TEXT, full_text TEXT,
                skills TEXT, certifications TEXT, industries TEXT
            )
        """)
        existing_cols = {row[1] for row in cur.execute("PRAGMA table_info(experts)").fetchall()}
        for col in ("skills", "certifications", "industries"):
            if col not in existing_cols:
                cur.execute(f"ALTER TABLE experts ADD COLUMN {col} TEXT")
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
    skills_text = skills_match.group(1).strip() if skills_match else ""

    return {
        "source": _resume_source_uri(os.path.basename(docx_path)),
        "name": name,
        "role": role,
        "skills_text": skills_text,
        "full_text": full_text,
        "skills": vocab.extract_matches(full_text, vocab.SKILLS),
        "certifications": vocab.extract_matches(full_text, vocab.CERTIFICATIONS),
        "industries": vocab.extract_matches(full_text, vocab.INDUSTRIES),
    }


def load_experts(resume_dir: str = RESUME_DIR) -> int:
    """(Re)loads the experts table from the real resume .docx files. Idempotent
    (upserts by source). Used by scripts/load_experts.py and directly in tests."""
    init_schema()
    conn = get_connection()
    cur = conn.cursor()

    def _col(values):
        """Postgres takes a native list for a TEXT[] param; SQLite has no array
        type, so the same extracted list is stored as a JSON-encoded string."""
        return values if BACKEND == "postgres" else json.dumps(values)

    upsert = (
        "INSERT INTO experts (source, name, role, skills_text, full_text, skills, certifications, industries) "
        f"VALUES ({PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}) "
        "ON CONFLICT (source) DO UPDATE SET "
        "name = EXCLUDED.name, role = EXCLUDED.role, skills_text = EXCLUDED.skills_text, "
        "full_text = EXCLUDED.full_text, skills = EXCLUDED.skills, "
        "certifications = EXCLUDED.certifications, industries = EXCLUDED.industries"
    )
    if BACKEND != "postgres":
        upsert = (
            "INSERT OR REPLACE INTO experts "
            "(source, name, role, skills_text, full_text, skills, certifications, industries) "
            f"VALUES ({PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER})"
        )

    count = 0
    for fname in sorted(os.listdir(resume_dir)):
        if not fname.endswith(".docx"):
            continue
        r = _extract_resume(os.path.join(resume_dir, fname))
        cur.execute(upsert, (
            r["source"], r["name"], r["role"], r["skills_text"], r["full_text"],
            _col(r["skills"]), _col(r["certifications"]), _col(r["industries"]),
        ))
        count += 1
    conn.commit()
    conn.close()
    return count


def _decode_array(value) -> list[str]:
    """Postgres driver already returns a TEXT[] column as a Python list;
    SQLite returns the JSON string it was encoded with in load_experts."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return []


def query_experts_sql(query: str, top_k: int = 5) -> list[dict]:
    """Rank experts by deterministic SQL array-intersection against the
    controlled skills/certifications vocabulary (vocab.py), not free-text
    keyword counting — matches the spec's "structured SQL array intersection"
    design. Returns [] when the query matches no vocabulary term or no expert
    has any overlap; callers must report that as a gap, not guess an SME.
    """
    skill_terms = vocab.extract_matches(query, vocab.SKILLS)
    cert_terms = vocab.extract_matches(query, vocab.CERTIFICATIONS)
    if not skill_terms and not cert_terms:
        return []

    conn = get_connection()
    cur = conn.cursor()
    if BACKEND == "postgres":
        # text[] has no built-in intersection operator (unlike int[]'s "&" from
        # the intarray extension), so the overlap count is computed via unnest.
        cur.execute(
            "SELECT source, name, role, skills, certifications, "
            "(SELECT count(*) FROM unnest(skills) s WHERE s = ANY(%s::text[])) + "
            "(SELECT count(*) FROM unnest(certifications) c WHERE c = ANY(%s::text[])) "
            "AS sql_match_count "
            "FROM experts WHERE (skills && %s::text[]) OR (certifications && %s::text[]) "
            "ORDER BY sql_match_count DESC",
            (skill_terms, cert_terms, skill_terms, cert_terms),
        )
        rows = cur.fetchall()
    else:
        cur.execute("SELECT source, name, role, skills, certifications FROM experts")
        rows = []
        for source, name, role, skills_raw, certs_raw in cur.fetchall():
            skills = set(_decode_array(skills_raw))
            certs = set(_decode_array(certs_raw))
            match_count = len(skills & set(skill_terms)) + len(certs & set(cert_terms))
            if match_count > 0:
                rows.append((source, name, role, list(skills), list(certs), match_count))
    conn.close()

    results = []
    for row in rows:
        source, name, role = row[0], row[1], row[2]
        skills = _decode_array(row[3]) if BACKEND == "postgres" else row[3]
        certifications = _decode_array(row[4]) if BACKEND == "postgres" else row[4]
        match_count = row[-1]
        if match_count <= 0:
            continue
        results.append({
            "source": source,
            "name": name,
            "role": role,
            "sql_match_count": int(match_count),
            "matched_skills": sorted(set(skills) & set(skill_terms)),
            "matched_certifications": sorted(set(certifications) & set(cert_terms)),
        })
    results.sort(key=lambda r: -r["sql_match_count"])
    return results[:top_k]


if __name__ == "__main__":
    n = load_experts()
    print(f"Loaded {n} experts into {BACKEND} backend")
