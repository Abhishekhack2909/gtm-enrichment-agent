# GTM Data Enrichment Agent (Inbound-Latency & A2A Ready)

An **agent-to-agent (A2A) GTM Data Enrichment Agent** engineered for **real-time inbound lead qualification** with optional deep-research fallback on **Nebius Token Factory** (or Groq / Gemini / OpenAI fallbacks).

Every non-null field carries a `source_url`, `evidence_snippet`, and `confidence` score—returning `null` with an explicit `abstention_reason` when verification fails.

---

## Architecture

```mermaid
flowchart LR
    A[Inbound Lead / A2A Caller] --> B{SQLite WAL Cache}
    B -->|Hit: <5ms, $0| Z[GoldenRecord + Telemetry]
    B -->|Miss| C{Free Email Check}
    C -->|gmail/yahoo/etc: <1ms| Z
    C -->|Corporate Domain| D["Tier 1: Async DNS/MX + Site Scrape (512KB cap)"]
    D -->|mode=fast & !use_external_sources| Z
    D -->|mode=deep or use_external_sources| P["Authority Sources: LinkedIn (Coresignal / Bright Data MCP) + ZeroBounce"]
    P -->|missing fields & mode=deep| E[Tier 2: Targeted Web Search]
    E --> F[Tier 3: LLM Extraction + Grounding Gate]
    F --> Z
```

### Key Design Decisions
- **Source Priority Hierarchy:** Merges company fields strictly in priority order (`LinkedIn [Coresignal / Bright Data MCP 55M dataset] > Company Website [Tier 1] > ZeroBounce > Web/LLM fallback`):
  - **LinkedIn Authority:** Queries Coresignal by domain (when funded) or Bright Data's 55M LinkedIn Company dataset (`gd_l1vikfnt1wgvvqz95w`) via MCP `search_dataset` (~0.87s query, with `_select_best_brightdata_hit` disambiguating flagship company pages by slug/domain/follower count over 1-follower noise) and REST fallback.
  - **Website Extraction (Tier 1):** Async DNS/MX (`dns.asyncresolver`), `512 KB` early-stop HTML streaming, zero-cost `<a href="...linkedin.com/company/...">` link discovery, JSON-LD `@graph` parsing, and affix-aware brand matching (`_brand_matches_domain`).
  - **ZeroBounce Hygiene:** Email deliverability + `domain_detected_services` SaaS stack + WHOIS registrant fallback (filtering privacy-proxy placeholders like `Domains By Proxy`).
  - **Cache Privacy Isolation:** `EnrichmentCache` (SQLite WAL) strips both `lead_email` and `email_validation` on write/read so coworker PII/email status never leaks across cached domain hits.
- **Mode & Credit Routing (`use_external_sources`):** Defaults to `False` in `fast` mode (`$0` API/LLM cost under `2000ms` inbound SLA) and `True` in `deep` mode (`15000ms` SLA), with optional per-request override.
- **A2A JSON-RPC 2.0 + REST Interface:** Exposes `GET /.well-known/agent.json` (discovery card), `POST /a2a` (JSON-RPC 2.0 `tasks/send` and `tasks/get` returning A2A `Task` + `Artifact` payloads), `POST /enrich` (sync REST fast-path), `POST /tasks` + `GET /tasks/{task_id}` (async REST), and `GET /metrics` (SLA pass rate, cache hit rate, cost).
- **Hard `latency_budget_ms` SLA:** Uses `asyncio.wait` partial-gather inside Tier 1 and `asyncio.wait_for` budget guards in the orchestrator—if a secondary page (`/careers`, `/pricing`) hangs, whatever resolved in time is preserved and returned gracefully with `domain_reachable=None` on full Tier 1 timeout.
- **Strict Grounding Gate:** Tier 3 LLM extractions are rejected if `source_url` is not in the retrieved URL set, if `evidence_snippet` (`>= 15` normalized chars) is not a verbatim substring of the retrieved source text, if `< 80%` of string value content tokens appear in `evidence_snippet`, if `hq_location` captures distributed-team boilerplate instead of an HQ, or if `ai_ml_hiring` lacks an explicit hiring phrase + AI/ML term. See [`evals/deep_audit.md`](evals/deep_audit.md) for the sampled human-review table.
- **SSRF Guardrails:** Validates hostnames, resolves IPs once per request before fetching (`dns.asyncresolver`), unwraps NAT64 (`64:ff9b::/96`) to check embedded IPv4s, disables automatic redirects, and validates each cross-host redirect hop (up to 3 hops, reusing `prechecked_host` on same-host redirects).

---

## Live Benchmark Results

### Fast mode (Tier 1 only, deterministic)
Run via `uv run python -m evals.run_evals` (`n = 16`, `mode=fast`, `latency_budget_ms=2000`, `bypass_cache=True`).

Across **2 consecutive runs** on the same network (`dns.asyncresolver` for A/AAAA + MX, prioritized homepage fetch):

