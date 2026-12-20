"""Task 1 tests: strict verbatim grounding gate and value-support checks."""

from gtm_enrichment.schemas import EnrichmentTier, GoldenRecord
from gtm_enrichment.tiers.tier3_llm import _validate_and_apply


def test_prefix_bypass_rejected():
    rec = GoldenRecord(domain="example.com")
    allowed = {
        "https://example.com/about": "we build fast gpu clouds in europe for ai startups and enterprises."
    }
    out = {
        "funding_stage": {
            "value": "Series C",
            "confidence": 0.9,
            "source_url": "https://example.com/about",
            "evidence_snippet": "we build fast gpu clouds in europe. Raised a 500M Series C led by Sequoia",
        }
    }
    _validate_and_apply(out, allowed, rec, confidence_threshold=0.75)
    assert rec.funding_stage.value is None
    assert rec.funding_stage.tier == EnrichmentTier.ABSTAINED
    assert rec.funding_stage.abstention_reason == "Rejected by grounding gate: non-verbatim evidence"


def test_verbatim_quote_unsupported_value_rejected():
    rec = GoldenRecord(domain="example.com")
    allowed = {
        "https://example.com/about": "we build fast gpu clouds in europe for ai startups and enterprises."
    }
    out = {
        "hq_location": {
            "value": "San Francisco, California",
            "confidence": 0.9,
            "source_url": "https://example.com/about",
            "evidence_snippet": "we build fast gpu clouds in europe for ai startups",
        }
    }
    _validate_and_apply(out, allowed, rec, confidence_threshold=0.75)
    assert rec.hq_location.value is None
    assert rec.hq_location.tier == EnrichmentTier.ABSTAINED
    assert rec.hq_location.abstention_reason == "Rejected by grounding gate: value not supported by evidence"


def test_supported_value_accepted():
    rec = GoldenRecord(domain="example.com")
    allowed = {
        "https://example.com/about": "acme corp is an ai cloud platform headquartered in amsterdam."
    }
    out = {
        "industry": {
            "value": "AI cloud platform",
            "confidence": 0.9,
            "source_url": "https://example.com/about",
            "evidence_snippet": "acme corp is an ai cloud platform headquartered in amsterdam.",
        }
    }
    _validate_and_apply(out, allowed, rec, confidence_threshold=0.75)
    assert rec.industry.value == "AI cloud platform"
    assert rec.industry.tier == EnrichmentTier.TIER_3_LLM_EXTRACTION


def test_boolean_hiring_with_unrelated_evidence_rejected():
    rec = GoldenRecord(domain="example.com")
    allowed = {
        "https://example.com/about": "our platform offers low latency gpu clusters for training."
    }
    out = {
        "ai_ml_hiring": {
            "value": True,
            "confidence": 0.9,
            "source_url": "https://example.com/about",
            "evidence_snippet": "our platform offers low latency gpu clusters",
        }
    }
    _validate_and_apply(out, allowed, rec, confidence_threshold=0.75)
    assert rec.infra_signals.ai_ml_hiring.value is None
    assert rec.infra_signals.ai_ml_hiring.tier == EnrichmentTier.ABSTAINED
    assert rec.infra_signals.ai_ml_hiring.abstention_reason == "Rejected by grounding gate: no hiring phrase in evidence"


def test_hiring_gate_rejects_marketing_engineers_and_bare_title():
    rec1 = GoldenRecord(domain="example.com")
    allowed1 = {
        "https://example.com/careers": "our engineers solve some of the hardest technical problems in ai."
    }
    _validate_and_apply(
        {
            "ai_ml_hiring": {
                "value": True,
                "confidence": 0.9,
                "source_url": "https://example.com/careers",
                "evidence_snippet": "Our engineers solve some of the hardest technical problems in AI.",
            }
        },
        allowed1,
        rec1,
        confidence_threshold=0.75,
    )
    assert rec1.infra_signals.ai_ml_hiring.value is None
    assert rec1.infra_signals.ai_ml_hiring.abstention_reason == "Rejected by grounding gate: no hiring phrase in evidence"

    rec2 = GoldenRecord(domain="example.com")
    allowed2 = {"https://example.com/careers": "ai research engineer"}
    _validate_and_apply(
        {
            "ai_ml_hiring": {
                "value": True,
                "confidence": 0.9,
                "source_url": "https://example.com/careers",
                "evidence_snippet": "AI Research Engineer",
            }
        },
        allowed2,
        rec2,
        confidence_threshold=0.75,
    )
    assert rec2.infra_signals.ai_ml_hiring.value is None
    assert rec2.infra_signals.ai_ml_hiring.abstention_reason == "Rejected by grounding gate: no hiring phrase in evidence"


