"""Feedback / memory loop (PRD.md section 9a, Phase 4 stretch).

Bid managers mark which cited claims were kept vs. dropped from the final
deck, and later record whether the pitch was won or lost. That signal is
stored in the `outcomes` table (RDS Postgres by default, see db.py) and used
only to **re-rank** retrieval among already-verified, already-cited real
evidence. It never adds a match that wasn't independently found by cosine
search, and never hides a real gap another way — it only reorders.
"""
import time

from db import PLACEHOLDER, get_connection, init_schema

KEPT_BOOST = 1.15
DROPPED_PENALTY = 0.9
WON_BOOST = 1.25
LOST_PENALTY = 0.95


def record_claim_feedback(session_id: str, claims: list[dict]):
    """claims: [{"source": str, "client": str | None, "kept": bool}]"""
    init_schema()
    conn = get_connection()
    cur = conn.cursor()
    for c in claims:
        cur.execute(
            "INSERT INTO outcomes (source, client, session_id, kept, result, timestamp) "
            f"VALUES ({PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, {PLACEHOLDER}, NULL, {PLACEHOLDER})",
            (c["source"], c.get("client"), session_id, bool(c["kept"]), time.time()),
        )
    conn.commit()
    conn.close()


def record_pitch_outcome(session_id: str, result: str):
    """result: 'won' or 'lost'. Applies to every claim already recorded for this session."""
    init_schema()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(f"UPDATE outcomes SET result = {PLACEHOLDER} WHERE session_id = {PLACEHOLDER}", (result, session_id))
    conn.commit()
    conn.close()


def boost_map() -> dict:
    """(source, client) -> multiplier, computed from every recorded outcome in one
    query. Pulled once per search call rather than once per chunk."""
    init_schema()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT source, client, kept, result FROM outcomes")
    rows = cur.fetchall()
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