| Metric | 2-Run Spread | Latest Run ([`evals/latest_report.md`](evals/latest_report.md)) |
|---|---:|---:|
| **Sample Size (`n`)** | 16 per run | **16** |
| **SLA Pass Rate (`<= 2000ms`)** | **93.8% – 100.0%** | **100.0%** |
| **p50 Latency** | **1603.69 – 1606.39 ms** | **1606.39 ms** |
| **p95 / p99 Latency** *(unstable at `n < 100`)* | **1886.81 – 2013.36 ms** | **1886.81 ms** |
| **Triage Accuracy (Reachability + Free Email)** | **93.8% – 100.0%** | **100.0%** |
| **Timed out in Tier 1 (reachability unknown)** | **0/16 – 1/16** | **0/16** |
| **Dead-Domain Latency** | **41.12 – 158.69 ms** | **41.12 ms** |
| **Company Name Accuracy (`fast` mode)** | **81.2%** | **81.2%** |
| **Provenance Grounding (Tier 1)** | **100.0%** | **100.0%** |

> **Honest note:** Prioritizing homepage fetch ahead of secondary pages stabilized `fast`-mode company-name accuracy at `81.2%` across both runs (`nebius.com` passed both), while cold-cache SLA pass ranged `93.8%–100.0%` due to external network/redirect variance.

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

### 100-Domain Caller-Side Concurrency (`n = 100`, `mode=fast`, `2000ms` SLA, cache cleared)
Run via `uv run python -m evals.concurrency_benchmark` against [`evals/golden_dataset_100.json`](evals/golden_dataset_100.json) (`98/100` labels live-verified HTTP 200; `2` bot-challenged entries remain `needs_human_review: true`):

- **Latest post-fix run (`c=1`):** `name+<=2s = 47/100`, `cutoff_hits = 45`, `within_2s = 100/100` *(includes empty responses at cutoff)*, `p50 = 1770.1 ms`, `p95 = 1879.5 ms`.
- **Latest post-fix run (`c=10`):** `name+<=2s = 35/100`, `cutoff_hits = 63`, `within_2s = 95/100` *(includes empty responses at cutoff)*, `p50 = 1861.1 ms`, `p95 = 2001.6 ms`.
- **Control spread (Session 7, 6 alternating runs across `359ac27` / `233d0fc`):** `name+<=2s` swung `26–72/100` (`c=1`) and `17–68/100` (`c=10`), tracking external DNS/HTTPS probe latency (`1189.4 ms` down to `507.1 ms`).

---

## Known Limitations
1. **Fast-mode latency & name extraction variance:** Tier 1 enforces an internal budget under the `2000ms` SLA; external redirects, TLS handshakes, and bot-challenged sites (e.g. `403`/`429` challenges) cause `name+<=2s` to vary widely (`26–72/100` at `c=1`, `17–68/100` at `c=10` across `n=100` runs) with internet latency.
2. **Deep-mode latency:** `mode=deep` had `p50: 4785.81 ms` and `16/50` leads hitting the `15000ms` Tier 2/3 budget (`68.0%` SLA pass); it is not designed for synchronous inbound routing.
3. **External LinkedIn & ZeroBounce latency:** Bright Data MCP dataset queries (~0.9–2s) and ZeroBounce full domain-info validation (~4–5s) stay off the default `fast` inbound path (`use_external_sources` defaults `False` in `fast`, `True` in `deep`) to protect both the 2s SLA and API credits.
4. **Hiring gate allowlist:** `ai_ml_hiring` uses a deliberate phrase allowlist (`_HIRING_PHRASES`) plus AI/ML term matching to prevent marketing-copy false positives, so it will miss valid hiring phrasings not in the allowlist.
5. **Small sample sizes:** Deep and 16-lead benchmarks use `n = 50` and `n = 16`, so tail percentiles (`p95`, `p99`) are unstable.
6. **DNS rebinding & JavaScript SPAs:** Pre-flight async DNS IP checks do not fully prevent TOCTOU DNS rebinding, and Tier 1 uses static HTTP fetching (client-rendered JS SPAs are not executed).

---

## Quickstart

### 1. Install & Configure
```bash
uv sync
cp .env.example .env
# Optional for Tier 3 deep mode: set NEBIUS_API_KEY (or GROQ_API_KEY / GEMINI_API_KEY) in .env
# Optional for LinkedIn & email verification priority: BRIGHTDATA_API_KEY, CORESIGNAL_API_KEY, ZEROBOUNCE_API_KEY
```

### 2. Start the A2A Server
```bash
uv run uvicorn gtm_enrichment.app:app --reload
```

### 3. Enrich an Inbound Lead (REST or A2A JSON-RPC 2.0)
```bash
# REST fast-path ($0 external APIs/LLM)
curl -X POST http://127.0.0.1:8000/enrich \
  -H "Content-Type: application/json" \
  -d '{"email": "infra@nebius.com", "mode": "fast", "latency_budget_ms": 2000}'

# REST deep waterfall (LinkedIn -> Website -> ZeroBounce -> Tier 2/3 LLM)
curl -X POST http://127.0.0.1:8000/enrich \
  -H "Content-Type: application/json" \
  -d '{"domain": "stripe.com", "mode": "deep", "latency_budget_ms": 15000}'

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
# Run 50 offline unit & integration tests (isolated from .env keys via tests/conftest.py)
uv run pytest -v

# Run fast-mode 16-account benchmark
uv run python -m evals.run_evals

# Run 100-domain caller-side concurrency benchmark (c=1 vs c=10)
uv run python -m evals.concurrency_benchmark

# Run deep-mode 50-account benchmark + hallucination audit
uv run python -m evals.run_evals --mode deep
```
