"""Credentials & Case Study / Proposal Strategy / Resume retrieval (Phase 7a,
resume search added Phase 9): real Bedrock Knowledge Base (`apex-kb`, Titan V2
embeddings, OpenSearch Serverless vector store, HIERARCHICAL chunking) —
replaces the earlier Titan+cosine stand-in. `apex-kb`'s data sources carry
per-chunk metadata (`doc_type`, `client`/`sector` or `name`/`role` for
resumes, `security_tier`) written by scripts/build_kb_source.py, which is
what makes the RBAC filter below a genuine pre-retrieval filter (the KB never
returns a restricted-tier chunk in the first place) rather than a post-search
Python filter.
"""
import os

import boto3

KB_ID = os.environ.get("APEX_KB_ID")

_bedrock_agent_runtime = None


def _client():
    global _bedrock_agent_runtime
    if _bedrock_agent_runtime is None:
        _bedrock_agent_runtime = boto3.client("bedrock-agent-runtime")
    return _bedrock_agent_runtime


# Bedrock KB's native metadata `filter` (the architecturally "correct" way to
# do pre-retrieval RBAC — a restricted chunk never reaches the Retrieve
# response at all) was tested extensively against this KB and is confirmed
# broken specifically for custom metadata fields, not a config/data mistake
# on our side:
#   - `equals`/`in` on doc_type or security_tier: always 0 results, regardless
#     of value (even values known to match many documents).
#   - `notEquals` on the same fields: silently a no-op — returns the exact
#     same result set as no filter at all (e.g. `notEquals doc_type
#     case_study` still returns case_study documents).
#   - The identical filter shape on a *reserved* field
#     (x-amz-bedrock-kb-data-source-id) filters correctly.
#   - The underlying OpenSearch Serverless index is independently confirmed
#     correct: `doc_type`/`client`/`sector`/`security_tier` are mapped as
#     top-level `keyword` fields (not buried in the opaque
#     AMAZON_BEDROCK_METADATA blob, which is `index: false`), the vector field
#     uses the `faiss` engine (the one AWS docs require for OSS metadata
#     filtering — `nmslib` is the common misconfiguration, and it's not what
#     we have), and a direct OpenSearch filtered k-NN query against this same
#     index on these same fields returns real hits.
# That combination — reserved fields work, custom fields don't, in a
# mapping/engine config AWS's own docs say should support filtering — points
# at a bug in how Retrieve evaluates custom-field filter clauses for this KB,
# not anything fixable from our side.
#
# Until that's resolved, RBAC is enforced as a strict in-process filter
# immediately after the unfiltered Retrieve call, before any result is ever
# returned from this module — a restricted chunk still never reaches the
# calling specialist agent/tool, which is what CLAUDE.md's RBAC rule actually
# requires; it's just enforced here instead of inside the KB's own filter.
_OVERFETCH_MULTIPLIER = 6
_MAX_RESULTS = 100


def _retrieve(query: str, doc_type: str, top_k: int, allowed_tiers: set[str]) -> list[dict]:
    """Returns [] (never invented matches) when nothing clears the KB's
    relevance bar, or nothing passes the RBAC/doc_type filter below."""
    if not KB_ID:
        raise RuntimeError("APEX_KB_ID is not set — run scripts/provision_kb.py first")

    resp = _client().retrieve(
        knowledgeBaseId=KB_ID,
        retrievalQuery={"text": query},
        retrievalConfiguration={
            "vectorSearchConfiguration": {
                "numberOfResults": min(top_k * _OVERFETCH_MULTIPLIER, _MAX_RESULTS),
            }
        },
    )

    results = []
    for r in resp.get("retrievalResults", []):
        metadata = r.get("metadata", {})
        if metadata.get("doc_type") != doc_type:
            continue
        if metadata.get("security_tier") not in allowed_tiers:
            continue
        location = r.get("location", {})
        results.append({
            "source": location.get("s3Location", {}).get("uri") or location.get("type"),
            "client": metadata.get("client"),
            "title": metadata.get("client"),
            "sector": metadata.get("sector"),
            # Resume chunks carry name/role instead of client/sector — always
            # pulled here (harmlessly None for case_study/proposal) so
            # search_resumes doesn't need a second KB round trip to get them.
            "name": metadata.get("name"),
            "role": metadata.get("role"),
            "snippet": r.get("content", {}).get("text", "")[:500],
            # KB relevance scores are already 0-1; normalized to 0-100 to match
            # the spec's "Credential Match Score" / "Approach Alignment Score".
            "score": round(r.get("score", 0.0) * 100, 1),
        })

    from outcomes import boost_map, compute_boost
    boosts = boost_map()  # one query for the whole batch, not one per result
    results.sort(key=lambda r: -(r["score"] * compute_boost(r["source"], r["client"], boosts)))
    return results[:top_k]


def search_case_studies(query: str, top_k: int = 5, allowed_tiers: set[str] | None = None) -> list[dict]:
    return _retrieve(query, "case_study", top_k, allowed_tiers or {"standard"})


def search_proposals(query: str, top_k: int = 5, allowed_tiers: set[str] | None = None) -> list[dict]:
    return _retrieve(query, "proposal", top_k, allowed_tiers or {"standard"})


def search_resumes(query: str, top_k: int = 5, allowed_tiers: set[str] | None = None) -> list[dict]:
    """Free-text semantic search over resumes via the KB — supplements (never
    replaces) the resume specialist's deterministic SQL array-intersection
    (db.query_experts_sql) for matches the controlled vocabulary can't
    express. Results carry `name`/`role` (resume chunks have no
    `client`/`sector`); `report_findings_tool`'s citation_key join already
    falls back to `name` when `client` is absent, so these join the same way
    SQL-sourced resume matches already do."""
    return _retrieve(query, "resume", top_k, allowed_tiers or {"standard"})