def test_hiring_gate_accepts_explicit_ai_hiring_phrase():
    rec = GoldenRecord(domain="example.com")
    allowed = {
        "https://example.com/careers": "we're hiring ai research engineers to build inference infrastructure."
    }
    _validate_and_apply(
        {
            "ai_ml_hiring": {
                "value": True,
                "confidence": 0.9,
                "source_url": "https://example.com/careers",
                "evidence_snippet": "We're hiring AI Research Engineers to build inference infrastructure.",
            }
        },
        allowed,
        rec,
        confidence_threshold=0.75,
    )
    assert rec.infra_signals.ai_ml_hiring.value is True
    assert rec.infra_signals.ai_ml_hiring.tier == EnrichmentTier.TIER_3_LLM_EXTRACTION


def test_short_evidence_rejected():
    rec = GoldenRecord(domain="example.com")
    allowed = {"https://example.com/about": "ai cloud platform"}
    out = {
        "industry": {
            "value": "AI cloud",
            "confidence": 0.9,
            "source_url": "https://example.com/about",
            "evidence_snippet": "ai cloud",
        }
    }
    _validate_and_apply(out, allowed, rec, confidence_threshold=0.75)
    assert rec.industry.value is None
    assert rec.industry.tier == EnrichmentTier.ABSTAINED
    assert rec.industry.abstention_reason == "Rejected by grounding gate: non-verbatim evidence"


async def test_orchestrator_never_returns_ungrounded_tier3_field(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch
    from gtm_enrichment.config import Settings
    from gtm_enrichment.orchestrator import EnrichmentOrchestrator
    from gtm_enrichment.schemas import EnrichRequest, EnrichmentMode
    from gtm_enrichment.tiers.tier1_deterministic import Tier1Result

    settings = Settings(
        cache_db_path=str(tmp_path / "inv.db"),
        nebius_api_key="dummy-key-for-mock",
    )
    orch = EnrichmentOrchestrator(settings=settings)

    t1 = Tier1Result(
        record=GoldenRecord(domain="example.com", domain_reachable=True),
        fetched_pages={
            "https://example.com/about": "example corp is an ai cloud company in amsterdam."
        },
    )
    fake_llm_json = (
        '{"industry":{"value":"AI cloud","confidence":0.9,"source_url":"https://example.com/about",'
        '"evidence_snippet":"example corp is an ai cloud company"},'
        '"hq_location":{"value":"Paris","confidence":0.9,"source_url":"https://example.com/about",'
        '"evidence_snippet":"headquartered in Paris"}}'
    )
    fake_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=fake_llm_json))],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50),
    )

    with (
        patch("gtm_enrichment.orchestrator.run_tier1", new=AsyncMock(return_value=t1)),
        patch("gtm_enrichment.orchestrator.run_tier2_search", new=AsyncMock(return_value=[])),
        patch(
            "gtm_enrichment.tiers.tier3_llm.AsyncOpenAI.chat",
            create=True,
        ),
        patch("gtm_enrichment.tiers.tier3_llm.AsyncOpenAI") as mock_client_cls,
    ):
        mock_client = mock_client_cls.return_value
        mock_client.chat.completions.create = AsyncMock(return_value=fake_resp)
        res = await orch.enrich(
            EnrichRequest(domain="example.com", mode=EnrichmentMode.DEEP, latency_budget_ms=5000),
            task_id="task_inv",
        )

    rec = res.record
    for f in (
        rec.company_name,
        rec.description,
        rec.industry,
        rec.headcount_range,
        rec.funding_stage,
        rec.hq_location,
        rec.infra_signals.ai_ml_hiring,
        rec.infra_signals.pricing_model,
    ):
        if f.tier == EnrichmentTier.TIER_3_LLM_EXTRACTION and f.value is not None:
            assert f.source_url
            assert f.evidence_snippet
    assert rec.industry.value == "AI cloud"
    assert rec.hq_location.value is None


def test_hq_location_rejects_distributed_team_sentence():
    rec = GoldenRecord(domain="linear.app")
    allowed = {
        "https://linear.app/about": "our team is distributed across north america and europe."
    }
    _validate_and_apply(
        {
            "hq_location": {
                "value": "North America and Europe",
                "confidence": 0.9,
                "source_url": "https://linear.app/about",
                "evidence_snippet": "Our team is distributed across North America and Europe",
            }
        },
        allowed,
        rec,
        confidence_threshold=0.75,
    )
    assert rec.hq_location.value is None
    assert rec.hq_location.tier == EnrichmentTier.ABSTAINED
    assert rec.hq_location.abstention_reason == "Rejected by grounding gate: value not supported by evidence"


def test_whole_word_token_matching_rejects_substring_only():
    rec = GoldenRecord(domain="example.com")
    allowed = {
        "https://example.com/about": "we manufacture ergonomic wooden chairs in berlin."
    }
    _validate_and_apply(
        {
            "industry": {
                "value": "chair",
                "confidence": 0.9,
                "source_url": "https://example.com/about",
                "evidence_snippet": "we manufacture ergonomic wooden chairs in berlin.",
            }
        },
        allowed,
        rec,
        confidence_threshold=0.75,
    )
    # "chair" != "chairs" under exact whole-word token match
    assert rec.industry.value is None
    assert rec.industry.tier == EnrichmentTier.ABSTAINED


