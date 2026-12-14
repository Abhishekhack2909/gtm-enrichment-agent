"""FastAPI A2A-compatible HTTP server for the GTM Data Enrichment Agent."""

from __future__ import annotations

from collections import OrderedDict
import json
import uuid
from typing import Any, Awaitable, Callable

from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import ValidationError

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
    tasks: OrderedDict[str, AsyncTaskResponse] = OrderedDict()
    max_tasks = 500

    def _store_task(task: AsyncTaskResponse) -> None:
        tasks[task.task_id] = task
        tasks.move_to_end(task.task_id)
        while len(tasks) > max_tasks:
            tasks.popitem(last=False)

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
                "a2a_jsonrpc": "/a2a",
                "enrich_sync": "/enrich",
                "create_task": "/tasks",
                "get_task": "/tasks/{task_id}",
                "metrics": "/metrics",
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
        _store_task(task)
        background_tasks.add_task(_run_background_task, task_id, req)
        return task

    @app.get("/tasks/{task_id}", response_model=AsyncTaskResponse)
    async def get_task(task_id: str) -> AsyncTaskResponse:
        task = tasks.get(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return task

    def _a2a_task_payload(task: AsyncTaskResponse) -> dict[str, Any]:
        artifacts = []
        if task.result is not None:
            artifacts.append(
                {
                    "name": "golden_record",
                    "parts": [
                        {"type": "data", "data": task.result.model_dump(mode="json")}
                    ],
                }
            )
        return {
            "id": task.task_id,
            "status": {"state": task.state.value, "error": task.error},
            "artifacts": artifacts,
        }

    def _extract_enrich_payload(params: dict[str, Any]) -> dict[str, Any]:
        if "data" in params and isinstance(params["data"], dict):
            return params["data"]
        msg = params.get("message") or {}
        for part in msg.get("parts", []):
            if part.get("type") == "data" and isinstance(part.get("data"), dict):
                return part["data"]
            if part.get("type") == "text" and isinstance(part.get("text"), str):
                return json.loads(part["text"])
        raise ValueError("Missing A2A message data/text part")

    @app.post("/a2a")
    async def a2a_jsonrpc(payload: dict[str, Any]) -> dict[str, Any]:
        req_id = payload.get("id")
        method = payload.get("method")
        params = payload.get("params") or {}

        if payload.get("jsonrpc") != "2.0" or not isinstance(params, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32600, "message": "Invalid JSON-RPC 2.0 request"},
            }

        if method == "tasks/send":
            try:
                raw_req = _extract_enrich_payload(params)
                enrich_req = EnrichRequest.model_validate(raw_req)
            except (ValueError, json.JSONDecodeError, ValidationError) as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": f"Invalid params: {exc}"},
                }

            task_id = str(params.get("id") or f"task_{uuid.uuid4().hex[:12]}")
            res = await handler(enrich_req, task_id)
            task = AsyncTaskResponse(
                task_id=task_id, state=TaskState.COMPLETED, result=res
            )
            _store_task(task)
            return {"jsonrpc": "2.0", "id": req_id, "result": _a2a_task_payload(task)}

        if method == "tasks/get":
            task_id = params.get("id")
            task = tasks.get(str(task_id)) if task_id else None
            if not task:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32001, "message": "Task not found"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": _a2a_task_payload(task)}

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    return app


app = create_app()
