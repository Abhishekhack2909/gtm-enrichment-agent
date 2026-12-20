"""Tests for Brian's source-priority waterfall (LinkedIn -> Website -> ZeroBounce -> LLM)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import httpx

from gtm_enrichment.config import Settings
from gtm_enrichment.orchestrator import EnrichmentOrchestrator
from gtm_enrichment.schemas import (
    EmailValidation,
    EnrichRequest,
    EnrichmentMode,
    EnrichmentTier,
    GoldenRecord,
    ProvenanceField,
)
from gtm_enrichment.tiers.authority_sources import (
    AuthoritySourceResult,
    apply_source_with_priority,
    fetch_brightdata_linkedin,
    fetch_coresignal_company,
    fetch_zerobounce_validation,
)
from gtm_enrichment.tiers.tier1_deterministic import Tier1Result, _clean_text
from gtm_enrichment.tiers.tier2_search import SearchSnippet
from gtm_enrichment.tiers.tier3_llm import Tier3Usage


def test_tier1_clean_text_extracts_company_linkedin_only():
    html_company = (
        '<html><body>'
        '<a href="https://www.linkedin.com/in/john-doe/">Founder</a>'
        '<a href="https://uk.linkedin.com/company/nebius/?trk=footer">LinkedIn</a>'
        '</body></html>'
    )
    _, meta = _clean_text(html_company)
    assert meta.get("linkedin_url") == "https://www.linkedin.com/company/nebius"

    html_personal_only = (
        '<html><body><a href="https://www.linkedin.com/in/founder/">Founder</a></body></html>'
    )
    _, meta2 = _clean_text(html_personal_only)
    assert "linkedin_url" not in meta2


def test_source_priority_merge_order():
    # Start with Website (Tier 1, priority 2) company_name and GPU signals
    rec = GoldenRecord(
        domain="acme.ai",
        domain_reachable=True,
        company_name=ProvenanceField(
            value="Acme Site Title",
            confidence=0.88,
            source_url="https://acme.ai",
            evidence_snippet="<title>Acme Site Title</title>",
            tier=EnrichmentTier.TIER_1_DETERMINISTIC,
        ),
    )
    rec.infra_signals.mx_provider = ProvenanceField(
        value="Google Workspace",
        confidence=0.98,
        source_url="dns://acme.ai#MX",
        evidence_snippet="MX resolved to Google Workspace",
        tier=EnrichmentTier.TIER_1_DETERMINISTIC,
    )

    # ZeroBounce (priority 3) must NOT overwrite Website (priority 2),
    # and MUST fill missing fields (or email_validation) cleanly.
    zb_res = AuthoritySourceResult(
        tier=EnrichmentTier.ZEROBOUNCE,
        fields={
            "company_name": ProvenanceField(
                value="Acme Registrant LLC",
                confidence=0.76,
                source_url="https://api.zerobounce.net/v2/validate",
                evidence_snippet="ZeroBounce domain_registrant_company_name: Acme Registrant LLC",
                tier=EnrichmentTier.ZEROBOUNCE,
            )
        },
        mx_provider=ProvenanceField(
            value="google",
            confidence=0.88,
            source_url="https://api.zerobounce.net/v2/validate",
            evidence_snippet="ZeroBounce smtp_provider: google",
            tier=EnrichmentTier.ZEROBOUNCE,
        ),
    )
    apply_source_with_priority(rec, zb_res)
    assert rec.company_name.value == "Acme Site Title"
    assert rec.company_name.tier == EnrichmentTier.TIER_1_DETERMINISTIC
    assert rec.infra_signals.mx_provider.value == "Google Workspace"

    # LinkedIn / Coresignal (priority 1) MUST overwrite Website (priority 2)
    li_res = AuthoritySourceResult(
        tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
        linkedin_url="https://www.linkedin.com/company/acme-ai",
        fields={
            "company_name": ProvenanceField(
                value="Acme AI",
                confidence=0.95,
                source_url="https://www.linkedin.com/company/acme-ai",
                evidence_snippet="Coresignal LinkedIn company name: Acme AI",
                tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
            ),
            "headcount_range": ProvenanceField(
                value="250 employees",
                confidence=0.9,
                source_url="https://www.linkedin.com/company/acme-ai",
                evidence_snippet="Coresignal LinkedIn headcount: 250 employees",
                tier=EnrichmentTier.LINKEDIN_CORESIGNAL,
            ),
        },
    )
    apply_source_with_priority(rec, li_res)
    assert rec.company_name.value == "Acme AI"
    assert rec.company_name.tier == EnrichmentTier.LINKEDIN_CORESIGNAL
    assert rec.headcount_range.value == "250 employees"
    assert rec.linkedin_url == "https://www.linkedin.com/company/acme-ai"


async def test_zerobounce_rejects_whois_privacy_placeholders():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "valid",
                "sub_status": "",
                "free_email": False,
                "mx_found": "true",
                "smtp_provider": "google",
                "domain_website_exists": "true",
                "domain_registrant_company_name": "Domains By Proxy, LLC",
                "domain_detected_services": {"services": [{"name": "Google Workspace"}]},
            },
        )

    transport = httpx.MockTransport(handler)
    settings = Settings(zerobounce_api_key="zb_test_key")
    async with httpx.AsyncClient(transport=transport) as client:
        res = await fetch_zerobounce_validation("alice@acme.ai", settings, client)

    assert res is not None
    assert res.email_validation is not None
    assert res.email_validation.status == "valid"
    assert res.email_validation.domain_detected_services == ["Google Workspace"]
    # Privacy proxy string must not populate company_name
    assert "company_name" not in res.fields


async def test_coresignal_and_brightdata_adapters_parse_mocked_responses():
    def handler(request: httpx.Request) -> httpx.Response:
        if "api.coresignal.com" in str(request.url):
            assert request.headers.get("apikey") == "cs_test_key"
            return httpx.Response(
                200,
                json={
                    "company_name": "Nebius",
                    "linkedin_url": "https://www.linkedin.com/company/nebius/",
                    "description": "AI cloud infrastructure built for ML teams.",
                    "industry": "Cloud Infrastructure",
                    "employees_count": 1200,
                    "hq_city": "Amsterdam",
                    "hq_country": "Netherlands",
                },
            )
        if "mcp.brightdata.com" in str(request.url):
            payload = json.loads(request.content.decode("utf-8"))
            method = payload.get("method")
            if method == "initialize":
                return httpx.Response(200, headers={"mcp-session-id": "sess-1"}, json={"jsonrpc": "2.0", "id": 1, "result": {}})
            if method == "notifications/initialized":
                return httpx.Response(200, json={})
            if method == "tools/call":
                inner = json.dumps({
                    "hits": [{
                        "id": "nebius",
                        "name": "Nebius",
                        "url": "https://www.linkedin.com/company/nebius",
                        "about": "European AI cloud platform.",
                        "industries": "Technology, Information and Internet",
                        "employees_in_linkedin": 2091,
                        "company_size": "1,001-5,000 employees",
                        "headquarters": "Amsterdam",
                        "locations": ["Amsterdam, NL", "San Francisco, US"],
                        "organization_type": "Public Company",
                    }]
                })
                return httpx.Response(
                    200,
                    json={
                        "jsonrpc": "2.0",
                        "id": payload.get("id"),
                        "result": {"content": [{"type": "text", "text": inner}]},
                    },
                )
        if "api.brightdata.com" in str(request.url):
            assert request.headers.get("Authorization") == "Bearer bd_test_key"
            body = json.loads(request.content.decode("utf-8"))
            assert body == [{"url": "https://www.linkedin.com/company/nebius"}]
            return httpx.Response(
                200,
                json=[
                    {
                        "name": "Nebius",
                        "about": "European AI cloud platform.",
                        "industries": "IT Services and IT Consulting",
                        "employees_in_linkedin": 1250,
                        "headquarters": "Amsterdam, North Holland",
                    }
                ],
            )
        return httpx.Response(404)

    settings = Settings(
        coresignal_api_key="cs_test_key",
        brightdata_api_key="bd_test_key",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        cs = await fetch_coresignal_company("nebius.com", settings, client)
        bd = await fetch_brightdata_linkedin(
            "https://www.linkedin.com/company/nebius", settings, client
        )

    assert cs is not None and cs.fields["company_name"].value == "Nebius"
    assert cs.fields["headcount_range"].value == "1,200 employees"
    assert cs.fields["hq_location"].value == "Amsterdam, Netherlands"

    assert bd is not None and bd.fields["company_name"].value == "Nebius"
    assert bd.fields["headcount_range"].value == "2,091 employees"
    assert bd.fields["hq_location"].value == "Amsterdam, NL"
    assert bd.fields["funding_stage"].value == "Public Company"


async def test_email_validation_is_not_leaked_across_cached_coworkers(tmp_path):
    settings = Settings(
        cache_db_path=str(tmp_path / "zb_cache.db"),
        zerobounce_api_key="zb_test",
    )
    orch = EnrichmentOrchestrator(settings=settings)
    t1_res = Tier1Result(
        record=GoldenRecord(
            domain="acme.com",
            lead_email="alice@acme.com",
            domain_reachable=True,
            company_name=ProvenanceField(
                value="Acme",
                confidence=0.95,
                source_url="https://acme.com",
                evidence_snippet="Acme",
                tier=EnrichmentTier.TIER_1_DETERMINISTIC,
            ),
        )
    )
    zb_auth = AuthoritySourceResult(
        tier=EnrichmentTier.ZEROBOUNCE,
        email_validation=EmailValidation(status="valid", domain_website_exists="true"),
    )

    with (
        patch("gtm_enrichment.orchestrator.run_tier1", new=AsyncMock(return_value=t1_res)),
        patch(
            "gtm_enrichment.orchestrator.run_authority_sources",
            new=AsyncMock(return_value=[zb_auth]),
        ),
        patch("gtm_enrichment.orchestrator.run_tier2_search", new=AsyncMock(return_value=[])),
        patch(
            "gtm_enrichment.orchestrator.run_tier3_llm",
            new=AsyncMock(return_value=Tier3Usage(provider="none")),
        ),
    ):
        first = await orch.enrich(
            EnrichRequest(email="alice@acme.com", mode=EnrichmentMode.DEEP),
            task_id="t1",
        )
        second = await orch.enrich(
            EnrichRequest(email="bob@acme.com", mode=EnrichmentMode.DEEP),
            task_id="t2",
        )

    assert first.record.email_validation is not None
    assert first.record.email_validation.status == "valid"
    assert second.telemetry.cache_hit is True
    assert second.record.lead_email == "bob@acme.com"
    assert second.record.email_validation is None


async def test_fast_mode_skips_external_apis_unless_requested(tmp_path):
    settings = Settings(
        cache_db_path=str(tmp_path / "fast_skip.db"),
        coresignal_api_key="cs_key",
        zerobounce_api_key="zb_key",
    )
    orch = EnrichmentOrchestrator(settings=settings)
    t1_res = Tier1Result(
        record=GoldenRecord(
            domain="acme.com",
            domain_reachable=True,
            company_name=ProvenanceField(
                value="Acme",
                confidence=0.9,
                tier=EnrichmentTier.TIER_1_DETERMINISTIC,
            ),
        )
    )

    with (
        patch("gtm_enrichment.orchestrator.run_tier1", new=AsyncMock(return_value=t1_res)),
        patch(
            "gtm_enrichment.orchestrator.run_authority_sources",
            new=AsyncMock(return_value=[]),
        ) as mock_auth,
    ):
        res = await orch.enrich(
            EnrichRequest(email="alice@acme.com", mode=EnrichmentMode.FAST),
            task_id="f1",
        )
        assert mock_auth.call_count == 0
        assert res.telemetry.tiers_executed == [EnrichmentTier.TIER_1_DETERMINISTIC]

        await orch.enrich(
            EnrichRequest(
                email="alice@acme.com",
                mode=EnrichmentMode.FAST,
                bypass_cache=True,
                use_external_sources=True,
            ),
            task_id="f2",
        )
        assert mock_auth.call_count == 1


async def test_brightdata_disambiguates_flagship_over_low_follower_noise():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(200, headers={"mcp-session-id": "s-1"}, json={"jsonrpc": "2.0", "id": 1, "result": {}})
        if method == "notifications/initialized":
            return httpx.Response(200, json={})
        inner = json.dumps({
            "hits": [
                {
                    "id": "stripes-co",
                    "name": "Stripes Co",
                    "website": "https://stripe.com/",
                    "website_simplified": "stripe.com",
                    "followers": 1,
                },
                {
                    "id": "stripe-partner-ecosystem",
                    "name": "Stripe Partner Ecosystem",
                    "website": "https://stripe.com/partners/become-a-partner",
                    "website_simplified": "stripe.com",
                    "followers": 8354,
                },
                {
                    "id": "stripe",
                    "name": "Stripe",
                    "url": "https://www.linkedin.com/company/stripe",
                    "website": "https://stripe.com/",
                    "website_simplified": "stripe.com",
                    "followers": 1545227,
                    "employees_in_linkedin": 8500,
                },
            ]
        })
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": payload.get("id"), "result": {"content": [{"type": "text", "text": inner}]}},
        )

    settings = Settings(brightdata_api_key="bd_test_key")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await fetch_brightdata_linkedin(None, settings, client, domain="stripe.com")

    assert res is not None
    assert res.fields["company_name"].value == "Stripe"
    assert res.linkedin_url == "https://www.linkedin.com/company/stripe"
