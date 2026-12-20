"""Authoritative external sources: LinkedIn (Coresignal / Bright Data) & ZeroBounce.

Source authority priority order (enforced by apply_source_with_priority):
1. LinkedIn (Coresignal Company API / Bright Data LinkedIn Dataset & MCP)
2. Official Company Website (Tier 1 Deterministic)
3. ZeroBounce Email Validation & Domain Info
4. Web Search + LLM Extraction (Tier 2/3 fallback)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
from typing import Any, Optional
from urllib.parse import quote, urlparse

import httpx

from gtm_enrichment.config import Settings
from gtm_enrichment.schemas import (
    SOURCE_PRIORITY,
    EmailValidation,
    EnrichmentTier,
    GoldenRecord,
    ProvenanceField,
)
from gtm_enrichment.tiers.tier2_search import SearchSnippet

_TOP_LEVEL_FIELDS = (
    "company_name",
    "description",
    "industry",
    "headcount_range",
    "funding_stage",
    "hq_location",
)

# WHOIS privacy / registrar placeholder strings that must NEVER become company_name
_WHOIS_PRIVACY_MARKERS = (
    "not_found",
    "unchecked",
    "privacy",
    "redacted",
    "whoisguard",
    "domains by proxy",
    "contact privacy",
    "identity protect",
    "private registration",
    "data protected",
    "withheld for privacy",
    "perfect privacy",
)


@dataclass
class AuthoritySourceResult:
    """Normalized candidate fields & metadata from an authoritative external API."""

    tier: EnrichmentTier
    fields: dict[str, ProvenanceField[Any]] = field(default_factory=dict)
    mx_provider: Optional[ProvenanceField[str]] = None
    linkedin_url: Optional[str] = None
    email_validation: Optional[EmailValidation] = None
    domain_website_exists: Optional[str] = None
    error: Optional[str] = None


def _is_meaningful_str(val: Any) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _is_whois_privacy(name: str) -> bool:
    lower = name.strip().lower()
    if len(lower) < 2:
        return True
    return any(marker in lower for marker in _WHOIS_PRIVACY_MARKERS)


def _format_headcount(count: Any, size_range: Optional[str] = None) -> Optional[str]:
    if isinstance(count, (int, float)) and count > 0:
        return f"{int(count):,} employees"
    if _is_meaningful_str(size_range):
        return str(size_range).strip()
    return None


def _format_hq(data: dict[str, Any]) -> Optional[str]:
    hq_val = None
    for key in ("hq_full_address", "hq_location", "headquarters"):
        val = data.get(key)
        if _is_meaningful_str(val):
            hq_val = str(val).strip()
            break

    locations = data.get("locations")
    if hq_val:
        if "," not in hq_val and isinstance(locations, list):
            for loc in locations:
                if isinstance(loc, str) and loc.lower().startswith(hq_val.lower()):
                    return loc.strip()
        return hq_val

    parts = [
        str(data[k]).strip()
        for k in ("hq_city", "hq_state", "hq_country")
        if _is_meaningful_str(data.get(k))
    ]
    if parts:
        return ", ".join(parts)

    if isinstance(locations, list) and locations:
        first = locations[0]
        if _is_meaningful_str(first):
            return str(first).strip()
        if isinstance(first, dict):
            loc_parts = [
                str(first[k]).strip()
                for k in ("city", "state", "country", "country_code")
                if _is_meaningful_str(first.get(k))
            ]
            if loc_parts:
                return ", ".join(loc_parts)
    if _is_meaningful_str(data.get("country_code")):
        return str(data["country_code"]).strip()
    return None


def _linkedin_slug(linkedin_url: Optional[str]) -> Optional[str]:
    if not linkedin_url:
        return None
    path = urlparse(linkedin_url).path.strip("/")
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 2 and parts[0].lower() == "company":
        return parts[1]
    return None


def _parse_mcp_tool_json(resp_text: str) -> Optional[dict[str, Any]]:
    """Parse SSE or JSON-RPC MCP tool response and strip Bright Data security markers."""
    rpc_payload: Optional[dict[str, Any]] = None
    for line in resp_text.splitlines():
        if line.startswith("data: "):
            try:
                rpc_payload = json.loads(line[6:])
                break
            except Exception:
                continue
    if rpc_payload is None:
        try:
            rpc_payload = json.loads(resp_text)
        except Exception:
            return None

    content = rpc_payload.get("result", {}).get("content", [])
    if not isinstance(content, list) or not content:
        return None
    raw_text = content[0].get("text", "")
    if not isinstance(raw_text, str):
        return None
    if "_BEGIN=====\n" in raw_text:
        raw_text = raw_text.split("_BEGIN=====\n", 1)[1].split("\n=====UNTRUSTED_", 1)[0]
    try:
        parsed = json.loads(raw_text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _map_brightdata_record(
    data: dict[str, Any],
    fallback_linkedin_url: Optional[str] = None,
) -> AuthoritySourceResult:
    li_url = data.get("url")
    clean_li = (
        str(li_url).split("?")[0].rstrip("/")
        if _is_meaningful_str(li_url) and "linkedin.com/company/" in str(li_url).lower()
        else fallback_linkedin_url
    )
    source_url = clean_li or "https://www.linkedin.com"

    fields: dict[str, ProvenanceField[Any]] = {}
    name = data.get("name") or data.get("company_name")
    if _is_meaningful_str(name):
        name_s = str(name).strip()
        fields["company_name"] = ProvenanceField(
            value=name_s,
            confidence=0.95,
            source_url=source_url,
            evidence_snippet=f"Bright Data LinkedIn name: {name_s[:140]}",
            tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
        )

    about = data.get("about") or data.get("description")
    if _is_meaningful_str(about):
        about_s = str(about).strip()
        fields["description"] = ProvenanceField(
            value=about_s[:400],
            confidence=0.92,
            source_url=source_url,
            evidence_snippet=about_s[:180],
            tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
        )

    industries = data.get("industries") or data.get("industry")
    if _is_meaningful_str(industries):
        ind_s = str(industries).strip()
        fields["industry"] = ProvenanceField(
            value=ind_s,
            confidence=0.9,
            source_url=source_url,
            evidence_snippet=f"Bright Data LinkedIn industry: {ind_s}",
            tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
        )

    headcount = _format_headcount(
        data.get("employees_in_linkedin"),
        data.get("company_size"),
    )
    if headcount:
        fields["headcount_range"] = ProvenanceField(
            value=headcount,
            confidence=0.9,
            source_url=source_url,
            evidence_snippet=f"Bright Data LinkedIn employees: {headcount}",
            tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
        )

    hq = _format_hq(data)
    if hq:
        fields["hq_location"] = ProvenanceField(
            value=hq,
            confidence=0.9,
            source_url=source_url,
            evidence_snippet=f"Bright Data LinkedIn location: {hq}",
            tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
        )

    funding = data.get("funding")
    org_type = data.get("organization_type")
    if isinstance(funding, dict) and _is_meaningful_str(funding.get("last_round_type")):
        fund_s = str(funding["last_round_type"]).strip()
        fields["funding_stage"] = ProvenanceField(
            value=fund_s,
            confidence=0.88,
            source_url=source_url,
            evidence_snippet=f"Bright Data LinkedIn funding: {fund_s}",
            tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
        )
    elif _is_meaningful_str(org_type) and "public" in str(org_type).lower():
        fund_s = str(org_type).strip()
        fields["funding_stage"] = ProvenanceField(
            value=fund_s,
            confidence=0.88,
            source_url=source_url,
            evidence_snippet=f"Bright Data LinkedIn organization_type: {fund_s}",
            tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
        )

    return AuthoritySourceResult(
        tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
        fields=fields,
        linkedin_url=clean_li,
    )


def extract_linkedin_company_url(snippets: list[SearchSnippet]) -> Optional[str]:
    """Find a linkedin.com/company/<slug> URL from Tier 2 search snippets if available."""
    for s in snippets:
        url = s.url.strip()
        if "linkedin.com/company/" in url.lower():
            base = url.split("?")[0].rstrip("/")
            if base.lower().startswith("http"):
                return base
    return None


def apply_source_with_priority(
    record: GoldenRecord,
    result: AuthoritySourceResult,
) -> bool:
    """Merge non-null fields into record only when higher-authority or currently empty."""
    updated = False

    if result.linkedin_url and not record.linkedin_url:
        record.linkedin_url = result.linkedin_url
        updated = True

    if result.email_validation is not None:
        record.email_validation = result.email_validation
        updated = True

    if result.domain_website_exists == "true" and record.domain_reachable is None:
        record.domain_reachable = True

    new_prio = SOURCE_PRIORITY.get(result.tier, 99)

    for fname in _TOP_LEVEL_FIELDS:
        cand = result.fields.get(fname)
        if cand is None or cand.value is None:
            continue
        existing: ProvenanceField[Any] = getattr(record, fname)
        existing_prio = SOURCE_PRIORITY.get(existing.tier, 99)
        if existing.value is None or new_prio < existing_prio:
            setattr(record, fname, cand)
            updated = True

    if result.mx_provider is not None and result.mx_provider.value is not None:
        existing_mx = record.infra_signals.mx_provider
        if existing_mx.value is None or new_prio < SOURCE_PRIORITY.get(existing_mx.tier, 99):
            record.infra_signals.mx_provider = result.mx_provider
            updated = True

    return updated


async def fetch_coresignal_company(
    domain: str,
    settings: Settings,
    client: httpx.AsyncClient,
    timeout: float = 5.0,
) -> Optional[AuthoritySourceResult]:
    """Query Coresignal Multi-Source Company Enrich API directly by website domain."""
    if not settings.coresignal_api_key:
        return None

    url = f"{settings.coresignal_base_url.rstrip('/')}/company_multi_source/enrich?website={quote(domain)}"
    try:
        resp = await client.get(
            url,
            headers={
                "apikey": settings.coresignal_api_key,
                "accept": "application/json",
            },
            timeout=timeout,
        )
        if resp.status_code == 404:
            return AuthoritySourceResult(
                tier=EnrichmentTier.LINKEDIN_CORESIGNAL, error="not_found"
            )
        if resp.status_code >= 400:
            return AuthoritySourceResult(
                tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
                error=f"http_{resp.status_code}",
            )
        data = resp.json()
        if not isinstance(data, dict):
            return AuthoritySourceResult(
                tier=EnrichmentTier.LINKEDIN_CORESIGNAL, error="invalid_payload"
            )
    except Exception as exc:
        return AuthoritySourceResult(
            tier=EnrichmentTier.LINKEDIN_CORESIGNAL, error=type(exc).__name__
        )

    li_url = data.get("linkedin_url") or data.get("url")
    if _is_meaningful_str(li_url) and "linkedin.com/company/" in str(li_url).lower():
        clean_li = str(li_url).split("?")[0].rstrip("/")
        source_url = clean_li
    else:
        clean_li = None
        source_url = f"coresignal://company_multi_source?website={domain}"

    fields: dict[str, ProvenanceField[Any]] = {}
    name = data.get("company_name") or data.get("name")
    if _is_meaningful_str(name):
        fields["company_name"] = ProvenanceField(
            value=str(name).strip(),
            confidence=0.95,
            source_url=source_url,
            evidence_snippet=f"Coresignal LinkedIn company name: {str(name).strip()[:140]}",
            tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
        )

    desc = data.get("description") or data.get("description_enriched")
    if _is_meaningful_str(desc):
        desc_s = str(desc).strip()
        fields["description"] = ProvenanceField(
            value=desc_s[:400],
            confidence=0.92,
            source_url=source_url,
            evidence_snippet=desc_s[:180],
            tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
        )

    industry = data.get("industry")
    if _is_meaningful_str(industry):
        ind_s = str(industry).strip()
        fields["industry"] = ProvenanceField(
            value=ind_s,
            confidence=0.92,
            source_url=source_url,
            evidence_snippet=f"Coresignal LinkedIn industry: {ind_s}",
            tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
        )

    headcount = _format_headcount(
        data.get("employees_count"),
        data.get("size_range") or data.get("company_size"),
    )
    if headcount:
        fields["headcount_range"] = ProvenanceField(
            value=headcount,
            confidence=0.9,
            source_url=source_url,
            evidence_snippet=f"Coresignal LinkedIn headcount: {headcount}",
            tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
        )

    hq = _format_hq(data)
    if hq:
        fields["hq_location"] = ProvenanceField(
            value=hq,
            confidence=0.9,
            source_url=source_url,
            evidence_snippet=f"Coresignal LinkedIn HQ: {hq}",
            tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
        )

    funding = data.get("last_funding_round_name") or data.get("funding_stage")
    if _is_meaningful_str(funding):
        fund_s = str(funding).strip()
        fields["funding_stage"] = ProvenanceField(
            value=fund_s,
            confidence=0.88,
            source_url=source_url,
            evidence_snippet=f"Coresignal funding stage: {fund_s}",
            tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
        )

    return AuthoritySourceResult(
        tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
        fields=fields,
        linkedin_url=clean_li,
    )


def _select_best_brightdata_hit(
    hits: list[Any],
    domain: str,
    target_slug: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Select the flagship LinkedIn company hit, filtering out wrong-domain or 1-follower noise."""
    candidates: list[dict[str, Any]] = [h for h in hits if isinstance(h, dict)]
    if not candidates:
        return None

    dom = domain.lower().removeprefix("www.")
    dom_stem = dom.split(".")[0] if dom else ""

    def _matches_domain(h: dict[str, Any]) -> bool:
        if not dom:
            return True
        if target_slug and str(h.get("id") or "").lower() == target_slug.lower():
            return True
        simp = str(h.get("website_simplified") or "").strip().lower().removeprefix("www.")
        host = (urlparse(str(h.get("website") or "")).hostname or "").lower().removeprefix("www.")
        return simp == dom or host == dom

    domain_matched = [h for h in candidates if _matches_domain(h)]
    pool = domain_matched or (candidates if target_slug else [])
    if not pool:
        return None

    def _score(h: dict[str, Any]) -> tuple[int, int, int, int]:
        hid = str(h.get("id") or "").lower()
        parsed_w = urlparse(str(h.get("website") or ""))
        slug_exact = 1 if (target_slug and hid == target_slug.lower()) else 0
        stem_exact = 1 if (dom_stem and hid == dom_stem) else 0
        root_clean = 1 if (parsed_w.path.strip("/") == "" and not parsed_w.query) else 0
        followers = int(h.get("followers") or 0) if isinstance(h.get("followers"), (int, float)) else 0
        return (slug_exact, stem_exact, root_clean, followers)

    return max(pool, key=_score)


