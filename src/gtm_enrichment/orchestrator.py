"""Waterfall orchestrator: Tier 1 -> early exit or Tier 2 Search -> Tier 3 LLM."""

from __future__ import annotations

import asyncio
import time
from typing import Optional

from gtm_enrichment.cache import EnrichmentCache
from gtm_enrichment.config import Settings, get_settings
from gtm_enrichment.schemas import (
    EnrichRequest,
    EnrichResponse,
    EnrichmentMode,
    EnrichmentTier,
    GoldenRecord,
    TelemetryMetrics,
)
from gtm_enrichment.tiers.tier1_deterministic import run_tier1
from gtm_enrichment.tiers.tier2_search import run_tier2_search
from gtm_enrichment.tiers.tier3_llm import run_tier3_llm

_CORE_FIELDS = (
    "company_name",
    "description",
    "industry",
    "headcount_range",
    "funding_stage",
    "hq_location",
)


def _missing_fields(record: GoldenRecord, threshold: float) -> list[str]:
    missing: list[str] = []
    for fname in _CORE_FIELDS:
        field = getattr(record, fname)
        if field.value is None or field.confidence < threshold:
            missing.append(fname)
    if (
        record.infra_signals.ai_ml_hiring.value is None
        or record.infra_signals.ai_ml_hiring.confidence < threshold
    ):
        missing.append("ai_ml_hiring")
    if (
        record.infra_signals.pricing_model.value is None
        or record.infra_signals.pricing_model.confidence < threshold
    ):
        missing.append("pricing_model")
    return missing


