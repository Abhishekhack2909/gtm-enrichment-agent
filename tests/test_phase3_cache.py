"""Phase 3 tests: SQLite TTL cache, bypass_cache, and /metrics telemetry."""

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from gtm_enrichment.app import create_app
from gtm_enrichment.cache import EnrichmentCache
from gtm_enrichment.config import Settings
from gtm_enrichment.orchestrator import EnrichmentOrchestrator
from gtm_enrichment.schemas import (
    EnrichRequest,
    EnrichmentMode,
    EnrichmentTier,
    GoldenRecord,
    ProvenanceField,
)
from gtm_enrichment.tiers.tier1_deterministic import Tier1Result


def test_cache_ttl_expiry(tmp_path):
    db_file = str(tmp_path / "cache.db")
    cache = EnrichmentCache(db_path=db_file, ttl_seconds=60)
    rec = GoldenRecord(domain="nebius.com", domain_reachable=True)
    cache.set("nebius.com", EnrichmentMode.FAST, rec)

    hit = cache.get("nebius.com", EnrichmentMode.FAST)
    assert hit is not None
    assert hit.domain == "nebius.com"

    # Expired TTL should miss
    expired_cache = EnrichmentCache(db_path=db_file, ttl_seconds=-1)
    expired_cache.set("expired.com", EnrichmentMode.FAST, GoldenRecord(domain="expired.com"))
    assert expired_cache.get("expired.com", EnrichmentMode.FAST) is None


async def test_orchestrator_cache_hit_and_bypass(tmp_path):
    settings = Settings(cache_db_path=str(tmp_path / "orch_cache.db"))
    orch = EnrichmentOrchestrator(settings=settings)
    sample = Tier1Result(
        record=GoldenRecord(
            domain="nebius.com",
            domain_reachable=True,
            company_name=ProvenanceField(value="Nebius", confidence=0.95),
        )
    )

    with patch(
        "gtm_enrichment.orchestrator.run_tier1",
        new=AsyncMock(return_value=sample),
    ) as mock_t1:
        first = await orch.enrich(
            EnrichRequest(domain="nebius.com", mode=EnrichmentMode.FAST), "t1"
        )
        second = await orch.enrich(
            EnrichRequest(domain="nebius.com", mode=EnrichmentMode.FAST), "t2"
        )
        bypassed = await orch.enrich(
            EnrichRequest(
                domain="nebius.com", mode=EnrichmentMode.FAST, bypass_cache=True
            ),
            "t3",
        )

    assert mock_t1.call_count == 2
    assert first.telemetry.cache_hit is False
    assert second.telemetry.cache_hit is True
    assert second.telemetry.tiers_executed == [EnrichmentTier.CACHE]
    assert second.telemetry.estimated_cost_usd == 0.0
    assert bypassed.telemetry.cache_hit is False

    snap = orch.metrics_snapshot()
    assert snap["total_requests"] == 3
    assert snap["cache_hits"] == 1


def test_metrics_endpoint(tmp_path):
    settings = Settings(cache_db_path=str(tmp_path / "api_cache.db"))
    orch = EnrichmentOrchestrator(settings=settings)
    client = TestClient(create_app(orchestrator=orch))

    res = client.get("/metrics")
    assert res.status_code == 200
    body = res.json()
    assert body["total_requests"] == 0
    assert "cache_storage" in body


async def test_cache_does_not_leak_email_between_coworkers(tmp_path):
    settings = Settings(cache_db_path=str(tmp_path / "coworkers.db"))
    orch = EnrichmentOrchestrator(settings=settings)
    sample = Tier1Result(
        record=GoldenRecord(
            domain="acme.com",
            lead_email="alice@acme.com",
            domain_reachable=True,
            company_name=ProvenanceField(value="Acme", confidence=0.95),
        )
    )

    with patch("gtm_enrichment.orchestrator.run_tier1", new=AsyncMock(return_value=sample)):
        r1 = await orch.enrich(EnrichRequest(email="alice@acme.com", mode=EnrichmentMode.FAST), "t1")
        r2 = await orch.enrich(EnrichRequest(email="bob@acme.com", mode=EnrichmentMode.FAST), "t2")
        r3 = await orch.enrich(EnrichRequest(domain="acme.com", mode=EnrichmentMode.FAST), "t3")

    assert r1.record.lead_email == "alice@acme.com"
    assert r2.telemetry.cache_hit is True
    assert r2.record.lead_email == "bob@acme.com"
    assert r2.record.company_name.value == "Acme"
    assert r3.telemetry.cache_hit is True
    assert r3.record.lead_email is None


async def test_cache_does_not_leak_email_between_gmail_users(tmp_path):
    settings = Settings(cache_db_path=str(tmp_path / "gmail.db"))
    orch = EnrichmentOrchestrator(settings=settings)

    r1 = await orch.enrich(EnrichRequest(email="alice.dev@gmail.com", mode=EnrichmentMode.FAST), "g1")
    r2 = await orch.enrich(EnrichRequest(email="bob.ops@gmail.com", mode=EnrichmentMode.FAST), "g2")

    assert r1.record.lead_email == "alice.dev@gmail.com"
    assert r2.telemetry.cache_hit is True
    assert r2.record.lead_email == "bob.ops@gmail.com"
    assert r2.record.is_free_email_provider is True
