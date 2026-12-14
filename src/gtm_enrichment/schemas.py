"""Strict A2A-compatible request, response, provenance, and Agent Card schemas."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Generic, Optional, TypeVar
from pydantic import BaseModel, Field, field_validator, model_validator

T = TypeVar("T")


class EnrichmentTier(str, Enum):
    CACHE = "cache"
    TIER_1_DETERMINISTIC = "tier_1_deterministic"
    TIER_2_WEB_RESEARCH = "tier_2_web_research"
    TIER_3_LLM_EXTRACTION = "tier_3_llm_extraction"
    ABSTAINED = "abstained"


class EnrichmentMode(str, Enum):
    FAST = "fast"       # Tier 1 only (<2s target, for real-time inbound routing)
    DEEP = "deep"       # Full waterfall (Tier 1 -> Tier 2 -> Tier 3)


class ProvenanceField(BaseModel, Generic[T]):
    """Every enriched field carries source provenance or explicit abstention."""

    value: Optional[T] = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    source_url: Optional[str] = None
    evidence_snippet: Optional[str] = None
    tier: EnrichmentTier = EnrichmentTier.ABSTAINED
    abstention_reason: Optional[str] = None
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class InfraSignals(BaseModel):
    """Domain-specific technical & buying signals relevant to AI cloud GTM."""

    mx_provider: ProvenanceField[str] = Field(default_factory=ProvenanceField)
    ai_ml_hiring: ProvenanceField[bool] = Field(default_factory=ProvenanceField)
    gpu_or_inference_mentions: ProvenanceField[list[str]] = Field(
        default_factory=ProvenanceField
    )
    pricing_model: ProvenanceField[str] = Field(default_factory=ProvenanceField)


class GoldenRecord(BaseModel):
    """Canonical CRM-ready account record with zero-hallucination provenance."""

    domain: str
    lead_email: Optional[str] = None
    is_free_email_provider: bool = False
    domain_reachable: bool = False
    company_name: ProvenanceField[str] = Field(default_factory=ProvenanceField)
    description: ProvenanceField[str] = Field(default_factory=ProvenanceField)
    industry: ProvenanceField[str] = Field(default_factory=ProvenanceField)
    headcount_range: ProvenanceField[str] = Field(default_factory=ProvenanceField)
    funding_stage: ProvenanceField[str] = Field(default_factory=ProvenanceField)
    hq_location: ProvenanceField[str] = Field(default_factory=ProvenanceField)
    infra_signals: InfraSignals = Field(default_factory=InfraSignals)


class TelemetryMetrics(BaseModel):
    """Unit economics & performance telemetry per enrichment run."""

    latency_ms: float = 0.0
    sla_met: bool = True
    timed_out_early: bool = False
    tiers_executed: list[EnrichmentTier] = Field(default_factory=list)
    cache_hit: bool = False
    llm_provider: str = "none"
    llm_model: Optional[str] = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


class EnrichRequest(BaseModel):
    """Input payload for synchronous /enrich and async /tasks."""

    domain: Optional[str] = Field(
        default=None, description="Company root domain, e.g. 'nebius.com'"
    )
    email: Optional[str] = Field(
        default=None,
        description="Inbound lead email, e.g. 'jane@nebius.com' (auto-extracts domain)",
    )
    company_name: Optional[str] = Field(
        default=None, description="Optional company name hint"
    )
    mode: EnrichmentMode = Field(
        default=EnrichmentMode.FAST,
        description="'fast' runs Tier 1 within latency_budget_ms; 'deep' runs full waterfall",
    )
    latency_budget_ms: int = Field(
        default=2000,
        ge=100,
        le=30000,
        description="Hard SLA latency budget in milliseconds for inbound routing",
    )
    bypass_cache: bool = False

    @field_validator("domain")
    @classmethod
    def normalize_domain(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().lower()
        for prefix in ("https://", "http://", "www."):
            if cleaned.startswith(prefix):
                cleaned = cleaned[len(prefix):]
        cleaned = cleaned.split("/")[0].strip()
        return cleaned or None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if "@" not in cleaned:
            raise ValueError("Invalid email format")
        return cleaned

    @model_validator(mode="after")
    def ensure_domain_from_email(self) -> "EnrichRequest":
        if not self.domain and self.email:
            self.domain = self.email.split("@", 1)[1].strip()
        if not self.domain:
            raise ValueError("Either 'domain' or 'email' must be provided")
        return self


class EnrichResponse(BaseModel):
    """Output payload returned to calling GTM agents."""

    task_id: str
    status: str = "completed"
    record: GoldenRecord
    telemetry: TelemetryMetrics


class TaskState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class AsyncTaskResponse(BaseModel):
    """A2A async task handle for deep outbound research."""

    task_id: str
    state: TaskState
    result: Optional[EnrichResponse] = None
    error: Optional[str] = None


class AgentSkill(BaseModel):
    id: str
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


class AgentCard(BaseModel):
    """A2A-compatible discovery card served at /.well-known/agent.json."""

    name: str
    description: str
    version: str
    protocol: str = "a2a-http-json/1.0"
    endpoints: dict[str, str]
    skills: list[AgentSkill]