class EnrichmentOrchestrator:
    """Coordinates waterfall execution, caching, early stopping, and telemetry."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        cache: Optional[EnrichmentCache] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.cache = cache or EnrichmentCache(
            db_path=self.settings.cache_db_path,
            ttl_seconds=self.settings.cache_ttl_seconds,
        )
        self.total_requests = 0
        self.cache_hits = 0
        self.sla_passes = 0
        self.total_cost_usd = 0.0
        self.total_latency_ms = 0.0

    def metrics_snapshot(self) -> dict[str, object]:
        hit_rate = (
            round(self.cache_hits / self.total_requests, 4)
            if self.total_requests
            else 0.0
        )
        sla_rate = (
            round(self.sla_passes / self.total_requests, 4)
            if self.total_requests
            else 1.0
        )
        avg_latency = (
            round(self.total_latency_ms / self.total_requests, 2)
            if self.total_requests
            else 0.0
        )
        return {
            "total_requests": self.total_requests,
            "cache_hits": self.cache_hits,
            "cache_hit_rate": hit_rate,
            "sla_pass_rate": sla_rate,
            "avg_latency_ms": avg_latency,
            "total_estimated_cost_usd": round(self.total_cost_usd, 6),
            "cache_storage": self.cache.stats(),
        }

    async def enrich(self, req: EnrichRequest, task_id: str) -> EnrichResponse:
        start = time.perf_counter()
        self.total_requests += 1
        assert req.domain is not None

        if not req.bypass_cache:
            cached = self.cache.get(req.domain, req.mode)
            if cached is not None:
                cached = cached.model_copy(update={"lead_email": req.email})
                self.cache_hits += 1
                latency = round((time.perf_counter() - start) * 1000, 2)
                sla_met = latency <= req.latency_budget_ms
                if sla_met:
                    self.sla_passes += 1
                self.total_latency_ms += latency
                return EnrichResponse(
                    task_id=task_id,
                    record=cached,
                    telemetry=TelemetryMetrics(
                        latency_ms=latency,
                        sla_met=sla_met,
                        tiers_executed=[EnrichmentTier.CACHE],
                        cache_hit=True,
                        llm_provider="none",
                        estimated_cost_usd=0.0,
                    ),
                )

        budget_s = req.latency_budget_ms / 1000.0
        telemetry = TelemetryMetrics(
            llm_provider=self.settings.active_llm_provider,
        )

        # Tier 1: Deterministic DNS/MX + direct website scrape under SLA budget
        try:
            t1 = await asyncio.wait_for(
                run_tier1(
                    domain=req.domain,
                    company_name_hint=req.company_name,
                    lead_email=req.email,
                    timeout=min(self.settings.http_timeout_seconds, budget_s),
                ),
                timeout=budget_s,
            )
            telemetry.tiers_executed.append(EnrichmentTier.TIER_1_DETERMINISTIC)
            record = t1.record
            fetched_pages = t1.fetched_pages
        except asyncio.TimeoutError:
            telemetry.timed_out_early = True
            telemetry.latency_ms = round((time.perf_counter() - start) * 1000, 2)
            telemetry.sla_met = False
            self.total_latency_ms += telemetry.latency_ms
            return EnrichResponse(
                task_id=task_id,
                record=GoldenRecord(
                    domain=req.domain, lead_email=req.email, domain_reachable=None
                ),
                telemetry=telemetry,
            )

        if t1.ssrf_blocked:
            telemetry.llm_error = "ssrf_blocked"
            telemetry.latency_ms = round((time.perf_counter() - start) * 1000, 2)
            telemetry.sla_met = telemetry.latency_ms <= req.latency_budget_ms
            if telemetry.sla_met:
                self.sla_passes += 1
            self.total_latency_ms += telemetry.latency_ms
            return EnrichResponse(task_id=task_id, record=record, telemetry=telemetry)

        # Early stop on free email, unreachable domain (explicit False, not None), FAST mode, or full confidence
        missing = _missing_fields(record, self.settings.confidence_threshold)
        if (
            record.is_free_email_provider
            or record.domain_reachable is False
            or req.mode == EnrichmentMode.FAST
            or not missing
        ):
            telemetry.latency_ms = round((time.perf_counter() - start) * 1000, 2)
            telemetry.sla_met = telemetry.latency_ms <= req.latency_budget_ms
            if telemetry.sla_met:
                self.sla_passes += 1
            self.total_latency_ms += telemetry.latency_ms
            self.cache.set(req.domain, req.mode, record.model_copy(update={"lead_email": None}))
            return EnrichResponse(task_id=task_id, record=record, telemetry=telemetry)

        # Remaining budget for Tier 2 + Tier 3 in DEEP mode
        remaining_s = max(0.1, budget_s - (time.perf_counter() - start))
        try:
            snippets = await asyncio.wait_for(
                run_tier2_search(
                    domain=req.domain,
                    company_name=record.company_name.value or req.company_name,
                    missing_fields=missing,
                    settings=self.settings,
                ),
                timeout=remaining_s,
            )
            if snippets:
                telemetry.tiers_executed.append(EnrichmentTier.TIER_2_WEB_RESEARCH)

            remaining_s = max(0.1, budget_s - (time.perf_counter() - start))
            usage = await asyncio.wait_for(
                run_tier3_llm(
                    record=record,
                    fetched_pages=fetched_pages,
                    snippets=snippets,
                    missing_fields=missing,
                    settings=self.settings,
                ),
                timeout=remaining_s,
            )
            if usage.prompt_tokens > 0 or usage.completion_tokens > 0:
                telemetry.tiers_executed.append(EnrichmentTier.TIER_3_LLM_EXTRACTION)

            telemetry.llm_provider = usage.provider
            telemetry.llm_model = usage.model
            telemetry.prompt_tokens = usage.prompt_tokens
            telemetry.completion_tokens = usage.completion_tokens
            telemetry.estimated_cost_usd = usage.estimated_cost_usd
            telemetry.llm_error = usage.error
        except asyncio.TimeoutError:
            telemetry.timed_out_early = True

        telemetry.latency_ms = round((time.perf_counter() - start) * 1000, 2)
        telemetry.sla_met = telemetry.latency_ms <= req.latency_budget_ms
        if telemetry.sla_met:
            self.sla_passes += 1
        self.total_cost_usd += telemetry.estimated_cost_usd
        self.total_latency_ms += telemetry.latency_ms
        self.cache.set(req.domain, req.mode, record.model_copy(update={"lead_email": None}))

        return EnrichResponse(task_id=task_id, record=record, telemetry=telemetry)
