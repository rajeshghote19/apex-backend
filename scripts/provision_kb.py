#!/usr/bin/env python3
"""Provision the real Bedrock Knowledge Base + OpenSearch Serverless vector
store for APEX (Phase 7a) — the explicit, user-approved exception to the
workshop's default allowed-services list (OpenSearch Serverless is otherwise
disallowed; see ../CLAUDE.md and ../../CLAUDE.md).

Creates, in order: an OpenSearch Serverless collection (VECTORSEARCH) with its
three required security/access policies, a vector index with the field
mapping Bedrock KB expects, an IAM service role for Bedrock to assume, then
the Knowledge Base itself (Titan V2 embeddings) and one data source per
doc_type (case-study, proposal, resume) with HIERARCHICAL chunking. Idempotent
per resource (skips anything that already exists by name) so it's safe to
re-run after a partial failure.

The vector index's `space_type` is `cosinesimil`, matching Titan V2's unit-
normalized embeddings — if re-running this against a collection whose index
already exists with the old `l2` metric, delete `apex-kb-index` first (this
script can't change an existing index's distance metric in place) and
re-ingest every data source afterward.

Run from agent/app/apex/ with its uv environment active and
agent/agentcore/.env.local sourced:
    uv run python ../../../scripts/provision_kb.py

Prints APEX_KB_ID / APEX_KB_CASE_STUDY_DATA_SOURCE_ID / APEX_KB_PROPOSAL_DATA_SOURCE_ID /
APEX_KB_RESUME_DATA_SOURCE_ID to append to .env.local when done.
"""
import json
import time

import boto3
import botocore.exceptions

REGION = boto3.Session().region_name
if not REGION:
    raise RuntimeError("AWS region not configured — set AWS_REGION/AWS_DEFAULT_REGION or run `aws configure`")
ACCOUNT_ID = boto3.client("sts").get_caller_identity()["Account"]

COLLECTION_NAME = "apex-kb-collection"
KB_NAME = "apex-kb"
ROLE_NAME = "AmazonBedrockExecutionRoleForKnowledgeBase_apex"
ARTIFACTS_BUCKET = f"apex-artifacts-{ACCOUNT_ID}"
VECTOR_INDEX_NAME = "apex-kb-index"
EMBED_MODEL_ARN = f"arn:aws:bedrock:{REGION}::foundation-model/amazon.titan-embed-text-v2:0"
VECTOR_DIM = 1024

aoss = boto3.client("opensearchserverless")
iam = boto3.client("iam")
bedrock_agent = boto3.client("bedrock-agent")


def ensure_security_policies():
    encryption_policy = {
        "Rules": [{"ResourceType": "collection", "Resource": [f"collection/{COLLECTION_NAME}"]}],
        "AWSOwnedKey": True,
    }
    try:
        aoss.create_security_policy(
            name=f"{COLLECTION_NAME}-enc", type="encryption",
            policy=json.dumps(encryption_policy),
        )
        print(f"Created encryption policy {COLLECTION_NAME}-enc")
    except aoss.exceptions.ConflictException:
        print(f"Encryption policy {COLLECTION_NAME}-enc already exists")

    network_policy = [{
        "Rules": [{"ResourceType": "collection", "Resource": [f"collection/{COLLECTION_NAME}"]}],
        "AllowFromPublic": True,
    }]
    try:
        aoss.create_security_policy(
            name=f"{COLLECTION_NAME}-net", type="network",
            policy=json.dumps(network_policy),
        )
        print(f"Created network policy {COLLECTION_NAME}-net")
    except aoss.exceptions.ConflictException:
        print(f"Network policy {COLLECTION_NAME}-net already exists")


def ensure_collection() -> str:
    try:
        resp = aoss.create_collection(name=COLLECTION_NAME, type="VECTORSEARCH")
        collection_id = resp["createCollectionDetail"]["id"]
        print(f"Creating collection {COLLECTION_NAME} ({collection_id}) ...")
    except aoss.exceptions.ConflictException:
        existing = aoss.batch_get_collection(names=[COLLECTION_NAME])["collectionDetails"][0]
        collection_id = existing["id"]
        print(f"Collection {COLLECTION_NAME} already exists ({collection_id})")

    while True:
        detail = aoss.batch_get_collection(ids=[collection_id])["collectionDetails"][0]
        if detail["status"] == "ACTIVE":
            print(f"Collection ACTIVE: {detail['collectionEndpoint']}")
            return collection_id, detail["arn"], detail["collectionEndpoint"]
        if detail["status"] == "FAILED":
            raise RuntimeError(f"Collection creation failed: {detail}")
        print(f"  collection status={detail['status']}, waiting...")
        time.sleep(15)


