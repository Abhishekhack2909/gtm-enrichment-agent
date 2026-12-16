# Changes Summary

Baseline unit test count at start of session: **19 passed**.
Final unit test count after all tasks: **32 passed** (`@pytest.mark.live` registered and skipped by default).

## Task 1 — Grounding Gate
- **What changed:** Removed the `ev_norm[:32]` prefix bypass, raised minimum normalized evidence length to 15 chars, enforced whole-substring verbatim matching, added `>=80%` content-word overlap check for string values, added hiring-keyword verification for `ai_ml_hiring`, and set specific rejection `abstention_reason` messages.
- **Files:** `src/gtm_enrichment/tiers/tier3_llm.py`, `tests/test_grounding_gate.py`.
- **Tests:** 19 passed → 24 passed (+5 new tests).

## Task 2 — Nullable Timeout Reachability
- **What changed:** Changed `GoldenRecord.domain_reachable` to `Optional[bool] = None`, set `domain_reachable=None` on Tier 1 timeout, updated orchestrator early-stop to `record.domain_reachable is False`, and updated `evals/run_evals.py` to report `Timed Out (Unknown Reachability)` separately.
- **Files:** `src/gtm_enrichment/schemas.py`, `src/gtm_enrichment/orchestrator.py`, `evals/run_evals.py`, `tests/test_phase4_inbound_and_evals.py`.
- **Tests:** 24 passed → 25 passed (+1 new test).

## Task 3 — SSRF Guardrails in Tier 1
- **What changed:** Added `socket.getaddrinfo` pre-flight IP validation (`is_private`, `is_loopback`, `is_link_local`, `is_multicast`, `is_reserved`, `is_unspecified`, including IPv6 and RFC 6052 NAT64 unwrapping), disabled `follow_redirects`, implemented manual redirect following (max 3 hops) with per-hop domain and IP checks, and surfaced `ssrf_blocked` in `telemetry.llm_error` without marking the domain unreachable.
- **Files:** `src/gtm_enrichment/tiers/tier1_deterministic.py`, `src/gtm_enrichment/orchestrator.py`, `tests/test_ssrf.py`.
- **Tests:** 25 passed → 30 passed (+5 new tests, plus 1 NAT64 test added during live eval debugging → 31 passed).

## Task 4 — Company-Name Extraction Investigation
- **What changed:** Added `evals/debug/diagnose_names.py` and `evals/debug/NAME_EXTRACTION_FINDINGS.md`. Added generic JSON-LD `Organization.name` extraction, copyright/domain-stem body fallback before generic `<title>` taglines, and skipped redundant hop-0 DNS lookups (`prechecked_host`).
- **Files:** `src/gtm_enrichment/tiers/tier1_deterministic.py`, `evals/debug/diagnose_names.py`, `evals/debug/NAME_EXTRACTION_FINDINGS.md`.
- **Tests:** 30 passed → 30 passed.

## Task 5 — Deep-Mode 50-Lead Evaluation
- **What changed:** Added `--mode`, `--dataset`, and `--budget-ms` CLI options to `evals/run_evals.py`, created 50-lead `evals/golden_dataset_deep.json` (all with `needs_human_review: true`), added Tier 1 vs Tier 3 grounding split, per-field abstention rates, token/cost totals with price constants, and `evals/deep_audit.md` random sampler (`seed=42`). Regenerated `evals/latest_report.md` and generated `evals/deep_report.md` and `evals/deep_audit.md`.
- **Files:** `evals/run_evals.py`, `evals/golden_dataset_deep.json`, `evals/latest_report.md`, `evals/deep_report.md`, `evals/deep_audit.md`.
- **Tests:** 31 passed → 31 passed.

## Task 6 — Suite Health & Live Marker
- **What changed:** Registered `live` pytest marker and `addopts = "-m 'not live'"` in `pyproject.toml`. Added `test_orchestrator_never_returns_ungrounded_tier3_field`.
- **Files:** `pyproject.toml`, `tests/test_grounding_gate.py`.
- **Tests:** 31 passed → 32 passed.

## Task 7 — Honest README
- **What changed:** Qualified grounding gate claims, split benchmark section into Fast mode (`n=16`) and Deep mode (`n=50`) with session-measured numbers, kept Avg Est. Cost / Record in Deep mode only, and added Known Limitations.
- **Files:** `README.md`.

