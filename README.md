# GTM Data Enrichment Agent (Inbound-Latency & A2A Ready)

An **agent-to-agent (A2A) GTM Data Enrichment Agent** engineered for **real-time inbound lead qualification (<2s SLA)** with optional deep-research fallback on **Nebius Token Factory**.

Every enriched field carries strict **source-URL provenance**, **evidence snippets**, and **confidence scores**—returning `null` with an explicit `abstention_reason` instead of hallucinating.

---

## Architecture

```mermaid
flowchart LR
    A[Inbound Lead / A2A Caller] --> B{SQLite TTL Cache}
    B -->|Hit: <5ms, $0| Z[GoldenRecord + Telemetry]
    B -->|Miss| C{Free Email Check}
    C -->|gmail/yahoo/etc: <1ms| Z
    C -->|Corporate Domain| D["Tier 1: Parallel DNS/MX + Site Scrape (partial-gather SLA)"]
    D -->|mode=fast or budget met| Z
    D -->|mode=deep & missing fields| E[Tier 2: Targeted Web Search]
    E --> F[Tier 3: Nebius Token Factory + Grounding Gate]
    F --> Z
```

### Key Design Decisions
- **A2A-Inspired REST/HTTP+JSON Interface:** Exposes `GET /.well-known/agent.json` (discovery card), `POST /enrich` (sync inbound fast-path), `POST /tasks` + `GET /tasks/{task_id}` (async deep research), and `GET /metrics` (SLA pass rate, cache hit rate, cost). *(Note: uses an A2A-inspired REST contract rather than full JSON-RPC 2.0 `tasks/send`.)*
- **Hard `latency_budget_ms` SLA:** Uses `asyncio.wait` partial-gather inside Tier 1 and `asyncio.wait_for` budget guards in the orchestrator—if a secondary page (`/careers`, `/pricing`) hangs, whatever resolved in time is preserved and returned gracefully.
- **Zero-Hallucination Grounding Gate:** Tier 3 LLM extractions (via Nebius Token Factory) are rejected if `source_url` is not in the retrieved URL set or lacks an `evidence_snippet`.
- **Unit Economics:** Tier 1 (DNS/MX + HTML metadata) and SQLite cache hits cost **`$0.00`**.

---

## Live Benchmark Results (16-Account Inbound Eval)

Run via `uv run python -m evals.run_evals` (`mode=fast`, `latency_budget_ms=2000`, `bypass_cache=True`):

| Metric | Result |
|---|---|
| **SLA Pass Rate (`<= 2000ms`)** | **100.0%** |
| **p50 Latency** | **1087.17 ms** |
| **p95 / p99 Latency** | **1374.72 ms** |
| **Triage Accuracy (Reachability + Free Email)** | **100.0%** |
| **Provenance Grounding Rate** | **100.0%** |
| **Avg Cost / Record** | **$0.00** |

Full per-lead breakdown is in [`evals/latest_report.md`](evals/latest_report.md).

---

## Quickstart

### 1. Install & Configure
```bash
uv sync
cp .env.example .env
# Optional for Tier 3 deep mode: set NEBIUS_API_KEY in .env
```

### 2. Start the A2A Server
```bash
uv run uvicorn gtm_enrichment.app:app --reload
```

### 3. Enrich an Inbound Lead
```bash
curl -X POST http://127.0.0.1:8000/enrich \
  -H "Content-Type: application/json" \
  -d '{"email": "infra@nebius.com", "mode": "fast", "latency_budget_ms": 2000}'
```

### 4. Inspect Agent Card & Unit Economics
- Agent Card: `GET http://127.0.0.1:8000/.well-known/agent.json`
- Telemetry: `GET http://127.0.0.1:8000/metrics`

---

## Tests & Evals

```bash
# Run unit & integration test suite (offline, deterministic)
uv run pytest -v

# Run live 16-account inbound latency benchmark
uv run python -m evals.run_evals
```
