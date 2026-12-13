"""Tier 3: Nebius Token Factory LLM extraction with strict grounding gate."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional

from openai import AsyncOpenAI

from gtm_enrichment.config import Settings
from gtm_enrichment.schemas import EnrichmentTier, GoldenRecord, ProvenanceField
from gtm_enrichment.tiers.tier2_search import SearchSnippet

# Approximate blended serverless rates ($ per 1M tokens) for telemetry estimation
_PRICE_PER_1M_INPUT = 0.15
_PRICE_PER_1M_OUTPUT = 0.60


@dataclass
class Tier3Usage:
    provider: str = "none"
    model: Optional[str] = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


_SYSTEM_PROMPT = """You are a strict B2B GTM data enrichment extractor.
Given ONLY the provided retrieved source documents and search snippets, extract the requested company fields.
Rules:
1. NEVER guess or extrapolate. If a field is not explicitly supported by the provided sources, return null for its value.
2. Every non-null field MUST include:
   - "value": extracted value (string, boolean, or list of strings)
   - "confidence": float between 0.0 and 1.0
   - "source_url": MUST be an exact URL from the provided sources
   - "evidence_snippet": short verbatim quote (<= 180 chars) from that source
3. Return valid JSON ONLY matching this top-level structure:
{
  "company_name": {"value": ..., "confidence": ..., "source_url": ..., "evidence_snippet": ...},
  "description": {"value": ..., "confidence": ..., "source_url": ..., "evidence_snippet": ...},
  "industry": {"value": ..., "confidence": ..., "source_url": ..., "evidence_snippet": ...},
  "headcount_range": {"value": ..., "confidence": ..., "source_url": ..., "evidence_snippet": ...},
  "funding_stage": {"value": ..., "confidence": ..., "source_url": ..., "evidence_snippet": ...},
  "hq_location": {"value": ..., "confidence": ..., "source_url": ..., "evidence_snippet": ...},
  "ai_ml_hiring": {"value": true/false/null, "confidence": ..., "source_url": ..., "evidence_snippet": ...},
  "pricing_model": {"value": ..., "confidence": ..., "source_url": ..., "evidence_snippet": ...}
}"""


def _build_context(
    domain: str,
    fetched_pages: dict[str, str],
    snippets: list[SearchSnippet],
    missing_fields: list[str],
) -> tuple[str, set[str]]:
    allowed_urls: set[str] = set()
    blocks: list[str] = [
        f"Target domain: {domain}",
        f"Fields needed: {', '.join(missing_fields)}",
        "\n--- WEBSITE PAGES ---",
    ]
    for url, text in list(fetched_pages.items())[:4]:
        allowed_urls.add(url)
        blocks.append(f"[URL: {url}]\n{text[:2000]}\n")

    blocks.append("\n--- WEB SEARCH SNIPPETS ---")
    for s in snippets[:8]:
        allowed_urls.add(s.url)
        blocks.append(f"[URL: {s.url}]\nTitle: {s.title}\nSnippet: {s.snippet}\n")

    return "\n".join(blocks), allowed_urls


def _validate_and_apply(
    extracted: dict[str, Any],
    allowed_urls: set[str],
    record: GoldenRecord,
    confidence_threshold: float,
) -> None:
    """Apply LLM extractions only if they pass the deterministic grounding gate."""
    top_level_fields = [
        "company_name",
        "description",
        "industry",
        "headcount_range",
        "funding_stage",
        "hq_location",
    ]
    for fname in top_level_fields:
        current: ProvenanceField = getattr(record, fname)
        if current.value is not None and current.confidence >= confidence_threshold:
            continue
        raw = extracted.get(fname)
        if not isinstance(raw, dict) or raw.get("value") is None:
            continue

        src = raw.get("source_url")
        ev = raw.get("evidence_snippet")
        conf = float(raw.get("confidence") or 0.0)
        if src not in allowed_urls or not ev:
            setattr(
                record,
                fname,
                ProvenanceField(
                    value=None,
                    confidence=0.0,
                    tier=EnrichmentTier.ABSTAINED,
                    abstention_reason="Rejected by grounding gate: unverified source_url or missing evidence",
                ),
            )
            continue

        setattr(
            record,
            fname,
            ProvenanceField(
                value=str(raw["value"]),
                confidence=min(max(conf, 0.0), 1.0),
                source_url=src,
                evidence_snippet=str(ev)[:200],
                tier=EnrichmentTier.TIER_3_LLM_EXTRACTION,
            ),
        )

    # Infra signals
    for fname in ("ai_ml_hiring", "pricing_model"):
        current = getattr(record.infra_signals, fname)
        if current.value is not None and current.confidence >= confidence_threshold:
            continue
        raw = extracted.get(fname)
        if not isinstance(raw, dict) or raw.get("value") is None:
            continue
        src = raw.get("source_url")
        ev = raw.get("evidence_snippet")
        conf = float(raw.get("confidence") or 0.0)
        if src not in allowed_urls or not ev:
            continue
        setattr(
            record.infra_signals,
            fname,
            ProvenanceField(
                value=raw["value"],
                confidence=min(max(conf, 0.0), 1.0),
                source_url=src,
                evidence_snippet=str(ev)[:200],
                tier=EnrichmentTier.TIER_3_LLM_EXTRACTION,
            ),
        )


async def run_tier3_llm(
    record: GoldenRecord,
    fetched_pages: dict[str, str],
    snippets: list[SearchSnippet],
    missing_fields: list[str],
    settings: Settings,
) -> Tier3Usage:
    """Extract missing fields via Nebius Token Factory (or OpenAI fallback)."""
    provider = settings.active_llm_provider
    if provider == "deterministic_only" or not missing_fields:
        return Tier3Usage(provider=provider)

    if not fetched_pages and not snippets:
        return Tier3Usage(provider=provider)

    if provider == "nebius_token_factory":
        client = AsyncOpenAI(
            api_key=settings.nebius_api_key,
            base_url=settings.nebius_base_url,
        )
        model = settings.nebius_model
    else:
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        model = settings.openai_model

    user_prompt, allowed_urls = _build_context(
        record.domain, fetched_pages, snippets, missing_fields
    )

    try:
        resp = await client.chat.completions.create(
            model=model,
            temperature=0.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        )
        content = resp.choices[0].message.content or "{}"
        parsed = json.loads(content)
        _validate_and_apply(
            parsed, allowed_urls, record, settings.confidence_threshold
        )

        p_tok = resp.usage.prompt_tokens if resp.usage else 0
        c_tok = resp.usage.completion_tokens if resp.usage else 0
        cost = (p_tok * _PRICE_PER_1M_INPUT + c_tok * _PRICE_PER_1M_OUTPUT) / 1_000_000
        return Tier3Usage(
            provider=provider,
            model=model,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            estimated_cost_usd=round(cost, 6),
        )
    except Exception:
        return Tier3Usage(provider=provider, model=model)