def _caller_principal_arn() -> str:
    """The IAM role ARN (not the assumed-role session ARN) for whichever
    principal is running this script, so it can create the vector index
    directly via the OpenSearch data-plane API."""
    caller = boto3.client("sts").get_caller_identity()["Arn"]
    if ":assumed-role/" in caller:
        role_name = caller.split(":assumed-role/")[1].split("/")[0]
        return f"arn:aws:iam::{ACCOUNT_ID}:role/{role_name}"
    return caller


def ensure_data_access_policy(role_arn: str):
    policy = [{
        "Rules": [
            {"ResourceType": "collection", "Resource": [f"collection/{COLLECTION_NAME}"],
             "Permission": ["aoss:*"]},
            {"ResourceType": "index", "Resource": [f"index/{COLLECTION_NAME}/*"],
             "Permission": ["aoss:*"]},
        ],
        "Principal": [role_arn, _caller_principal_arn()],
    }]
    try:
        aoss.create_access_policy(
            name=f"{COLLECTION_NAME}-access", type="data", policy=json.dumps(policy),
        )
        print(f"Created data access policy {COLLECTION_NAME}-access")
    except aoss.exceptions.ConflictException:
        try:
            aoss.update_access_policy(
                name=f"{COLLECTION_NAME}-access", type="data", policy=json.dumps(policy),
                policyVersion=aoss.get_access_policy(name=f"{COLLECTION_NAME}-access", type="data")["accessPolicyDetail"]["policyVersion"],
            )
            print(f"Updated data access policy {COLLECTION_NAME}-access")
        except botocore.exceptions.ClientError as e:
            if e.response["Error"]["Code"] != "ValidationException":
                raise
            print(f"Data access policy {COLLECTION_NAME}-access already up to date")


def ensure_role() -> str:
    trust_policy = {
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {"Service": "bedrock.amazonaws.com"},
            "Action": "sts:AssumeRole",
            "Condition": {"StringEquals": {"aws:SourceAccount": ACCOUNT_ID}},
        }],
    }
    try:
        resp = iam.create_role(
            RoleName=ROLE_NAME, AssumeRolePolicyDocument=json.dumps(trust_policy),
            Description="APEX Bedrock Knowledge Base execution role (Phase 7a)",
        )
        role_arn = resp["Role"]["Arn"]
        print(f"Created IAM role {ROLE_NAME}")
    except iam.exceptions.EntityAlreadyExistsException:
        role_arn = iam.get_role(RoleName=ROLE_NAME)["Role"]["Arn"]
        print(f"IAM role {ROLE_NAME} already exists")

    inline_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow", "Action": ["s3:GetObject", "s3:ListBucket"],
             "Resource": [f"arn:aws:s3:::{ARTIFACTS_BUCKET}", f"arn:aws:s3:::{ARTIFACTS_BUCKET}/kb-source/*"]},
            {"Effect": "Allow", "Action": ["bedrock:InvokeModel"], "Resource": EMBED_MODEL_ARN},
            {"Effect": "Allow", "Action": ["aoss:APIAccessAll"], "Resource": "*"},
        ],
    }
    iam.put_role_policy(
        RoleName=ROLE_NAME, PolicyName="apex-kb-access",
        PolicyDocument=json.dumps(inline_policy),
    )
    return role_arn


def ensure_vector_index(collection_endpoint: str):
    from opensearchpy import OpenSearch, RequestsHttpConnection
    from requests_aws4auth import AWS4Auth

    creds = boto3.Session().get_credentials()
    auth = AWS4Auth(
        creds.access_key, creds.secret_key, REGION, "aoss",
        session_token=creds.token,
    )
    host = collection_endpoint.replace("https://", "")
    client = OpenSearch(
        hosts=[{"host": host, "port": 443}], http_auth=auth, use_ssl=True,
        verify_certs=True, connection_class=RequestsHttpConnection, timeout=60,
    )
    if client.indices.exists(index=VECTOR_INDEX_NAME):
        print(f"Vector index {VECTOR_INDEX_NAME} already exists")
        return
    body = {
        "settings": {"index": {"knn": True}},
        "mappings": {
            "properties": {
                "bedrock-knowledge-base-default-vector": {
                    "type": "knn_vector", "dimension": VECTOR_DIM,
                    # Titan V2 embeddings are unit-normalized and designed for
                    # cosine similarity, not l2 — cosinesimil is the metric
                    # actually matching this embedding model's own design.
                    "method": {"name": "hnsw", "engine": "faiss", "space_type": "cosinesimil"},
                },
                "AMAZON_BEDROCK_TEXT_CHUNK": {"type": "text"},
                "AMAZON_BEDROCK_METADATA": {"type": "text", "index": False},
                "doc_type": {"type": "keyword"},
                "client": {"type": "keyword"},
                "sector": {"type": "keyword"},
                "security_tier": {"type": "keyword"},
                # Resume-specific metadata fields (doc_type="resume" chunks
                # have no client/sector) — mapped as keyword so they're
                # filterable the same way doc_type/security_tier are.
                "name": {"type": "keyword"},
                "role": {"type": "keyword"},
                "skills": {"type": "keyword"},
                "certifications": {"type": "keyword"},
            }
        },
    }
    client.indices.create(index=VECTOR_INDEX_NAME, body=body)
    print(f"Created vector index {VECTOR_INDEX_NAME}")


