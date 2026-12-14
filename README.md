# GTM Data Enrichment Agent (Inbound-Latency & A2A Ready)

An **agent-to-agent (A2A) GTM Data Enrichment Agent** engineered for **real-time inbound lead qualification** with optional deep-research fallback on **Nebius Token Factory** (or Groq / Gemini / OpenAI fallbacks).

Every non-null field carries a `source_url`, `evidence_snippet`, and `confidence` score—returning `null` with an explicit `abstention_reason` when verification fails.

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
- **A2A JSON-RPC 2.0 + REST Interface:** Exposes `GET /.well-known/agent.json` (discovery card), `POST /a2a` (JSON-RPC 2.0 `tasks/send` and `tasks/get` returning A2A `Task` + `Artifact` payloads), `POST /enrich` (sync REST fast-path), `POST /tasks` + `GET /tasks/{task_id}` (async REST), and `GET /metrics` (SLA pass rate, cache hit rate, cost).
- **Hard `latency_budget_ms` SLA:** Uses `asyncio.wait` partial-gather inside Tier 1 and `asyncio.wait_for` budget guards in the orchestrator—if a secondary page (`/careers`, `/pricing`) hangs, whatever resolved in time is preserved and returned gracefully with `domain_reachable=None` on full Tier 1 timeout.
- **Strict Grounding Gate:** Tier 3 LLM extractions are rejected if `source_url` is not in the retrieved URL set, if `evidence_snippet` (`>= 15` normalized chars) is not a verbatim substring of the retrieved source text, if `< 80%` of string value content tokens appear in `evidence_snippet`, or if `ai_ml_hiring` lacks an explicit hiring phrase + AI/ML term. See [`evals/deep_audit.md`](evals/deep_audit.md) for the sampled human-review table.
- **SSRF Guardrails:** Validates hostnames, resolves IPs once per request before fetching, unwraps NAT64 (`64:ff9b::/96`) to check embedded IPv4s, disables automatic redirects, and validates each redirect hop (up to 3 hops).

---

## Live Benchmark Results

### Fast mode (Tier 1 only, deterministic)
Run via `uv run python -m evals.run_evals` (`n = 16`, `mode=fast`, `latency_budget_ms=2000`, `bypass_cache=True`).

Across **3 consecutive runs** on the same network (`dns.asyncresolver`, `1.0s` DNS lifetime):

| Metric | 3-Run Spread | Latest Run ([`evals/latest_report.md`](evals/latest_report.md)) |
|---|---:|---:|
| **Sample Size (`n`)** | 16 per run | **16** |
| **SLA Pass Rate (`<= 2000ms`)** | **87.5% – 100.0%** | **100.0%** |
| **p50 Latency** | **1645.82 – 1716.70 ms** | **1645.82 ms** |
| **p95 / p99 Latency** *(unstable at `n < 100`)* | **1902.36 – 2013.88 ms** | **1902.36 ms** |
| **Triage Accuracy (Reachability + Free Email)** | **75.0% – 93.8%** | **93.8%** |
| **Timed out in Tier 1 (reachability unknown)** | **0/16 – 4/16** | **0/16** |
| **Dead-Domain Latency** | **8.40 – 119.76 ms** | **9.76 ms** |
| **Company Name Accuracy (`fast` mode)** | **25.0% – 62.5%** | **62.5%** |
| **Provenance Grounding (Tier 1)** | **100.0%** | **100.0%** |

> **Honest note:** Fast-mode pass rate and company-name extraction vary with external DNS and page-fetch latency (`87.5%–100.0%` SLA pass and `25.0%–62.5%` name accuracy across 3 runs). Under a `2000ms` cold budget, slow sites frequently hit the `1.70s` HTTP cutoff before homepage HTML finishes.

### Deep mode (Tiers 1–3)
Run via `uv run python -m evals.run_evals --mode deep` (`n = 50`, `mode=deep`, `latency_budget_ms=15000`, `bypass_cache=True`):

