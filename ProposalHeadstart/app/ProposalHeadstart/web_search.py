"""Client & Market Web Agent: external market/trend lookups.

Stand-in for `web_search_client_intel` (architecture.md names Tavily/DuckDuckGo
as the candidate APIs) — uses DuckDuckGo's HTML endpoint directly, since it
needs no API key, for a single on-demand search pass per PRD.md's MVP scope
(no continuous monitoring).
"""
import re
import urllib.parse
import urllib.request

SEARCH_URL = "https://lite.duckduckgo.com/lite/"
_LINK_RE = re.compile(r"<a rel=\"nofollow\" href=\"([^\"]+)\" class='result-link'>(.*?)</a>", re.DOTALL)
_SNIPPET_RE = re.compile(r"<td class='result-snippet'>(.*?)</td>", re.DOTALL)


def _strip_tags(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html).strip()


def web_search_client_intel(query: str, top_k: int = 5) -> list[dict]:
    """Run a single on-demand web search for external market/industry context.

    Returns [] on no results or a network error rather than inventing a
    plausible-sounding market stat — callers must treat that as a gap.
    """
    data = urllib.parse.urlencode({"q": query}).encode()
    req = urllib.request.Request(SEARCH_URL, data=data, headers={"User-Agent": "Mozilla/5.0"})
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


if __name__ == "__main__":
    import json
    import sys

    q = " ".join(sys.argv[1:]) or "Salesforce Marketing Cloud industry trends 2026"
    print(json.dumps(web_search_client_intel(q), indent=2))