## Task 8 — Project Hygiene
- **What changed:** Removed `__pycache__` and `*.pyc` under `src/`, `tests/`, and `evals/`, verified `.gitignore` excludes `.env`, `.cache/`, `.venv/`, and `__pycache__/`, and left non-eval `.cache/*.db` files untouched.

---

# Session 3

Test count before: **32 passed**.
Test count after: **34 passed** (0 failed, 0 skipped).

## Task 1 — Tier 1 Timing Instrumentation
- **What changed:** Added `GTM_DEBUG_TIMING=1` instrumentation to `src/gtm_enrichment/tiers/tier1_deterministic.py` and `evals/run_evals.py`, generating `evals/debug/timing_breakdown.md`.

## Task 2 — Fast Path Restored to 2s SLA
- **What changed:** Resolved each hostname once per request via `check_host_safety(domain)`, returned `domain_reachable=False` immediately on DNS failure (NXDOMAIN / no address) without running MX/HTTP, kept MX + HTTP concurrent, and enforced a `1.70s` internal Tier 1 budget below the `2000ms` hard SLA.
- **Files:** `src/gtm_enrichment/tiers/tier1_deterministic.py`.
- **Fast-mode metrics (before → after, `n=16`):**
  - SLA pass rate: `56.2%` → **`100.0%`** (16/16)
  - Tier 1 timeouts (unknown): `7/16` → **`0/16`**
  - Dead-domain latency: `2014.35 ms` → **`2.35 ms`**
  - `consumer_gmail` latency: `0.08 ms` → **`0.12 ms`**
  - Company name accuracy: `50.0%` → **`81.2%`** (`nebius.com` PASS)

## Task 3 — Hiring Gate Precision
- **What changed:** Replaced single-word `_HIRING_KEYWORDS` with deliberate multi-word `_HIRING_PHRASES` allowlist plus `_AI_ML_TERMS` word-boundary check in `src/gtm_enrichment/tiers/tier3_llm.py`. Added 2 new tests (+1 updated) in `tests/test_grounding_gate.py`.
- **Tests:** `32 passed` → `34 passed`.

## Task 4 & 5 — Deep-Mode Timeout Reporting & Audit Rerun
- **What changed:** Split timeout reporting in `evals/run_evals.py` into `Timed out in Tier 1 (reachability unknown)` (`0/50`) and `Hit Tier 2/3 budget (partial result)` (`16/50`). Reran `uv run python -m evals.run_evals --mode deep` (`n=50`, `SLA pass: 68.0%`, `p50: 4785.81 ms`, `Name: 82.0%`, `Tier 3 fields: 9`, `$0.000376`/record).
- **Audit (`evals/deep_audit.md`):** Seed `42` sampled all `9` non-null Tier 3 extractions (the previous `nebius ai_ml_hiring=True` false positive was rejected by the new hiring gate). Rows left unmarked for human review.

## Task 6 & 7 — Docs & Commit
- **What changed:** Updated `README.md` and `CHANGES.md` to match Session 3's measured numbers and Known Limitations.

---

# Session 4 (Async DNS + Grounding Tightening + 3-Run Fast-Mode Spread)

Test count before: **34 passed**.
Test count after: **37 passed** (0 failed, 0 skipped).

- **Grounding Gate (`src/gtm_enrichment/tiers/tier3_llm.py`, `tests/test_grounding_gate.py`):**
  - Tightened `hq_location` to reject distributed-team phrasing (`"distributed"`, `"remote"`, `"across"`, `"team is"`) unless an explicit HQ indicator (`"headquarter"`, `"hq"`, `"based in"`, `"located in"`) is present.
  - Switched string value token matching to exact whole-word membership (`t in ev_token_set`), removing substring `t in ev_norm`.
- **Async DNS (`src/gtm_enrichment/tiers/tier1_deterministic.py`, `tests/test_ssrf.py`):**
  - Replaced un-cancellable `socket.getaddrinfo` in worker threads with `dns.asyncresolver.Resolver()` (`1.0s` explicit lifetime) so stalled DNS returns `domain_reachable=None` (`unknown`) cleanly without blocking the `2000ms` budget.
