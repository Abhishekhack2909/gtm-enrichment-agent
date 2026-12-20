# GTM Data Enrichment Agent

[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](#quickstart)
[![FastAPI](https://img.shields.io/badge/FastAPI-A2A%20JSON--RPC%202.0-009688.svg)](#api-surface)
[![Tests](https://img.shields.io/badge/pytest-51%20passed-brightgreen.svg)](#tests--evals)

Production-oriented **A2A GTM Data Enrichment Agent** engineered for **sub-2s inbound lead triage** (`$0` API/LLM cost) and **deep multi-source outbound research** with strict source provenance and zero-hallucination abstention.

---

## Architecture

```mermaid
flowchart LR
    A[Lead / A2A Caller] --> B{SQLite WAL Cache}
    B -->|Hit: <5ms, $0| Z[GoldenRecord + Telemetry]
    B -->|Miss| C{Free Email Check}
    C -->|gmail / yahoo / etc.| Z
    C -->|Corporate Domain| D["Tier 1: Async DNS/MX + Site Scrape (512KB cap)"]
    D -->|mode=fast & !use_external_sources| Z
    D -->|mode=deep or use_external_sources| P["Authority Priority: LinkedIn (Coresignal / Bright Data MCP) > Website > ZeroBounce"]
    P -->|missing fields & mode=deep| E[Tier 2 Search -> Tier 3 LLM + Grounding Gate]
    E --> Z
```

### Core Production Guarantees
- **Source Authority Priority (`1 → 4`):** Merges company fields strictly as `LinkedIn (Coresignal / Bright Data 55M dataset) > Official Website (Tier 1) > ZeroBounce > Web/LLM`, preventing stale broker data from overwriting authoritative sources.
- **Zero-Hallucination Grounding Gate:** Rejects any Tier 3 extraction missing a retrieved `source_url`, a verbatim substring `evidence_snippet` (`>= 15` normalized chars), `>= 80%` whole-word value-token overlap, HQ-specific evidence (rejecting distributed-team boilerplate), or allowlisted AI/ML hiring phrases.
- **Privacy & Cache Isolation:** SQLite WAL cache (`domain, mode`) strips both `lead_email` and ZeroBounce `email_validation` on writes/reads so coworker PII never leaks across cached domain hits.
- **SSRF Defense:** Async DNS resolution (`dns.asyncresolver`) blocks private, loopback, link-local, multicast, reserved, and NAT64-embedded internal IPs across up to `3` validated redirect hops.

---

## API Surface

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/enrich` | Synchronous enrichment (`mode=fast` inbound or `mode=deep` waterfall) |
| `POST` | `/a2a` | A2A JSON-RPC 2.0 endpoint (`tasks/send`, `tasks/get`) |
| `GET` | `/.well-known/agent.json` | A2A Agent Card discovery metadata |
| `POST` / `GET` | `/tasks`, `/tasks/{task_id}` | Async background task execution & polling |
| `GET` | `/health`, `/metrics` | Liveness check + live SLA, cache hit rate, and estimated cost telemetry |

---

## Verified Benchmarks

| Benchmark | Sample (`n`) | Key Measured Results | Report |
|---|---:|---|---|
| **Fast Inbound (`mode=fast`, `2s` SLA)** | `16` | **100.0% SLA pass**, p50 **`1113.42 ms`**, Triage **100.0%**, Name **68.8%**, `$0.00` LLM cost | [`evals/latest_report.md`](evals/latest_report.md) |
| **Deep Outbound (`mode=deep`, `15s` SLA)** | `50` | **68.0% SLA pass** (`16/50` hit budget), p50 **`4785.81 ms`**, Name **82.0%**, **`$0.000376`**/record est. | [`evals/deep_report.md`](evals/deep_report.md) & [`evals/deep_audit.md`](evals/deep_audit.md) *(8/9 supported)* |
| **100-Domain Concurrency (`c=1` / `c=10`, `2s`)** | `100` | Latest: **`47/100`** (`c=1`, `within_2s=100/100`) / **`35/100`** (`c=10`, `within_2s=95/100`) `name+<=2s` | [`evals/golden_dataset_100.json`](evals/golden_dataset_100.json) |

> **Variance & Scope Note:** Across 6 alternating Session 7 control runs (`n=100`), `name+<=2s` ranged `26–72/100` (`c=1`) and `17–68/100` (`c=10`), tracking external HTTPS probe latency (`1189 ms → 507 ms`). Tail percentiles (`p95`/`p99`) at `n < 100` are unstable. All `100/100` labels in [`evals/golden_dataset_100.json`](evals/golden_dataset_100.json) are verified (`needs_human_review: false`); WAF-challenged sites (`403`/`429`) surface explicit abstention reasons.

---

## Quickstart

```bash
uv sync
cp .env.example .env
uv run uvicorn gtm_enrichment.app:app --reload
```

**Environment variables (all optional in `.env` for Tier 1 fast mode):**
- **LLM (Tier 3):** `NEBIUS_API_KEY` (primary), or `GROQ_API_KEY` / `GEMINI_API_KEY` / `OPENAI_API_KEY`
- **Authority Sources (Deep / `use_external_sources=true`):** `BRIGHTDATA_API_KEY`, `CORESIGNAL_API_KEY`, `ZEROBOUNCE_API_KEY`
- **Web Search (Tier 2):** `TAVILY_API_KEY`, `SERPER_API_KEY` (DuckDuckGo fallback if unset)

```bash
# 1. Fast inbound path ($0 external APIs/LLM)
curl -X POST http://127.0.0.1:8000/enrich \
  -H "Content-Type: application/json" \
  -d '{"email": "infra@nebius.com", "mode": "fast", "latency_budget_ms": 2000}'

# 2. Deep source-priority waterfall (LinkedIn -> Website -> ZeroBounce -> LLM)
curl -X POST http://127.0.0.1:8000/enrich \
  -H "Content-Type: application/json" \
  -d '{"domain": "stripe.com", "mode": "deep", "latency_budget_ms": 15000}'

# 3. A2A JSON-RPC 2.0 (tasks/send)
curl -X POST http://127.0.0.1:8000/a2a \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":"1","method":"tasks/send","params":{"message":{"role":"user","parts":[{"type":"data","data":{"email":"ops@baseten.co","mode":"fast"}}]}}}'
```

---

## Tests & Evals

```bash
uv run pytest -v                              # 51 offline unit & security tests (isolated from .env)
uv run python -m evals.run_evals              # 16-account fast inbound eval
uv run python -m evals.concurrency_benchmark  # 100-domain sequential (c=1) vs concurrent (c=10)
uv run python -m evals.run_evals --mode deep  # 50-account deep eval + audit sampling
```

---

## Known Limitations
- **Inbound variance & SPAs:** Static HTTP fetching does not execute client-rendered JS SPAs, and external TLS/redirects/WAF challenges (`403`/`429`) cause cold-cache `2s` name recall to fluctuate with network conditions.
- **External API latency:** Bright Data MCP (`~0.9–2s`) and ZeroBounce `domain_info` (`~4–5s`) stay disabled by default in `fast` mode (`use_external_sources=false`) to protect the `2s` SLA and API credits.
- **Allowlists & DNS rebinding:** `ai_ml_hiring` uses an explicit phrase allowlist (misses unlisted phrasings), and pre-flight DNS checks do not fully prevent TOCTOU DNS rebinding.
