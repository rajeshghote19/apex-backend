"""Client & Market Web Agent: external market/trend lookups (Phase 7e).

Real path: the AgentCore Gateway `apex-web-gateway`'s managed `web-search`
connector target (MCP), reached via the `AGENTCORE_GATEWAY_APEX_WEB_GATEWAY_URL`
env var AgentCore Runtime injects after `agentcore deploy`. Local-dev fallback:
if that env var isn't set (no deploy yet, e.g. `agentcore dev`), falls back to
a direct DuckDuckGo lite-HTML scrape so local development still works without
requiring a deploy.

Every result is tagged `source_origin: "EXTERNAL_WEB"` — this is the explicit
provenance marker `main.py`'s `generate_pptx_deck` checks for (on top of the
implicit protection of web results never being added to the citation
EvidenceRegistry) to enforce the "web intel is never a proof-point citation"
isolation rule.
"""
import asyncio
import os
import re
import urllib.parse
import urllib.request

GATEWAY_URL = os.environ.get("AGENTCORE_GATEWAY_APEX_WEB_GATEWAY_URL")

_DUCKDUCKGO_URL = "https://lite.duckduckgo.com/lite/"
_LINK_RE = re.compile(r"<a rel=\"nofollow\" href=\"([^\"]+)\" class='result-link'>(.*?)</a>", re.DOTALL)
_SNIPPET_RE = re.compile(r"<td class='result-snippet'>(.*?)</td>", re.DOTALL)


def _strip_tags(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html).strip()


def _tag(results: list[dict]) -> list[dict]:
    return [{**r, "source_origin": "EXTERNAL_WEB"} for r in results]


def _search_via_duckduckgo_fallback(query: str, top_k: int) -> list[dict]:
    data = urllib.parse.urlencode({"q": query}).encode()
    req = urllib.request.Request(_DUCKDUCKGO_URL, data=data, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            html = resp.read().decode("utf-8", "ignore")
    except Exception:
        return []

    links = _LINK_RE.findall(html)
    snippets = _SNIPPET_RE.findall(html)
    results = []
    for i, (href, title_html) in enumerate(links[:top_k]):
        results.append({
            "url": href,
            "title": _strip_tags(title_html),
            "snippet": _strip_tags(snippets[i]) if i < len(snippets) else "",
        })
    return results


async def _search_via_gateway(query: str, top_k: int) -> list[dict]:
    from bedrock_agentcore.identity.auth import requires_access_token  # noqa: F401 (reserved for OAuth gateways)
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client
    import boto3
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest

    region = boto3.Session().region_name
    if not region:
        raise RuntimeError("AWS region not configured — set AWS_REGION/AWS_DEFAULT_REGION or run `aws configure`")
    creds = boto3.Session().get_credentials()

    def _sigv4_headers(method: str, url: str, body: bytes) -> dict:
        request = AWSRequest(method=method, url=url, data=body)
        SigV4Auth(creds, "bedrock-agentcore", region).add_auth(request)
        return dict(request.headers)

    async with streamablehttp_client(GATEWAY_URL, headers=_sigv4_headers("POST", GATEWAY_URL, b"")) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tool_result = await session.call_tool("web-search___web_search", {"query": query, "max_results": top_k})
            return tool_result.structuredContent or []


def web_search_client_intel(query: str, top_k: int = 5) -> list[dict]:
    """Run a single on-demand web search for external market/industry context.

    Returns [] on no results or a network/gateway error rather than inventing
    a plausible-sounding market stat — callers must treat that as a gap.
    """
    if GATEWAY_URL:
        try:
            results = asyncio.run(_search_via_gateway(query, top_k))
            return _tag(results)
        except Exception:
            pass  # Gateway unreachable this call — fall through to local fallback, never raise
    return _tag(_search_via_duckduckgo_fallback(query, top_k))


if __name__ == "__main__":
    import json
    import sys

    q = " ".join(sys.argv[1:]) or "Salesforce Marketing Cloud industry trends 2026"
    print(json.dumps(web_search_client_intel(q), indent=2))
