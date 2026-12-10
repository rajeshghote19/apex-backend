"""Feedback / memory loop (PRD.md section 9a, Phase 4 stretch).

Bid managers mark which cited claims were kept vs. dropped from the final
deck, and later record whether the pitch was won or lost. That signal is
stored here (RDS `outcomes` table stand-in — SQLite for the MVP, same staging
note as experts_db.py/audit.py) and used only to **re-rank** retrieval among
already-verified, already-cited real evidence. It never adds a match that
wasn't independently found by cosine search, and never lowers a result below
visibility some other way that would hide a real gap — it only reorders.
"""
import os
import sqlite3
import time

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
DB_PATH = os.path.join(DATA_DIR, "index", "outcomes.sqlite")

KEPT_BOOST = 1.15
DROPPED_PENALTY = 0.9
WON_BOOST = 1.25
LOST_PENALTY = 0.95


def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS outcomes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT,
            client TEXT,
            session_id TEXT,
            kept INTEGER,
            result TEXT,
            timestamp REAL
        )
    """)
    return conn


def record_claim_feedback(session_id: str, claims: list[dict]):
    """claims: [{"source": str, "client": str | None, "kept": bool}]"""
    conn = _conn()
    for c in claims:
        conn.execute(
            "INSERT INTO outcomes (source, client, session_id, kept, result, timestamp) VALUES (?, ?, ?, ?, NULL, ?)",
            (c["source"], c.get("client"), session_id, int(bool(c["kept"])), time.time()),
        )
    conn.commit()
    conn.close()


def record_pitch_outcome(session_id: str, result: str):
    """result: 'won' or 'lost'. Applies to every claim already recorded for this session."""
    conn = _conn()
    conn.execute("UPDATE outcomes SET result = ? WHERE session_id = ?", (result, session_id))
    conn.commit()
    conn.close()


def boost_map() -> dict:
    """(source, client) -> multiplier, computed from every recorded outcome in one
    query. Pulled once per search call rather than once per chunk."""
    if not os.path.exists(DB_PATH):
        return {}
    conn = _conn()
    rows = conn.execute("SELECT source, client, kept, result FROM outcomes").fetchall()
    conn.close()

    boosts: dict = {}
    for source, client, kept, result in rows:
        key = (source, client)
        boost = boosts.get(key, 1.0)
        boost *= KEPT_BOOST if kept else DROPPED_PENALTY
        # A pitch's win/loss only reflects on evidence that actually made it into the
        # delivered deck — a dropped claim wasn't part of what won or lost, so it
        # shouldn't be boosted by a win or further penalized by a loss.
        if kept and result == "won":
            boost *= WON_BOOST
        elif kept and result == "lost":
            boost *= LOST_PENALTY
        boosts[key] = boost
    return boosts


def compute_boost(source: str, client: str | None, boosts: dict | None = None) -> float:
    """Multiplier for one (source, client). Pass a pre-fetched `boosts` map (from
    boost_map()) to avoid a DB round trip; omit it only for one-off lookups."""
    return (boosts if boosts is not None else boost_map()).get((source, client), 1.0)
