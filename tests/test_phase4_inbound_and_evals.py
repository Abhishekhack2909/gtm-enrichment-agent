"""Phase 4 tests: inbound email triage, latency budget SLA, and eval scoring."""

import asyncio
from unittest.mock import AsyncMock, patch

from gtm_enrichment.config import Settings
from gtm_enrichment.orchestrator import EnrichmentOrchestrator
from gtm_enrichment.schemas import EnrichRequest, EnrichmentMode
from evals.run_evals import check_provenance_coverage, percentile


def test_email_domain_extraction():
    req = EnrichRequest(email="  Jane.Doe@Nebius.com ")
    assert req.email == "jane.doe@nebius.com"
    assert req.domain == "nebius.com"
    assert req.mode == EnrichmentMode.FAST


async def test_free_email_fast_path(tmp_path):
    orch = EnrichmentOrchestrator(
        settings=Settings(cache_db_path=str(tmp_path / "free.db"))
    )
    res = await orch.enrich(
        EnrichRequest(email="alex.dev@gmail.com", latency_budget_ms=500),
        task_id="task_free",
    )
    assert res.record.is_free_email_provider is True
    assert res.record.lead_email == "alex.dev@gmail.com"
    assert res.telemetry.sla_met is True
    assert res.telemetry.latency_ms < 100.0
    assert res.record.company_name.value is None


async def test_latency_budget_graceful_timeout(tmp_path):
    orch = EnrichmentOrchestrator(
        settings=Settings(cache_db_path=str(tmp_path / "timeout.db"))
    )

    async def slow_tier1(*args, **kwargs):
        await asyncio.sleep(0.5)

    with patch("gtm_enrichment.orchestrator.run_tier1", new=AsyncMock(side_effect=slow_tier1)):
        res = await orch.enrich(
            EnrichRequest(domain="slow-site.com", latency_budget_ms=100),
            task_id="task_timeout",
        )

    assert res.telemetry.timed_out_early is True
    assert res.telemetry.sla_met is False
    assert res.record.domain == "slow-site.com"


def test_eval_percentile_and_provenance_helpers():
    assert percentile([100.0, 200.0, 300.0, 400.0], 50) == 200.0
    assert percentile([100.0, 200.0, 300.0, 400.0], 95) == 400.0