async def _fetch_brightdata_mcp_dataset(
    domain: str,
    linkedin_url: Optional[str],
    settings: Settings,
    client: httpx.AsyncClient,
    timeout: float,
) -> Optional[AuthoritySourceResult]:
    """Query Bright Data's 55M LinkedIn Company dataset via MCP search_dataset."""
    mcp_url = f"{settings.brightdata_mcp_url.rstrip('/')}?token={quote(settings.brightdata_api_key)}"
    base_headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    try:
        r_init = await client.post(
            mcp_url,
            headers=base_headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "gtm-enrichment-agent", "version": "0.1.0"},
                },
            },
            timeout=min(timeout, 5.0),
        )
        if r_init.status_code >= 400:
            return AuthoritySourceResult(
                tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
                error=f"mcp_init_{r_init.status_code}",
            )
        call_headers = dict(base_headers)
        if r_init.headers.get("mcp-session-id"):
            call_headers["mcp-session-id"] = r_init.headers["mcp-session-id"]
        await client.post(
            mcp_url,
            headers=call_headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            timeout=min(timeout, 3.0),
        )

        # Prefer exact LinkedIn slug if Tier 1 extracted it; otherwise search website_simplified
        slug = _linkedin_slug(linkedin_url)
        filters: list[dict[str, Any]] = []
        if slug:
            filters.append({"name": "id", "operator": "=", "value": slug})
        if domain:
            filters.append({"name": "website_simplified", "operator": "=", "value": domain})

        for idx, flt in enumerate(filters, start=2):
            r_call = await client.post(
                mcp_url,
                headers=call_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": idx,
                    "method": "tools/call",
                    "params": {
                        "name": "search_dataset",
                        "arguments": {
                            "dataset_id": settings.brightdata_linkedin_dataset_id,
                            "filter": flt,
                            "size": 10,
                        },
                    },
                },
                timeout=timeout,
            )
            if r_call.status_code >= 400:
                continue
            parsed = _parse_mcp_tool_json(r_call.text)
            hits = parsed.get("hits") if isinstance(parsed, dict) else None
            if isinstance(hits, list) and hits:
                best = _select_best_brightdata_hit(hits, domain=domain, target_slug=slug)
                if best is not None:
                    return _map_brightdata_record(best, fallback_linkedin_url=linkedin_url)

        return AuthoritySourceResult(
            tier=EnrichmentTier.LINKEDIN_BRIGHTDATA, error="mcp_not_found"
        )
    except Exception as exc:
        return AuthoritySourceResult(
            tier=EnrichmentTier.LINKEDIN_BRIGHTDATA, error=f"mcp_{type(exc).__name__}"
        )