| Metric | Result |
|---|---|
| **Sample Size (`n`)** | **50** |
| **SLA Pass Rate (`<= 15000ms`)** | **68.0%** |
| **p50 Latency** | **4785.81 ms** |
| **p95 / p99 Latency** | **15013.16 ms / 15016.65 ms** *(unstable at `n < 100`)* |
| **Triage Accuracy (Reachability + Free Email)** | **100.0%** |
| **Timed out in Tier 1 (reachability unknown)** | **0/50** |
| **Hit Tier 2/3 budget (partial result)** | **16/50** |
| **Company Name Accuracy** | **82.0%** |
| **Provenance Grounding (Tier 1 / Tier 3)** | **100.0% / 100.0%** (`9` Tier 3 fields) |
| **Avg Est. Cost / Record** | **$0.000376** *(estimated from `32,552` in / `23,193` out tokens at `$0.15`/1M in, `$0.60`/1M out)* |

Full breakdown is in [`evals/deep_report.md`](evals/deep_report.md) and the 9-row Tier 3 hallucination audit table is in [`evals/deep_audit.md`](evals/deep_audit.md).

---

## Known Limitations
1. **Fast-mode latency & name extraction variance:** Tier 1 enforces an internal `1.70s` HTTP budget to stay under the `2000ms` SLA; across 3 runs (`n=16`), SLA pass ranged from `87.5%` to `100.0%` and deterministic company-name accuracy ranged from `25.0%` to `62.5%` because external redirects and page loads can exceed `1.70s`.
2. **Deep-mode latency:** `mode=deep` had `p50: 4785.81 ms` and `16/50` leads hitting the `15000ms` Tier 2/3 budget (`68.0%` SLA pass); it is not designed for synchronous inbound routing.
3. **Hiring gate allowlist:** `ai_ml_hiring` uses a deliberate phrase allowlist (`_HIRING_PHRASES`) plus AI/ML term matching to prevent marketing-copy false positives, so it will miss valid hiring phrasings not in the allowlist.
4. **Small sample sizes:** Benchmarks use `n = 16` (fast) and `n = 50` (deep), so tail percentiles (`p95`, `p99`) are unstable.
5. **DNS rebinding & JavaScript SPAs:** Pre-flight `socket.getaddrinfo` checks do not fully prevent TOCTOU DNS rebinding, and Tier 1 uses static HTTP fetching (client-rendered JS SPAs are not executed).

---

## Quickstart

### 1. Install & Configure
```bash
uv sync
cp .env.example .env
# Optional for Tier 3 deep mode: set NEBIUS_API_KEY (or GROQ_API_KEY / GEMINI_API_KEY) in .env
```

### 2. Start the A2A Server
```bash
uv run uvicorn gtm_enrichment.app:app --reload
```

### 3. Enrich an Inbound Lead (REST or A2A JSON-RPC 2.0)
```bash
# REST fast-path
curl -X POST http://127.0.0.1:8000/enrich \
  -H "Content-Type: application/json" \
  -d '{"email": "infra@nebius.com", "mode": "fast", "latency_budget_ms": 2000}'

# A2A JSON-RPC 2.0 (tasks/send)
curl -X POST http://127.0.0.1:8000/a2a \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":"1","method":"tasks/send","params":{"message":{"role":"user","parts":[{"type":"data","data":{"email":"ops@baseten.co","mode":"fast"}}]}}}'
```

### 4. Inspect Agent Card & Unit Economics
- Agent Card: `GET http://127.0.0.1:8000/.well-known/agent.json`
- Telemetry: `GET http://127.0.0.1:8000/metrics`

---

## Tests & Evals

```bash
# Run offline unit & integration tests (live tests skipped by default)
uv run pytest -v

# Run fast-mode 16-account benchmark
uv run python -m evals.run_evals

# Run deep-mode 50-account benchmark + hallucination audit
uv run python -m evals.run_evals --mode deep
```