def ensure_knowledge_base(collection_arn: str, role_arn: str) -> str:
    existing = bedrock_agent.list_knowledge_bases()["knowledgeBaseSummaries"]
    for kb in existing:
        if kb["name"] == KB_NAME:
            print(f"Knowledge base {KB_NAME} already exists ({kb['knowledgeBaseId']})")
            return kb["knowledgeBaseId"]

    resp = bedrock_agent.create_knowledge_base(
        name=KB_NAME,
        description="APEX case-study/proposal retrieval (Phase 7a) — Titan V2 + OpenSearch Serverless",
        roleArn=role_arn,
        knowledgeBaseConfiguration={
            "type": "VECTOR",
            "vectorKnowledgeBaseConfiguration": {"embeddingModelArn": EMBED_MODEL_ARN},
        },
        storageConfiguration={
            "type": "OPENSEARCH_SERVERLESS",
            "opensearchServerlessConfiguration": {
                "collectionArn": collection_arn,
                "vectorIndexName": VECTOR_INDEX_NAME,
                "fieldMapping": {
                    "vectorField": "bedrock-knowledge-base-default-vector",
                    "textField": "AMAZON_BEDROCK_TEXT_CHUNK",
                    "metadataField": "AMAZON_BEDROCK_METADATA",
                },
            },
        },
    )
    kb_id = resp["knowledgeBase"]["knowledgeBaseId"]
    print(f"Created knowledge base {KB_NAME} ({kb_id})")
    return kb_id


def ensure_data_source(kb_id: str, doc_type: str) -> str:
    name = f"apex-{doc_type}-source"
    existing = bedrock_agent.list_data_sources(knowledgeBaseId=kb_id)["dataSourceSummaries"]
    for ds in existing:
        if ds["name"] == name:
            print(f"Data source {name} already exists ({ds['dataSourceId']})")
            return ds["dataSourceId"]

    prefix = {
        "case_study": "kb-source/case-studies/",
        "proposal": "kb-source/proposals/",
        "resume": "kb-source/resumes/",  # must match db.py's RESUME_KB_PREFIX / build_kb_source.py's RESUME_KB_PREFIX
    }[doc_type]
    resp = bedrock_agent.create_data_source(
        knowledgeBaseId=kb_id, name=name,
        dataSourceConfiguration={
            "type": "S3",
            "s3Configuration": {
                "bucketArn": f"arn:aws:s3:::{ARTIFACTS_BUCKET}",
                "inclusionPrefixes": [prefix],
            },
        },
        vectorIngestionConfiguration={
            "chunkingConfiguration": {
                "chunkingStrategy": "HIERARCHICAL",
                "hierarchicalChunkingConfiguration": {
                    "levelConfigurations": [{"maxTokens": 1500}, {"maxTokens": 300}],
                    "overlapTokens": 60,
                },
            }
        },
    )
    ds_id = resp["dataSource"]["dataSourceId"]
    print(f"Created data source {name} ({ds_id})")
    return ds_id


def main():
    print(f"Account {ACCOUNT_ID}, region {REGION}")
    ensure_security_policies()
    collection_id, collection_arn, collection_endpoint = ensure_collection()
    role_arn = ensure_role()
    ensure_data_access_policy(role_arn)
    print("Waiting 30s for IAM role / access policy propagation...")
    time.sleep(30)
    ensure_vector_index(collection_endpoint)
    kb_id = ensure_knowledge_base(collection_arn, role_arn)
    case_study_ds_id = ensure_data_source(kb_id, "case_study")
    proposal_ds_id = ensure_data_source(kb_id, "proposal")
    resume_ds_id = ensure_data_source(kb_id, "resume")

    print("\n--- Append to agent/agentcore/.env.local ---")
    print(f"APEX_KB_ID={kb_id}")
    print(f"APEX_KB_CASE_STUDY_DATA_SOURCE_ID={case_study_ds_id}")
    print(f"APEX_KB_PROPOSAL_DATA_SOURCE_ID={proposal_ds_id}")
    print(f"APEX_KB_RESUME_DATA_SOURCE_ID={resume_ds_id}")
    print(
        "\nNext: run scripts/build_kb_source.py to upload docx + metadata sidecars, "
        "then start-ingestion-job for each data source."
    )


if __name__ == "__main__":
    main()