async def fetch_brightdata_linkedin(
    linkedin_url: Optional[str],
    settings: Settings,
    client: httpx.AsyncClient,
    timeout: float = 8.0,
    domain: str = "",
) -> Optional[AuthoritySourceResult]:
    """Query Bright Data LinkedIn Company info via MCP 55M dataset (free-credit compatible) or REST scrape."""
    if not settings.brightdata_api_key or (not domain and not linkedin_url):
        return None

    # Primary: Bright Data MCP search_dataset (~0.9-2s, works on 5,000-credit free tier)
    mcp_res = await _fetch_brightdata_mcp_dataset(
        domain=domain,
        linkedin_url=linkedin_url,
        settings=settings,
        client=client,
        timeout=timeout,
    )
    if mcp_res is not None and mcp_res.fields:
        return mcp_res

    # Secondary: Direct Web Scraper REST API (works on paid/active dataset zones)
    if not linkedin_url:
        return mcp_res

    endpoint = "https://api.brightdata.com/datasets/v3/scrape"
    try:
        resp = await client.post(
            endpoint,
            params={
                "dataset_id": settings.brightdata_linkedin_dataset_id,
                "format": "json",
            },
            headers={
                "Authorization": f"Bearer {settings.brightdata_api_key}",
                "Content-Type": "application/json",
            },
            json=[{"url": linkedin_url}],
            timeout=timeout,
        )
        if resp.status_code == 202:
            return AuthoritySourceResult(
                tier=EnrichmentTier.LINKEDIN_BRIGHTDATA, error="async_snapshot_pending"
            )
        if resp.status_code >= 400:
            return AuthoritySourceResult(
                tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
                error=f"http_{resp.status_code}",
            )
        payload = resp.json()
        data = payload[0] if isinstance(payload, list) and payload else payload
        if not isinstance(data, dict) or data.get("error"):
            return AuthoritySourceResult(
                tier=EnrichmentTier.LINKEDIN_BRIGHTDATA,
                error=str(data.get("error") if isinstance(data, dict) else "empty_payload"),
            )
        return _map_brightdata_record(data, fallback_linkedin_url=linkedin_url)
    except Exception as exc:
        return AuthoritySourceResult(
            tier=EnrichmentTier.LINKEDIN_BRIGHTDATA, error=type(exc).__name__
        )


