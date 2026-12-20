"""Tier 1: Deterministic DNS/MX lookup and direct website metadata extraction."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import ssl
import time
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import urljoin, urlparse
from weakref import WeakKeyDictionary

import dns.asyncresolver
import dns.exception
import dns.resolver
import httpx
from bs4 import BeautifulSoup

from gtm_enrichment.schemas import EnrichRequest, EnrichmentTier, GoldenRecord, ProvenanceField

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
    ssrf_blocked: bool = False
    timing: dict[str, Any] = field(default_factory=dict)


_NAT64_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")


def _is_disallowed_ip(ip_str: str) -> bool:
    addr = ipaddress.ip_address(ip_str.split("%")[0])
    # Unwrap RFC 6052 NAT64 synthesized IPv6 addresses (e.g. Windows/ISP DNS64)
    # and validate the embedded IPv4 address so public IPv4 hosts aren't false-blocked.
    if isinstance(addr, ipaddress.IPv6Address) and addr in _NAT64_PREFIX:
        addr = ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


_SSL_CONTEXT = ssl.create_default_context()
_HTTP_CLIENTS: WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = WeakKeyDictionary()
_DNS_RESOLVERS: WeakKeyDictionary[asyncio.AbstractEventLoop, dns.asyncresolver.Resolver] = WeakKeyDictionary()


def _get_shared_resolver(lifetime: float) -> dns.asyncresolver.Resolver:
    loop = asyncio.get_running_loop()
    res = _DNS_RESOLVERS.get(loop)
    if res is None:
        res = dns.asyncresolver.Resolver()
        _DNS_RESOLVERS[loop] = res
    res.lifetime = lifetime
    return res


def _get_shared_http_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _HTTP_CLIENTS.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            headers={"User-Agent": "Mozilla/5.0 (compatible; GTM-Enrichment-Agent/0.1)"},
            follow_redirects=False,
            trust_env=False,
            verify=_SSL_CONTEXT,
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=30),
        )
        _HTTP_CLIENTS[loop] = client
    return client


async def check_host_safety_async(
    hostname: str, lifetime: float = 1.0
) -> tuple[bool, bool, bool]:
    """Resolve A/AAAA via dnspython asyncresolver with explicit lifetime.

    Returns (is_safe_to_fetch, is_ssrf_blocked, is_timeout).
    """
    resolver = _get_shared_resolver(lifetime)

    async def _query(rdtype: str) -> tuple[list[str], bool, bool]:
        try:
            ans = await resolver.resolve(hostname, rdtype)
            return [r.address for r in ans], False, False
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
            return [], False, False
        except dns.exception.Timeout:
            return [], False, True
        except Exception:
            return [], False, False

    (a_ips, _, a_to), (aaaa_ips, _, aaaa_to) = await asyncio.gather(
        _query("A"), _query("AAAA")
    )
    ips = a_ips + aaaa_ips
    if not ips:
        return False, False, (a_to or aaaa_to)

    for ip_str in ips:
        try:
            if _is_disallowed_ip(ip_str):
                return False, True, False
        except ValueError:
            return False, True, False
    return True, False, False


async def _validate_redirect_url_async(
    raw_url: str, prechecked_host: Optional[str] = None
) -> tuple[Optional[str], bool]:
    """Validate redirect target scheme, hostname, and resolved IP."""
    parsed = urlparse(raw_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None, True
    if parsed.port not in (None, 80, 443):
        return None, True
    try:
        EnrichRequest.normalize_domain(parsed.hostname)
    except ValueError:
        return None, True
    if prechecked_host and parsed.hostname.lower() == prechecked_host.lower():
        return raw_url, False
    safe, ssrf_blocked, _ = await check_host_safety_async(parsed.hostname, lifetime=1.0)
    if not safe:
        return None, ssrf_blocked
    return raw_url, False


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


async def lookup_mx_async(
    domain: str, lifetime: float = 1.2
) -> tuple[Optional[bool], Optional[str]]:
    """Resolve MX (or A) records asynchronously with explicit lifetime."""
    resolver = _get_shared_resolver(lifetime)
    try:
        answers = await resolver.resolve(domain, "MX")
        hosts = sorted(str(r.exchange).rstrip(".") for r in answers)
        return True, _classify_mx(hosts)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoNameservers):
        return False, None
    except dns.exception.Timeout:
        return None, None
    except Exception:
        try:
            await resolver.resolve(domain, "A")
            return True, None
        except dns.exception.Timeout:
            return None, None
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

    # Extract JSON-LD Organization name before stripping <script> tags
    def _find_org_name(obj: Any) -> Optional[str]:
        if isinstance(obj, dict):
            typ = obj.get("@type")
            types = typ if isinstance(typ, list) else ([typ] if isinstance(typ, str) else [])
            if any(isinstance(t, str) and t.lower() == "organization" for t in types):
                nm = obj.get("name")
                if isinstance(nm, str) and 2 <= len(nm.strip()) <= 60:
                    return nm.strip()
            for v in obj.values():
                found = _find_org_name(v)
                if found:
                    return found
        elif isinstance(obj, list):
            for item in obj:
                found = _find_org_name(item)
                if found:
                    return found
        return None

    for ld_script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw_ld = ld_script.string or ""
        try:
            org_name = _find_org_name(json.loads(raw_ld))
            if org_name:
                meta["jsonld_org_name"] = org_name
                break
        except Exception:
            org_match = re.search(
                r'"@type"\s*:\s*"Organization"[^}]*"name"\s*:\s*"([^"]{2,60})"',
                raw_ld,
            )
            if org_match:
                meta["jsonld_org_name"] = org_match.group(1).strip()
                break

    # Extract LinkedIn company URL from homepage/page links before decomposing tags
    for a_tag in soup.find_all("a", href=True):
        href = str(a_tag["href"]).strip()
        li_match = re.match(
            r"^https?://(?:[a-z]{2,3}\.)?(?:www\.)?linkedin\.com/company/([a-zA-Z0-9._-]+)",
            href,
            re.IGNORECASE,
        )
        if li_match:
            slug = li_match.group(1).strip("/")
            if slug:
                meta["linkedin_url"] = f"https://www.linkedin.com/company/{slug}"
                break

    for noise in soup(["script", "style", "noscript", "svg"]):
        noise.decompose()

    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    return text[:max_chars], meta


async def _fetch_page(
    client: httpx.AsyncClient,
    url: str,
    prechecked_host: Optional[str] = None,
    hop_timings: Optional[list[float]] = None,
    per_req_timeout: Optional[float] = None,
) -> tuple[str, Optional[str], dict[str, str], bool]:
    """Fetch URL with manual redirects (max 3 hops) and SSRF IP checks per hop."""
    current_url = url
    visited: set[str] = set()
    try:
        for hop in range(4):  # initial + up to 3 redirect hops
            if current_url in visited:
                return current_url, None, {}, False
            visited.add(current_url)

            parsed = urlparse(current_url)
            if not parsed.hostname:
                return current_url, None, {}, True
            if hop == 0 and not (prechecked_host and parsed.hostname == prechecked_host):
                safe, ssrf_blocked, _ = await check_host_safety_async(parsed.hostname, lifetime=1.0)
                if not safe:
                    return current_url, None, {}, ssrf_blocked

            t_req = time.perf_counter()
            if type(client).__name__ == "AsyncClient":
                async with client.stream(
                    "GET",
                    current_url,
                    follow_redirects=False,
                    timeout=per_req_timeout,
                ) as resp:
                    if hop > 0 and hop_timings is not None:
                        hop_timings.append(round((time.perf_counter() - t_req) * 1000, 1))
                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location")
                        if not location:
                            return current_url, None, {}, False
                        next_url = urljoin(current_url, location)
                        valid_next, ssrf_blocked = await _validate_redirect_url_async(
                            next_url, prechecked_host=prechecked_host
                        )
                        if not valid_next:
                            return next_url, None, {}, ssrf_blocked
                        current_url = valid_next
                        continue

                    if resp.status_code >= 400 or "text/html" not in resp.headers.get(
                        "content-type", ""
                    ):
                        err_meta = {"http_status": str(resp.status_code)} if resp.status_code >= 400 else {}
                        return str(resp.url), None, err_meta, False

                    chunks: list[bytes] = []
                    total_bytes = 0
                    async for chunk in resp.aiter_bytes():
                        chunks.append(chunk)
                        total_bytes += len(chunk)
                        if total_bytes >= 524288:
                            break
                        if total_bytes >= 262144:
                            recent = b"".join(chunks[-2:]).lower()
                            if b"</title>" in recent or b"</head>" in recent:
                                break
                    html_slice = b"".join(chunks)[:524288].decode(
                        resp.encoding or "utf-8", errors="replace"
                    )
                    text, meta = await asyncio.to_thread(_clean_text, html_slice)
                    return str(resp.url), text, meta, False
            else:
                resp = await client.get(current_url, follow_redirects=False)
                if hop > 0 and hop_timings is not None:
                    hop_timings.append(round((time.perf_counter() - t_req) * 1000, 1))
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        return current_url, None, {}, False
                    next_url = urljoin(current_url, location)
                    valid_next, ssrf_blocked = await _validate_redirect_url_async(
                        next_url, prechecked_host=prechecked_host
                    )
                    if not valid_next:
                        return next_url, None, {}, ssrf_blocked
                    current_url = valid_next
                    continue

                if resp.status_code >= 400 or "text/html" not in resp.headers.get(
                    "content-type", ""
                ):
                    err_meta = {"http_status": str(resp.status_code)} if resp.status_code >= 400 else {}
                    return str(resp.url), None, err_meta, False
                text, meta = await asyncio.to_thread(_clean_text, resp.text[:524288])
                return str(resp.url), text, meta, False
        return current_url, None, {}, False
    except Exception:
        return current_url, None, {}, False


async def run_tier1(
    domain: str,
    company_name_hint: Optional[str] = None,
    lead_email: Optional[str] = None,
    timeout: float = 2.0,
) -> Tier1Result:
    """Run deterministic DNS/MX checks and direct website scraping in parallel."""
    record = GoldenRecord(domain=domain, lead_email=lead_email)

    debug_timing = os.environ.get("GTM_DEBUG_TIMING") == "1"
    t_total = time.perf_counter()
    timing: dict[str, Any] = {
        "dns_ms": 0.0,
        "ssrf_ms": 0.0,
        "mx_ms": 0.0,
        "homepage_ms": 0.0,
        "secondary_ms": [],
        "redirect_hops_ms": [],
        "total_ms": 0.0,
    }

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
        if debug_timing:
            timing["total_ms"] = round((time.perf_counter() - t_total) * 1000, 1)
        return Tier1Result(record=record, timing=timing if debug_timing else {})

    # Resolve hostname ONCE per request via dnspython asyncresolver (explicit 1.0s lifetime)
    t_dns = time.perf_counter()
    host_safe, ssrf_blocked, dns_timed_out = await check_host_safety_async(
        domain, lifetime=min(1.0, timeout * 0.5)
    )
    dns_elapsed = round((time.perf_counter() - t_dns) * 1000, 1)
    timing["dns_ms"] = dns_elapsed
    timing["ssrf_ms"] = 0.0  # Validated on the single resolution above

    if ssrf_blocked:
        record.domain_reachable = None
        timing["total_ms"] = round((time.perf_counter() - t_total) * 1000, 1)
        return Tier1Result(record=record, ssrf_blocked=True, timing=timing if debug_timing else {})

    if not host_safe:
        # Timeout -> unknown (None); definite NXDOMAIN / no address -> False
        record.domain_reachable = None if dns_timed_out else False
        record.company_name = ProvenanceField(
            value=company_name_hint,
            confidence=0.5 if company_name_hint else 0.0,
            tier=EnrichmentTier.ABSTAINED,
            abstention_reason="DNS resolution timed out" if dns_timed_out else "Domain DNS did not resolve",
        )
        timing["total_ms"] = round((time.perf_counter() - t_total) * 1000, 1)
        return Tier1Result(record=record, timing=timing if debug_timing else {})

    base_url = f"https://{domain}"
    candidate_urls = [
        base_url,
        f"{base_url}/about",
        f"{base_url}/pricing",
        f"{base_url}/careers",
    ]

    headers = {"User-Agent": "Mozilla/5.0 (compatible; GTM-Enrichment-Agent/0.1)"}
    # Keep internal budget below fast-mode 2000ms SLA so partial results return before hard timeout
    elapsed_s = time.perf_counter() - t_total
    internal_budget_s = max(0.2, min(timeout * 0.92, 1.85) - elapsed_s)
    per_req_timeout = min(internal_budget_s, 1.80)
    hop_timings: list[float] = []
    page_ms: list[float] = [0.0, 0.0, 0.0, 0.0]

    async def _timed_fetch(client: httpx.AsyncClient, idx: int, u: str):
        t0 = time.perf_counter()
        res = await _fetch_page(
            client,
            u,
            prechecked_host=domain,
            hop_timings=hop_timings,
            per_req_timeout=per_req_timeout,
        )
        page_ms[idx] = round((time.perf_counter() - t0) * 1000, 1)
        return res

    async def _timed_mx() -> tuple[Optional[bool], Optional[str]]:
        t0 = time.perf_counter()
        res = await lookup_mx_async(domain, lifetime=min(1.2, internal_budget_s))
        timing["mx_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return res

    secondary_urls = candidate_urls[1:]

    async def _fetch_prioritized() -> list[tuple[str, Optional[str], dict[str, str], bool]]:
        client = _get_shared_http_client()
        # Fetch homepage first within internal_budget_s (guards multi-hop redirects)
        try:
            home_res = await asyncio.wait_for(
                _timed_fetch(client, 0, base_url), timeout=internal_budget_s
            )
        except asyncio.TimeoutError:
            home_res = ("", None, {}, False)
        # In fast inbound mode (timeout <= 2.5s), skip secondary pages if homepage already gave HTML
        if timeout <= 2.5 and home_res[1]:
            return [home_res, ("", None, {}, False), ("", None, {}, False), ("", None, {}, False)]
        rem = internal_budget_s - (time.perf_counter() - t_total)
        if rem <= 0.15:
            return [home_res, ("", None, {}, False), ("", None, {}, False), ("", None, {}, False)]

        sec_tasks = [
            asyncio.create_task(_timed_fetch(client, idx, u))
            for idx, u in enumerate(secondary_urls, start=1)
        ]
        done, pending = await asyncio.wait(sec_tasks, timeout=rem)
        for p in pending:
            p.cancel()
        out: list[tuple[str, Optional[str], dict[str, str], bool]] = [home_res]
        for t in sec_tasks:
            if t in done and not t.cancelled():
                try:
                    out.append(t.result())
                except Exception:
                    out.append(("", None, {}, False))
            else:
                out.append(("", None, {}, False))
        return out

    # Run async MX lookup and prioritized HTTP fetches concurrently
    (reachable, mx_provider), results = await asyncio.gather(
        _timed_mx(),
        _fetch_prioritized(),
    )
    timing["homepage_ms"] = page_ms[0]
    timing["secondary_ms"] = page_ms[1:]
    timing["redirect_hops_ms"] = hop_timings
    timing["total_ms"] = round((time.perf_counter() - t_total) * 1000, 1)

    if any(blocked for _, _, _, blocked in results):
        record.domain_reachable = None
        return Tier1Result(record=record, ssrf_blocked=True)

    record.domain_reachable = (
        True if any(text for _, text, _, _ in results) else reachable
    )
    if mx_provider:
        record.infra_signals.mx_provider = ProvenanceField(
            value=mx_provider,
            confidence=0.98,
            source_url=f"dns://{domain}#MX",
            evidence_snippet=f"MX record resolved to {mx_provider}",
            tier=EnrichmentTier.TIER_1_DETERMINISTIC,
        )

    if not reachable and not any(text for _, text, _, _ in results):
        record.company_name = ProvenanceField(
            value=company_name_hint,
            confidence=0.5 if company_name_hint else 0.0,
            tier=EnrichmentTier.ABSTAINED,
            abstention_reason="Domain DNS did not resolve",
        )
        return Tier1Result(record=record)

    fetched_pages: dict[str, str] = {}
    homepage_meta: dict[str, str] = {}

    for idx, (final_url, text, meta, _) in enumerate(results):
        if text:
            fetched_pages[final_url] = text
        if not record.linkedin_url and meta.get("linkedin_url"):
            record.linkedin_url = meta["linkedin_url"]
        if idx == 0:
            homepage_meta = meta

    # Company name from og:site_name, application-name, JSON-LD Organization, title (preferring domain-stem match), or body/copyright
    def _brand_matches_domain(candidate: str, stem: str) -> bool:
        cand_slug = re.sub(r"[^a-z0-9]", "", candidate.lower())
        stem_slug = re.sub(r"[^a-z0-9]", "", stem.lower())
        if not cand_slug or not stem_slug:
            return False
        if stem_slug in cand_slug:
            return True
        if len(cand_slug) >= 4 and cand_slug in stem_slug:
            return True
        for tok in re.findall(r"[a-z0-9]+", candidate.lower()):
            if len(tok) >= 4 and tok in stem_slug:
                return True
        if len(cand_slug) >= 3 and stem_slug in (
            f"get{cand_slug}",
            f"try{cand_slug}",
            f"use{cand_slug}",
            f"{cand_slug}hq",
            f"{cand_slug}ai",
            f"{cand_slug}io",
            f"{cand_slug}app",
            f"{cand_slug}labs",
        ):
            return True
        return False

    domain_stem = domain.split(".")[0].lower()
    raw_title = homepage_meta.get("title") or homepage_meta.get("og_title") or ""
    parts = [p.strip() for p in re.split(r"\s*[|\-–—:]\s*", raw_title) if p.strip()]
    stem_match = next((p for p in parts if _brand_matches_domain(p, domain_stem)), None)
    if not stem_match:
        og_title = homepage_meta.get("og_title") or ""
        og_parts = [p.strip() for p in re.split(r"\s*[|\-–—:]\s*", og_title) if p.strip()]
        stem_match = next((p for p in og_parts if _brand_matches_domain(p, domain_stem)), None)

    site_name = (
        homepage_meta.get("og_site_name")
        or homepage_meta.get("application_name")
        or homepage_meta.get("jsonld_org_name")
    )
    # Only trust site_name directly if it matches domain_stem (guards against author/founder names in og:site_name)
    if site_name and _brand_matches_domain(site_name, domain_stem):
        record.company_name = ProvenanceField(
            value=site_name,
            confidence=0.9,
            source_url=base_url,
            evidence_snippet=f"meta site_name={site_name}",
            tier=EnrichmentTier.TIER_1_DETERMINISTIC,
        )
    elif stem_match and len(stem_match) <= 60:
        record.company_name = ProvenanceField(
            value=stem_match,
            confidence=0.88,
            source_url=base_url,
            evidence_snippet=f"<title>{raw_title[:160]}</title>",
            tier=EnrichmentTier.TIER_1_DETERMINISTIC,
        )
    else:
        # Look for exact domain-stem word or non-generic copyright in homepage text
        home_text = next(iter(fetched_pages.values()), "")
        stem_body_match = re.search(rf"\b({re.escape(domain_stem)})\b", home_text, re.IGNORECASE)
        copy_match = re.search(
            r"(?:©|copyright)\s*(?:\d{4})?\s*([A-Z][A-Za-z0-9 .&-]{1,40})",
            home_text,
        )
        if stem_body_match:
            brand = stem_body_match.group(1)
            start_idx = max(0, stem_body_match.start() - 30)
            snippet = home_text[start_idx : start_idx + 120]
            record.company_name = ProvenanceField(
                value=brand,
                confidence=0.82,
                source_url=base_url,
                evidence_snippet=snippet,
                tier=EnrichmentTier.TIER_1_DETERMINISTIC,
            )
        elif copy_match and "all rights" not in copy_match.group(1).lower():
            brand = copy_match.group(1).strip(" .,-")
            record.company_name = ProvenanceField(
                value=brand,
                confidence=0.80,
                source_url=base_url,
                evidence_snippet=copy_match.group(0)[:160],
                tier=EnrichmentTier.TIER_1_DETERMINISTIC,
            )
        elif site_name:
            # Unrelated site_name (could be founder/author); keep low confidence or abstain
            record.company_name = ProvenanceField(
                value=None,
                confidence=0.0,
                tier=EnrichmentTier.ABSTAINED,
                abstention_reason="Site metadata name did not match domain or title brand",
            )
        elif parts and len(parts[0]) <= 60:
            record.company_name = ProvenanceField(
                value=parts[0],
                confidence=0.72,
                source_url=base_url,
                evidence_snippet=f"<title>{raw_title[:160]}</title>",
                tier=EnrichmentTier.TIER_1_DETERMINISTIC,
            )
        elif homepage_meta.get("http_status") in ("403", "429"):
            record.company_name = ProvenanceField(
                value=None,
                confidence=0.0,
                source_url=base_url,
                tier=EnrichmentTier.ABSTAINED,
                abstention_reason=f"Website returned HTTP {homepage_meta['http_status']} (WAF/bot challenge)",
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

    return Tier1Result(
        record=record,
        fetched_pages=fetched_pages,
        timing=timing if debug_timing else {},
    )