- **3 Consecutive Fast-Mode Runs (`n=16`, `2000ms` SLA, `bypass_cache=True`):**
  - Run 1: SLA `93.8%` (`15/16`), Triage `87.5%`, Tier 1 timeouts `2/16`, Name `25.0%`, p50 `1713.01 ms`, Dead domain `119.76 ms`.
  - Run 2: SLA `87.5%` (`14/16`), Triage `75.0%`, Tier 1 timeouts `4/16`, Name `56.2%`, p50 `1716.70 ms`, Dead domain `8.40 ms`.
  - Run 3: SLA `100.0%` (`16/16`), Triage `93.8%`, Tier 1 timeouts `0/16`, Name `62.5%`, p50 `1645.82 ms`, Dead domain `9.76 ms`.

---

# Session 5 (`.gitattributes` + Async MX + Prioritized Homepage Fetch, `0d1340c`)

Test count: **37 passed** (0 failed, 0 skipped).

- **Line Endings (`.gitattributes`):** Added `* text=auto eol=lf` and renormalized LF line endings.
- **Async MX (`src/gtm_enrichment/tiers/tier1_deterministic.py`):** Replaced `lookup_mx_sync` with `lookup_mx_async` (`dns.asyncresolver.Resolver`, `min(1.2, internal_budget_s)` lifetime).
- **Prioritized Homepage Fetch:** Fetches `https://{domain}` ahead of `/about`, `/pricing`, `/careers` to avoid TLS/socket contention.
- **2 Consecutive Fast-Mode Runs (`n=16`, `2000ms` SLA, `bypass_cache=True`):**
  - Run 1: SLA `93.8%` (`15/16`), Triage `93.8%`, Tier 1 timeouts `1/16`, Name `81.2%`, p50 `1603.69 ms`, Dead domain `158.69 ms`.
  - Run 2: SLA `100.0%` (`16/16`), Triage `100.0%`, Tier 1 timeouts `0/16`, Name `81.2%`, p50 `1606.39 ms`, Dead domain `41.12 ms`.

---

# Session 6 (100-Domain Concurrency Profiling + 256KB Streaming + WAL Cache)

Test count: **41 passed** (0 failed, 0 skipped).

- **Profiling (`c=10`):** Measured per-step latency (`dns`: `2.3–98.9 ms`, `mx`: `2.1–89.6 ms`, `cache_w`: `5.35–6.93 ms`). Primary bottleneck was `client.get()` downloading full multi-megabyte HTML bodies on redirect-heavy enterprise homepages before hitting the `1.85s` cutoff.
- **Changes (`src/gtm_enrichment/tiers/tier1_deterministic.py`, `src/gtm_enrichment/cache.py`, `evals/golden_dataset_100.json`):**
  - Switched live HTTP fetch to `client.stream("GET", ...)` reading at most `262144` bytes (256KB).
  - Enabled SQLite `PRAGMA journal_mode=WAL` and `PRAGMA synchronous=NORMAL` in `EnrichmentCache`.
- **Clean 100-Domain Caller-Side Benchmark (`n=100`, `2000ms` SLA, cache deleted before each run):**
  - **Before (`985e0fd`):**
    - `c=1`: `100/100 <= 2s`, `name+<=2s: 69/100`, `p50: 1316.9 ms`, `p95: 1875.4 ms`
    - `c=10`: `92/100 <= 2s`, `name+<=2s: 69/100`, `p50: 1313.0 ms`, `p95: 2025.9 ms`
  - **After (256KB stream + WAL):**
    - `c=1`: **`100/100 <= 2s`**, **`name+<=2s: 77/100`**, `p50: 1105.5 ms`, `p95: 1872.0 ms`
    - `c=10`: **`97/100 <= 2s`**, **`name+<=2s: 75/100`**, `p50: 1242.8 ms`, `p95: 1946.7 ms`
- **Label & Whole-Word Tightening (`evals/golden_dataset_100.json`, `evals/concurrency_benchmark.py`):** Added `"needs_human_review": true` to all 100 entries and switched `name_ok` to whole-word regex `\b...\b` (`c=1`: `100/100 <= 2s`, `68/100` name+<=2s, `p50: 1273.1 ms`; `c=10`: `98/100 <= 2s`, `42/100` name+<=2s, `p50: 1851.7 ms`, `p95: 1931.3 ms`).