async def fetch_zerobounce_validation(
    email: Optional[str],
    settings: Settings,
    client: httpx.AsyncClient,
    timeout: float = 3.0,
) -> Optional[AuthoritySourceResult]:
    """Validate inbound lead email and pull domain registrant/ESP signals via ZeroBounce."""
    if not settings.zerobounce_api_key or not email:
        return None

    try:
        resp = await client.get(
            "https://api.zerobounce.net/v2/validate",
            params={
                "api_key": settings.zerobounce_api_key,
                "email": email,
                "domain_info": "true",
                "await": "true",
            },
            timeout=timeout,
        )
        if resp.status_code >= 400:
            return AuthoritySourceResult(
                tier=EnrichmentTier.ZEROBOUNCE, error=f"http_{resp.status_code}"
            )
        data = resp.json()
        if not isinstance(data, dict) or data.get("error"):
            return AuthoritySourceResult(
                tier=EnrichmentTier.ZEROBOUNCE,
                error=str(data.get("error") if isinstance(data, dict) else "invalid_payload"),
            )
    except Exception as exc:
        return AuthoritySourceResult(
            tier=EnrichmentTier.ZEROBOUNCE, error=type(exc).__name__
        )

    services_obj = data.get("domain_detected_services")
    detected_names: list[str] = []
    if isinstance(services_obj, dict):
        for bucket in ("services", "integrations"):
            items = services_obj.get(bucket)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict) and _is_meaningful_str(item.get("name")):
                        detected_names.append(str(item["name"]).strip())

    registrant = data.get("domain_registrant_company_name")
    clean_registrant = (
        str(registrant).strip()
        if _is_meaningful_str(registrant) and not _is_whois_privacy(str(registrant))
        else None
    )

    email_val = EmailValidation(
        status=data.get("status"),
        sub_status=data.get("sub_status"),
        free_email=data.get("free_email"),
        mx_found=data.get("mx_found"),
        smtp_provider=data.get("smtp_provider"),
        domain_website_exists=data.get("domain_website_exists"),
        domain_registrant_company_name=clean_registrant,
        domain_detected_services=detected_names,
    )

    fields: dict[str, ProvenanceField[Any]] = {}
    if clean_registrant:
        fields["company_name"] = ProvenanceField(
            value=clean_registrant,
            confidence=0.76,
            source_url="https://api.zerobounce.net/v2/validate",
            evidence_snippet=f"ZeroBounce domain_registrant_company_name: {clean_registrant}",
            tier=EnrichmentTier.ZEROBOUNCE,
        )

    mx_field: Optional[ProvenanceField[str]] = None
    smtp = data.get("smtp_provider")
    if _is_meaningful_str(smtp):
        smtp_s = str(smtp).strip()
        mx_field = ProvenanceField(
            value=smtp_s,
            confidence=0.88,
            source_url="https://api.zerobounce.net/v2/validate",
            evidence_snippet=f"ZeroBounce smtp_provider: {smtp_s}",
            tier=EnrichmentTier.ZEROBOUNCE,
        )

    return AuthoritySourceResult(
        tier=EnrichmentTier.ZEROBOUNCE,
        fields=fields,
        mx_provider=mx_field,
        email_validation=email_val,
        domain_website_exists=data.get("domain_website_exists"),
    )


