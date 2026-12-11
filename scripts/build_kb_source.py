#!/usr/bin/env python3
"""Build the Bedrock KB ingestion source (Phase 7a, extended in Phase 9 for
resumes): for every real case-study/proposal/resume .docx, write a
`.metadata.json` sidecar using the same doc-table parsing already used by
retrieval.py/db.py, then upload the docx + sidecar to
s3://apex-artifacts-<account-id>/kb-source/{case-studies,proposals,resumes}/.

security_tier for case studies/proposals is computed from
rbac.RESTRICTED_CLIENTS (a real, existing subset of the anonymized `client`
descriptor values — see rbac.py) — this is the pre-retrieval RBAC signal the
KB's metadata filter enforces in 7a's rewritten retrieval.py. Resumes have no
`client` field at all, so they're always tagged "standard" — the same tier
the SQL resume-matching path (db.py/query_experts_sql) already applies no
restriction beyond, so this doesn't newly restrict anything.

Run from agent/app/apex/ with its uv environment active and
agent/agentcore/.env.local sourced:
    uv run python ../../../scripts/build_kb_source.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agent", "app", "apex"))

import boto3
from docx import Document

from db import _extract_resume
from rbac import security_tier_for_client

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "agent", "data")
ARTIFACTS_BUCKET = os.environ.get("APEX_ARTIFACTS_BUCKET")

s3 = boto3.client("s3")


def doc_level_fields(docx_path: str) -> dict:
    """Doc-level client/sector, using the first data row of the doc's own
    table — same ground truth retrieval.extract_chunks already relies on."""
    doc = Document(docx_path)
    if not doc.tables:
        return {"client": "", "sector": ""}
    rows = doc.tables[0].rows[1:]
    if not rows:
        return {"client": "", "sector": ""}
    cells = [c.text.strip() for c in rows[0].cells]
    return {
        "client": cells[0] if len(cells) > 0 else "",
        "sector": cells[2] if len(cells) > 2 else "",
    }


def process_dir(local_dir: str, doc_type: str, s3_prefix: str) -> int:
    count = 0
    for fname in sorted(os.listdir(local_dir)):
        if not fname.endswith(".docx"):
            continue
        local_path = os.path.join(local_dir, fname)
        fields = doc_level_fields(local_path)
        security_tier = security_tier_for_client(fields["client"])
        metadata = {
            "metadataAttributes": {
                "doc_type": doc_type,
                "client": fields["client"],
                "sector": fields["sector"],
                "security_tier": security_tier,
            }
        }
        sidecar_path = local_path + ".metadata.json"
        with open(sidecar_path, "w") as f:
            json.dump(metadata, f)

        s3.upload_file(local_path, ARTIFACTS_BUCKET, f"{s3_prefix}{fname}")
        s3.upload_file(sidecar_path, ARTIFACTS_BUCKET, f"{s3_prefix}{fname}.metadata.json")
        count += 1
    return count


RESUME_KB_PREFIX = "kb-source/resumes/"  # must match db.py's RESUME_KB_PREFIX


def process_resumes(local_dir: str, s3_prefix: str = RESUME_KB_PREFIX) -> int:
    """Separate from process_dir — resumes have no client/sector, so their
    metadata shape (name/role/skills/certifications) differs from case
    studies/proposals. Reuses db._extract_resume for the same doc-table
    parsing db.py already does for the SQL-matching path, instead of a second
    copy of that parsing logic."""
    count = 0
    for fname in sorted(os.listdir(local_dir)):
        if not fname.endswith(".docx"):
            continue
        local_path = os.path.join(local_dir, fname)
        r = _extract_resume(local_path)
        metadata = {
            "metadataAttributes": {
                "doc_type": "resume",
                "name": r["name"],
                "role": r["role"],
                "skills": r["skills"],
                "certifications": r["certifications"],
                "security_tier": "standard",
            }
        }
        sidecar_path = local_path + ".metadata.json"
        with open(sidecar_path, "w") as f:
            json.dump(metadata, f)

        s3.upload_file(local_path, ARTIFACTS_BUCKET, f"{s3_prefix}{fname}")
        s3.upload_file(sidecar_path, ARTIFACTS_BUCKET, f"{s3_prefix}{fname}.metadata.json")
        count += 1
    return count


def main():
    if not ARTIFACTS_BUCKET:
        raise SystemExit("APEX_ARTIFACTS_BUCKET is not set — source agent/agentcore/.env.local first")

    n_cs = process_dir(os.path.join(DATA_DIR, "case-studies"), "case_study", "kb-source/case-studies/")
    print(f"Uploaded {n_cs} case-study docs + sidecars")
    n_pr = process_dir(os.path.join(DATA_DIR, "proposals"), "proposal", "kb-source/proposals/")
    print(f"Uploaded {n_pr} proposal docs + sidecars")
    n_res = process_resumes(os.path.join(DATA_DIR, "resumes"))
    print(f"Uploaded {n_res} resume docs + sidecars")


if __name__ == "__main__":
    main()