def test_headcount_rejects_developer_count_and_accepts_employees():
    rec1 = GoldenRecord(domain="github.com")
    allowed1 = {
        "https://github.com": "over 100m developers build and ship software on github every day."
    }
    _validate_and_apply(
        {
            "headcount_range": {
                "value": "100M+",
                "confidence": 0.9,
                "source_url": "https://github.com",
                "evidence_snippet": "over 100m developers build and ship software on github",
            }
        },
        allowed1,
        rec1,
        confidence_threshold=0.75,
    )
    assert rec1.headcount_range.value is None
    assert rec1.headcount_range.tier == EnrichmentTier.ABSTAINED

    rec2 = GoldenRecord(domain="datadoghq.com")
    allowed2 = {
        "https://careers.datadoghq.com": "our 8,100+ employees help organizations across the globe."
    }
    _validate_and_apply(
        {
            "headcount_range": {
                "value": "8,100+",
                "confidence": 0.9,
                "source_url": "https://careers.datadoghq.com",
                "evidence_snippet": "our 8,100+ employees help organizations across the globe.",
            }
        },
        allowed2,
        rec2,
        confidence_threshold=0.75,
    )
    assert rec2.headcount_range.value == "8,100+"
    assert rec2.headcount_range.tier == EnrichmentTier.TIER_3_LLM_EXTRACTION


def test_company_name_rejects_founder_names():
    for domain, founder, snippet in [
        ("apollo.io", "Tim Zheng", "Apollo was founded by Tim Zheng in San Francisco."),
        ("typeform.com", "David Okuniev", "Typeform co-founder David Okuniev launched the product."),
    ]:
        rec = GoldenRecord(domain=domain)
        allowed = {f"https://{domain}/about": snippet.lower()}
        _validate_and_apply(
            {
                "company_name": {
                    "value": founder,
                    "confidence": 0.9,
                    "source_url": f"https://{domain}/about",
                    "evidence_snippet": snippet,
                }
            },
            allowed,
            rec,
            confidence_threshold=0.75,
        )
        assert rec.company_name.value is None
        assert rec.company_name.tier == EnrichmentTier.ABSTAINED


async def test_tier1_jsonld_graph_and_affix_brand_extraction():
    from unittest.mock import AsyncMock, patch
    from gtm_enrichment.tiers.tier1_deterministic import _clean_text, run_tier1

    html_graph = (
        '<html><head><title>The AI CRM</title>'
        '<script type="application/ld+json">'
        '{"@graph": [{"url": "https://folk.app", "name": "folk", "@type": "Organization"}]}'
        '</script></head><body>Hello</body></html>'
    )
    _, meta = _clean_text(html_graph)
    assert meta.get("jsonld_org_name") == "folk"

    with (
        patch(
            "gtm_enrichment.tiers.tier1_deterministic.check_host_safety_async",
            new=AsyncMock(return_value=(True, False, False)),
        ),
        patch(
            "gtm_enrichment.tiers.tier1_deterministic.lookup_mx_async",
            new=AsyncMock(return_value=(True, "Google Workspace")),
        ),
        patch(
            "gtm_enrichment.tiers.tier1_deterministic._fetch_page",
            new=AsyncMock(return_value=("https://squareup.com/us/en", "Payments", {"og_site_name": "Square", "title": "Power your entire business | Square"}, False)),
        ),
    ):
        res = await run_tier1("squareup.com", timeout=2.0)
        assert res.record.company_name.value == "Square"
        assert res.record.company_name.tier == EnrichmentTier.TIER_1_DETERMINISTIC


async def test_tier1_waf_403_429_sets_explicit_abstention_reason():
    from unittest.mock import AsyncMock, patch
    from gtm_enrichment.tiers.tier1_deterministic import run_tier1

    with (
        patch(
            "gtm_enrichment.tiers.tier1_deterministic.check_host_safety_async",
            new=AsyncMock(return_value=(True, False, False)),
        ),
        patch(
            "gtm_enrichment.tiers.tier1_deterministic.lookup_mx_async",
            new=AsyncMock(return_value=(True, "Google Workspace")),
        ),
        patch(
            "gtm_enrichment.tiers.tier1_deterministic._fetch_page",
            new=AsyncMock(return_value=("https://blocked.example.com", None, {"http_status": "403"}, False)),
        ),
    ):
        res = await run_tier1("blocked.example.com", timeout=2.0)
        assert res.record.company_name.value is None
        assert res.record.company_name.tier == EnrichmentTier.ABSTAINED
        assert "HTTP 403" in (res.record.company_name.abstention_reason or "")
