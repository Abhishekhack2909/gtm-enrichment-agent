"""Tier 2: Pluggable targeted web search (Tavily -> Serper -> DuckDuckGo fallback)."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from gtm_enrichment.config import Settings


@dataclass
class SearchSnippet:
    title: str
    url: str
    snippet: str


def _unwrap_ddg_url(href: str) -> str:
    if "uddg=" in href:
        parsed = urlparse(href)
        qs = parse_qs(parsed.query)
        if "uddg" in qs and qs["uddg"]:
            return unquote(qs["uddg"][0])
    return href


async def _search_tavily(
    client: httpx.AsyncClient, query: str, api_key: str, max_results: int
) -> list[SearchSnippet]:
    resp = await client.post(
        "https://api.tavily.com/search",
        json={
            "api_key": api_key,
            "query": query,
            "search_depth": "basic",
            "max_results": max_results,
        },
    )
    resp.raise_for_status()
    data = resp.json()
    return [
        SearchSnippet(
            title=r.get("title", ""),
            url=r.get("url", ""),
            snippet=r.get("content", ""),
        )
        for r in data.get("results", [])
        if r.get("url")
    ]


async def _search_serper(
    client: httpx.AsyncClient, query: str, api_key: str, max_results: int
) -> list[SearchSnippet]:
    resp = await client.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        json={"q": query, "num": max_results},
    )
    resp.raise_for_status()
    data = resp.json()
    return [
        SearchSnippet(
            title=r.get("title", ""),
            url=r.get("link", ""),
            snippet=r.get("snippet", ""),
        )
        for r in data.get("organic", [])
        if r.get("link")
    ]


async def _search_ddg(
    client: httpx.AsyncClient, query: str, max_results: int
) -> list[SearchSnippet]:
    resp = await client.post(
        "https://html.duckduckgo.com/html/",
        data={"q": query},
        headers={"User-Agent": "Mozilla/5.0 (compatible; GTM-Enrichment-Agent/0.1)"},
    )
    if resp.status_code >= 400:
        return []
    soup = BeautifulSoup(resp.text, "html.parser")
    results: list[SearchSnippet] = []
    for item in soup.select(".result")[:max_results]:
        link = item.select_one("a.result__a")
        snippet_el = item.select_one(".result__snippet")
        if not link or not link.get("href"):
            continue
        results.append(
            SearchSnippet(
                title=link.get_text(" ", strip=True),
                url=_unwrap_ddg_url(str(link["href"])),
                snippet=snippet_el.get_text(" ", strip=True) if snippet_el else "",
            )
        )
    return results


async def run_tier2_search(
    domain: str,
    company_name: str | None,
    missing_fields: list[str],
    settings: Settings,
    max_results_per_query: int = 4,
) -> list[SearchSnippet]:
    """Run targeted web search only for unresolved fields."""
    if not missing_fields:
        return []

    target = company_name or domain
    queries = [f'"{target}" company headquarters employees funding']
    if any(
        f in missing_fields
        for f in ("industry", "ai_ml_hiring", "gpu_or_inference_mentions")
    ):
        queries.append(f'"{target}" AI infrastructure OR GPU OR hiring')

    snippets: list[SearchSnippet] = []
    seen_urls: set[str] = set()

    async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
        for q in queries:
            try:
                if settings.tavily_api_key:
                    batch = await _search_tavily(
                        client, q, settings.tavily_api_key, max_results_per_query
                    )
                elif settings.serper_api_key:
                    batch = await _search_serper(
                        client, q, settings.serper_api_key, max_results_per_query
                    )
                else:
                    batch = await _search_ddg(client, q, max_results_per_query)
            except Exception:
                batch = []

            for item in batch:
                if item.url and item.url not in seen_urls:
                    seen_urls.add(item.url)
                    snippets.append(item)

    return snippets
