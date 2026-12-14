"""Phase 2 tests: waterfall routing, MX classification, and grounding gate."""

from unittest.mock import AsyncMock, patch

from gtm_enrichment.config import Settings
from gtm_enrichment.orchestrator import EnrichmentOrchestrator
from gtm_enrichment.schemas import EnrichRequest, EnrichmentMode, EnrichmentTier, GoldenRecord
from gtm_enrichment.tiers.tier1_deterministic import Tier1Result, _classify_mx
from gtm_enrichment.tiers.tier3_llm import _validate_and_apply


def test_mx_classification():
    assert _classify_mx(["aspmx.l.google.com"]) == "Google Workspace"
    assert _classify_mx(["nebius-com.mail.protection.outlook.com"]) == "Microsoft 365"
    assert _classify_mx(["mx1.custommail.io"]) == "Custom (mx1.custommail.io)"


def test_grounding_gate_rejects_unverified_url():
    record = GoldenRecord(domain="example.com")
    allowed = {"https://example.com/about"}
    llm_output = {
        "industry": {
            "value": "AI Cloud",
            "confidence": 0.9,
            "source_url": "https://example.com/about",
            "evidence_snippet": "We build AI cloud infrastructure.",
        },
        "funding_stage": {
            "value": "Series C",
            "confidence": 0.95,
            "source_url": "https://hallucinated-source.fake/news",
            "evidence_snippet": "Raised $500M Series C",
        },
    }

    _validate_and_apply(llm_output, allowed, record, confidence_threshold=0.75)

    assert record.industry.value == "AI Cloud"
    assert record.industry.tier == EnrichmentTier.TIER_3_LLM_EXTRACTION

    assert record.funding_stage.value is None
    assert record.funding_stage.tier == EnrichmentTier.ABSTAINED
    assert "grounding gate" in (record.funding_stage.abstention_reason or "").lower()


async def test_unreachable_domain_stops_at_tier1(tmp_path):
    orch = EnrichmentOrchestrator(settings=Settings(cache_db_path=str(tmp_path / "p2a.db")))
    with (
        patch(
            "gtm_enrichment.orchestrator.run_tier1",
            new=AsyncMock(
                return_value=Tier1Result(
                    record=GoldenRecord(domain="dead-domain.invalid", domain_reachable=False)
                )
            ),
        ),
        patch("gtm_enrichment.orchestrator.run_tier2_search", new=AsyncMock()) as mock_t2,
        patch("gtm_enrichment.orchestrator.run_tier3_llm", new=AsyncMock()) as mock_t3,
    ):
        res = await orch.enrich(
            EnrichRequest(domain="dead-domain.invalid", mode=EnrichmentMode.DEEP),
            task_id="task_test1",
        )

    assert res.record.domain_reachable is False
    assert res.telemetry.tiers_executed == [EnrichmentTier.TIER_1_DETERMINISTIC]
    mock_t2.assert_not_called()
    mock_t3.assert_not_called()


async def test_fast_mode_stops_at_tier1(tmp_path):
    orch = EnrichmentOrchestrator(settings=Settings(cache_db_path=str(tmp_path / "p2b.db")))
    with (
        patch(
            "gtm_enrichment.orchestrator.run_tier1",
            new=AsyncMock(
                return_value=Tier1Result(
                    record=GoldenRecord(domain="nebius.com", domain_reachable=True)
                )
            ),
        ),
        patch("gtm_enrichment.orchestrator.run_tier2_search", new=AsyncMock()) as mock_t2,
    ):
        res = await orch.enrich(
            EnrichRequest(domain="nebius.com", mode=EnrichmentMode.FAST),
            task_id="task_test2",
        )

    assert res.telemetry.tiers_executed == [EnrichmentTier.TIER_1_DETERMINISTIC]
    mock_t2.assert_not_called()
