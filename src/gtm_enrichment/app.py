"""FastAPI A2A-compatible HTTP server for the GTM Data Enrichment Agent."""

from __future__ import annotations

import uuid
from typing import Awaitable, Callable

from fastapi import BackgroundTasks, FastAPI, HTTPException

from gtm_enrichment import __version__
from gtm_enrichment.orchestrator import EnrichmentOrchestrator
from gtm_enrichment.schemas import (
    AgentCard,
    AgentSkill,
    AsyncTaskResponse,
    EnrichRequest,
    EnrichResponse,
    GoldenRecord,
    TaskState,
    TelemetryMetrics,
)

EnrichHandler = Callable[[EnrichRequest, str], Awaitable[EnrichResponse]]


async def _default_stub_handler(req: EnrichRequest, task_id: str) -> EnrichResponse:
    """Fallback handler used before the waterfall orchestrator is wired."""
    return EnrichResponse(
        task_id=task_id,
        status="completed",
        record=GoldenRecord(domain=req.domain),
        telemetry=TelemetryMetrics(),
    )


def create_app(
    enrich_handler: EnrichHandler | None = None,
    orchestrator: EnrichmentOrchestrator | None = None,
) -> FastAPI:
    app = FastAPI(
        title="GTM Data Enrichment Agent",
        version=__version__,
        description="A2A-compatible data enrichment agent with waterfall routing and provenance.",
    )
    orch = orchestrator or (EnrichmentOrchestrator() if enrich_handler is None else None)
    handler = enrich_handler or orch.enrich
    tasks: dict[str, AsyncTaskResponse] = {}

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/metrics")
    async def metrics() -> dict[str, object]:
        if orch is None:
            return {"total_requests": 0, "cache_hits": 0, "cache_hit_rate": 0.0}
        return orch.metrics_snapshot()

    @app.get("/.well-known/agent.json", response_model=AgentCard)
    async def agent_card() -> AgentCard:
        return AgentCard(
            name="gtm-data-enrichment-agent",
            description=(
                "Enriches B2B/AI accounts via a 3-tier waterfall (deterministic DNS/site "
                "checks -> targeted web research -> Nebius Token Factory extraction) with "
                "strict source-URL provenance and zero-hallucination abstention."
            ),
            version=__version__,
            endpoints={
                "health": "/health",
                "enrich_sync": "/enrich",
                "create_task": "/tasks",
                "get_task": "/tasks/{task_id}",
            },
            skills=[
                AgentSkill(
                    id="enrich_account",
                    name="Enrich B2B / AI Account",
                    description=(
                        "Given a domain (and optional company_name), returns a GoldenRecord "
                        "with field-level provenance, confidence scores, and AI/GPU infra signals."
                    ),
                    input_schema=EnrichRequest.model_json_schema(),
                    output_schema=EnrichResponse.model_json_schema(),
                )
            ],
        )

    @app.post("/enrich", response_model=EnrichResponse)
    async def enrich_sync(req: EnrichRequest) -> EnrichResponse:
        task_id = f"task_{uuid.uuid4().hex[:12]}"
        return await handler(req, task_id)

    async def _run_background_task(task_id: str, req: EnrichRequest) -> None:
        tasks[task_id].state = TaskState.RUNNING
        try:
            res = await handler(req, task_id)
            tasks[task_id].state = TaskState.COMPLETED
            tasks[task_id].result = res
        except Exception as exc:  # pragma: no cover - defensive boundary
            tasks[task_id].state = TaskState.FAILED
            tasks[task_id].error = str(exc)

    @app.post("/tasks", response_model=AsyncTaskResponse, status_code=202)
    async def create_task(
        req: EnrichRequest, background_tasks: BackgroundTasks
    ) -> AsyncTaskResponse:
        task_id = f"task_{uuid.uuid4().hex[:12]}"
        task = AsyncTaskResponse(task_id=task_id, state=TaskState.PENDING)
        tasks[task_id] = task
        background_tasks.add_task(_run_background_task, task_id, req)
        return task

    @app.get("/tasks/{task_id}", response_model=AsyncTaskResponse)
    async def get_task(task_id: str) -> AsyncTaskResponse:
        task = tasks.get(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return task

    return app


app = create_app()
