"""Waterfall orchestrator: Tier 1 -> early exit or Tier 2 Search -> Tier 3 LLM."""

from __future__ import annotations

import time
from typing import Optional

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
    """Coordinates waterfall execution, early stopping, and telemetry."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    async def enrich(self, req: EnrichRequest, task_id: str) -> EnrichResponse:
        start = time.perf_counter()
        tiers_executed: list[EnrichmentTier] = []

        # Tier 1: Deterministic DNS/MX + direct website scrape
        t1 = await run_tier1(
            domain=req.domain,
            company_name_hint=req.company_name,
            timeout=self.settings.http_timeout_seconds,
        )
        tiers_executed.append(EnrichmentTier.TIER_1_DETERMINISTIC)
        record = t1.record

        telemetry = TelemetryMetrics(
            tiers_executed=tiers_executed,
            llm_provider=self.settings.active_llm_provider,
        )

        # Early stop if domain unreachable or FAST mode requested
        missing = _missing_fields(record, self.settings.confidence_threshold)
        if (
            not record.domain_reachable
            or req.mode == EnrichmentMode.FAST
            or not missing
        ):
            telemetry.latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return EnrichResponse(task_id=task_id, record=record, telemetry=telemetry)

        # Tier 2: Targeted web search for unresolved fields
        snippets = await run_tier2_search(
            domain=req.domain,
            company_name=record.company_name.value or req.company_name,
            missing_fields=missing,
            settings=self.settings,
        )
        if snippets:
            tiers_executed.append(EnrichmentTier.TIER_2_WEB_RESEARCH)

        # Tier 3: Nebius Token Factory structured extraction + grounding gate
        usage = await run_tier3_llm(
            record=record,
            fetched_pages=t1.fetched_pages,
            snippets=snippets,
            missing_fields=missing,
            settings=self.settings,
        )
        if usage.prompt_tokens > 0 or usage.completion_tokens > 0:
            tiers_executed.append(EnrichmentTier.TIER_3_LLM_EXTRACTION)

        telemetry.llm_provider = usage.provider
        telemetry.llm_model = usage.model
        telemetry.prompt_tokens = usage.prompt_tokens
        telemetry.completion_tokens = usage.completion_tokens
        telemetry.estimated_cost_usd = usage.estimated_cost_usd
        telemetry.latency_ms = round((time.perf_counter() - start) * 1000, 2)

        return EnrichResponse(task_id=task_id, record=record, telemetry=telemetry)