async def run_authority_sources(
    domain: str,
    email: Optional[str],
    linkedin_url: Optional[str],
    settings: Settings,
    timeout: float = 6.0,
) -> list[AuthoritySourceResult]:
    """Run Coresignal, Bright Data, and ZeroBounce concurrently under timeout."""
    has_cs = bool(settings.coresignal_api_key)
    has_bd = bool(settings.brightdata_api_key and (domain or linkedin_url))
    has_zb = bool(settings.zerobounce_api_key and email)
    if not (has_cs or has_bd or has_zb):
        return []

    results: list[AuthoritySourceResult] = []
    async with httpx.AsyncClient() as client:
        tasks = []
        if has_cs:
            tasks.append(fetch_coresignal_company(domain, settings, client, timeout=timeout))
        if has_zb:
            tasks.append(fetch_zerobounce_validation(email, settings, client, timeout=min(timeout, 8.0)))
        if has_bd and not has_cs:
            tasks.append(
                fetch_brightdata_linkedin(
                    linkedin_url,
                    settings,
                    client,
                    timeout=timeout,
                    domain=domain,
                )
            )

        raw = await asyncio.gather(*tasks, return_exceptions=True)
        coresignal_populated = False
        for item in raw:
            if isinstance(item, AuthoritySourceResult):
                results.append(item)
                if item.tier == EnrichmentTier.LINKEDIN_CORESIGNAL and item.fields:
                    coresignal_populated = True

        # Fallback to Bright Data if Coresignal was configured but returned no company fields
        if has_cs and has_bd and not coresignal_populated:
            bd_res = await fetch_brightdata_linkedin(
                linkedin_url,
                settings,
                client,
                timeout=timeout,
                domain=domain,
            )
            if bd_res is not None:
                results.append(bd_res)

    return results
