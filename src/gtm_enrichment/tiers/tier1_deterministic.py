"""Tier 1: Deterministic DNS/MX lookup and direct website metadata extraction."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Optional

import dns.resolver
import httpx
from bs4 import BeautifulSoup

from gtm_enrichment.schemas import EnrichmentTier, GoldenRecord, ProvenanceField

FREE_EMAIL_DOMAINS = frozenset({
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "icloud.com",
    "me.com",
    "aol.com",
    "proton.me",
    "protonmail.com",
})


def is_free_email_domain(domain: str) -> bool:
    return domain.lower() in FREE_EMAIL_DOMAINS


GPU_KEYWORDS = [
    "h100",
    "h200",
    "b200",
    "a100",
    "gpu",
    "cuda",
    "vllm",
    "tensorrt",
    "inference",
    "fine-tuning",
    "post-training",
    "llm",
    "token factory",
]

AI_HIRING_KEYWORDS = [
    "machine learning engineer",
    "ml engineer",
    "ai engineer",
    "research scientist",
    "cuda engineer",
    "inference engineer",
    "applied ai",
]


@dataclass
class Tier1Result:
    record: GoldenRecord
    fetched_pages: dict[str, str] = field(default_factory=dict)


def _classify_mx(mx_hosts: list[str]) -> str:
    joined = " ".join(mx_hosts).lower()
    if "google.com" in joined or "googlemail.com" in joined:
        return "Google Workspace"
    if "outlook.com" in joined or "protection.outlook.com" in joined:
        return "Microsoft 365"
    if "protonmail" in joined or "proton.ch" in joined:
        return "Proton Mail"
    if "zoho" in joined:
        return "Zoho Mail"
    if mx_hosts:
        return f"Custom ({mx_hosts[0]})"
    return "None"


def lookup_mx_sync(domain: str) -> tuple[bool, Optional[str]]:
    """Resolve MX (or A) records synchronously; safe on NXDOMAIN/timeout."""
    resolver = dns.resolver.Resolver()
    resolver.lifetime = 3.0
    try:
        answers = resolver.resolve(domain, "MX")
        hosts = sorted(str(r.exchange).rstrip(".") for r in answers)
        return True, _classify_mx(hosts)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoNameservers):
        return False, None
    except Exception:
        try:
            resolver.resolve(domain, "A")
            return True, None
        except Exception:
            return False, None


def _clean_text(html: str, max_chars: int = 4000) -> tuple[str, dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    meta: dict[str, str] = {}

    if soup.title and soup.title.string:
        meta["title"] = soup.title.string.strip()

    for tag_name, attr, key in [
        ("meta", {"name": "description"}, "description"),
        ("meta", {"property": "og:description"}, "og_description"),
        ("meta", {"property": "og:site_name"}, "og_site_name"),
        ("meta", {"name": "application-name"}, "application_name"),
        ("meta", {"property": "og:title"}, "og_title"),
    ]:
        tag = soup.find(tag_name, attrs=attr)
        if tag and tag.get("content"):
            meta[key] = str(tag["content"]).strip()

    for noise in soup(["script", "style", "noscript", "svg"]):
        noise.decompose()

    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    return text[:max_chars], meta


async def _fetch_page(
    client: httpx.AsyncClient, url: str
) -> tuple[str, Optional[str], dict[str, str]]:
    try:
        resp = await client.get(url, follow_redirects=True)
        if resp.status_code >= 400 or "text/html" not in resp.headers.get(
            "content-type", ""
        ):
            return url, None, {}
        text, meta = _clean_text(resp.text)
        return str(resp.url), text, meta
    except Exception:
        return url, None, {}


async def run_tier1(
    domain: str,
    company_name_hint: Optional[str] = None,
    lead_email: Optional[str] = None,
    timeout: float = 2.0,
) -> Tier1Result:
    """Run deterministic DNS/MX checks and direct website scraping in parallel."""
    record = GoldenRecord(domain=domain, lead_email=lead_email)

    # Sub-millisecond fast-path for consumer/free email domains
    if is_free_email_domain(domain):
        record.is_free_email_provider = True
        record.domain_reachable = True
        record.company_name = ProvenanceField(
            value=None,
            confidence=0.0,
            tier=EnrichmentTier.ABSTAINED,
            abstention_reason="Free consumer email domain; skipped corporate scraping",
        )
        return Tier1Result(record=record)

    base_url = f"https://{domain}"
    candidate_urls = [
        base_url,
        f"{base_url}/about",
        f"{base_url}/pricing",
        f"{base_url}/careers",
    ]

    headers = {"User-Agent": "Mozilla/5.0 (compatible; GTM-Enrichment-Agent/0.1)"}
    per_req_timeout = min(timeout, 1.55)

    async def _fetch_all() -> list[tuple[str, Optional[str], dict[str, str]]]:
        async with httpx.AsyncClient(
            timeout=per_req_timeout, headers=headers
        ) as client:
            tasks = [asyncio.create_task(_fetch_page(client, u)) for u in candidate_urls]
            done, pending = await asyncio.wait(tasks, timeout=min(timeout, 1.65))
            for p in pending:
                p.cancel()
            out: list[tuple[str, Optional[str], dict[str, str]]] = []
            for t in tasks:
                if t in done and not t.cancelled():
                    try:
                        out.append(t.result())
                    except Exception:
                        out.append(("", None, {}))
                else:
                    out.append(("", None, {}))
            return out

    # Run DNS/MX and HTTP fetches concurrently to minimize inbound latency
    (reachable, mx_provider), results = await asyncio.gather(
        asyncio.to_thread(lookup_mx_sync, domain),
        _fetch_all(),
    )

    record.domain_reachable = reachable
    if mx_provider:
        record.infra_signals.mx_provider = ProvenanceField(
            value=mx_provider,
            confidence=0.98,
            source_url=f"dns://{domain}#MX",
            evidence_snippet=f"MX record resolved to {mx_provider}",
            tier=EnrichmentTier.TIER_1_DETERMINISTIC,
        )

    if not reachable and not any(text for _, text, _ in results):
        record.company_name = ProvenanceField(
            value=company_name_hint,
            confidence=0.5 if company_name_hint else 0.0,
            tier=EnrichmentTier.ABSTAINED,
            abstention_reason="Domain DNS did not resolve",
        )
        return Tier1Result(record=record)

    fetched_pages: dict[str, str] = {}
    homepage_meta: dict[str, str] = {}

    for idx, (final_url, text, meta) in enumerate(results):
        if text:
            fetched_pages[final_url] = text
        if idx == 0:
            homepage_meta = meta

    # Company name from og:site_name, application-name, title (preferring domain-stem match), or copyright
    domain_stem = domain.split(".")[0].lower()
    site_name = homepage_meta.get("og_site_name") or homepage_meta.get("application_name")
    if site_name:
        record.company_name = ProvenanceField(
            value=site_name,
            confidence=0.9,
            source_url=base_url,
            evidence_snippet=f"meta site_name={site_name}",
            tier=EnrichmentTier.TIER_1_DETERMINISTIC,
        )
    else:
        raw_title = homepage_meta.get("title") or homepage_meta.get("og_title") or ""
        parts = [p.strip() for p in re.split(r"\s*[|\-–—:]\s*", raw_title) if p.strip()]
        stem_match = next((p for p in parts if domain_stem in p.lower()), None)
        if not stem_match:
            og_title = homepage_meta.get("og_title") or ""
            og_parts = [p.strip() for p in re.split(r"\s*[|\-–—:]\s*", og_title) if p.strip()]
            stem_match = next((p for p in og_parts if domain_stem in p.lower()), None)
        chosen = stem_match or (parts[0] if parts else None)
        if chosen and len(chosen) <= 60:
            record.company_name = ProvenanceField(
                value=chosen,
                confidence=0.88 if stem_match else 0.72,
                source_url=base_url,
                evidence_snippet=f"<title>{raw_title[:160]}</title>",
                tier=EnrichmentTier.TIER_1_DETERMINISTIC,
            )
        else:
            home_text = fetched_pages.get(base_url, "")
            copy_match = re.search(
                r"(?:©|copyright)\s*(?:\d{4})?\s*([A-Z][A-Za-z0-9 .&-]{1,40})",
                home_text,
            )
            if copy_match:
                brand = copy_match.group(1).strip(" .,-")
                record.company_name = ProvenanceField(
                    value=brand,
                    confidence=0.76,
                    source_url=base_url,
                    evidence_snippet=copy_match.group(0)[:160],
                    tier=EnrichmentTier.TIER_1_DETERMINISTIC,
                )

    # Description from meta description
    desc = homepage_meta.get("description") or homepage_meta.get("og_description")
    if desc:
        record.description = ProvenanceField(
            value=desc,
            confidence=0.85,
            source_url=base_url,
            evidence_snippet=desc[:200],
            tier=EnrichmentTier.TIER_1_DETERMINISTIC,
        )

    # Deterministic infra signals across fetched pages
    all_mentions: list[str] = []
    mention_source: Optional[str] = None
    for page_url, page_text in fetched_pages.items():
        lower = page_text.lower()
        for kw in GPU_KEYWORDS:
            if re.search(rf"\b{re.escape(kw)}\b", lower) and kw not in all_mentions:
                all_mentions.append(kw)
                mention_source = mention_source or page_url

        if not record.infra_signals.ai_ml_hiring.value:
            for role in AI_HIRING_KEYWORDS:
                if role in lower:
                    record.infra_signals.ai_ml_hiring = ProvenanceField(
                        value=True,
                        confidence=0.85,
                        source_url=page_url,
                        evidence_snippet=f"Matched hiring keyword: '{role}'",
                        tier=EnrichmentTier.TIER_1_DETERMINISTIC,
                    )
                    break

        if "/pricing" in page_url and not record.infra_signals.pricing_model.value:
            if "pay-as-you-go" in lower or "per token" in lower or "per hour" in lower:
                pm = "usage-based"
            elif "free" in lower and "enterprise" in lower:
                pm = "freemium + enterprise"
            elif "contact sales" in lower or "request a demo" in lower:
                pm = "enterprise / sales-led"
            else:
                pm = None
            if pm:
                record.infra_signals.pricing_model = ProvenanceField(
                    value=pm,
                    confidence=0.8,
                    source_url=page_url,
                    evidence_snippet=f"Pricing page signals: {pm}",
                    tier=EnrichmentTier.TIER_1_DETERMINISTIC,
                )

    if all_mentions:
        record.infra_signals.gpu_or_inference_mentions = ProvenanceField(
            value=all_mentions,
            confidence=0.9,
            source_url=mention_source,
            evidence_snippet=f"Matched terms: {', '.join(all_mentions[:6])}",
            tier=EnrichmentTier.TIER_1_DETERMINISTIC,
        )

    return Tier1Result(record=record, fetched_pages=fetched_pages)
