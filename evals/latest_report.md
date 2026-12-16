# Inbound Latency & Provenance Eval Report

- **Mode:** `fast` | **Sample Size (n):** `16` | **Latency SLA Budget:** `2000 ms`
- **SLA Pass Rate:** **100.0%**
- **Latency:** p50 `1113.42 ms` | p95 `1857.16 ms` | p99 `1857.16 ms` *(with n < 100, p95 and p99 are unstable)*
- **Triage Accuracy (Reachability + Free Email):** **100.0%**
- **Timed out in Tier 1 (reachability unknown):** **0/16**
- **Hit Tier 2/3 budget (partial result):** **0/16**
- **Company Name Accuracy:** **68.8%**
- **Provenance Grounding (Overall):** **100.0%** | Tier 1: **100.0%** | Tier 3: NOT RUN (no Tier 3 extractions)
- **Tokens (Total):** `0` in / `0` out | **Avg Est. Cost / Record:** `$0.0` *(estimated at `$0.15`/1M in, `$0.6`/1M out)*

## Field Abstention Rates (% null)

| Field | Abstention Rate |
|---|---:|
| `company_name` | 37.5% |
| `description` | 37.5% |
| `industry` | 100.0% |
| `headcount_range` | 100.0% |
| `funding_stage` | 100.0% |
| `hq_location` | 100.0% |
| `mx_provider` | 12.5% |
| `ai_ml_hiring` | 100.0% |
| `gpu_or_inference_mentions` | 68.8% |
| `pricing_model` | 100.0% |

## Per-Lead Results

| Lead | Domain | Latency (ms) | SLA | Triage | Name | Grounded Fields |
|---|---|---:|:---:|:---:|:---:|:---:|
| nebius | nebius.com | 822.37 | PASS | PASS | PASS | 4/4 |
| together | together.ai | 1846.14 | PASS | PASS | FAIL | 1/1 |
| modal | modal.com | 1842.64 | PASS | PASS | FAIL | 1/1 |
| replicate | replicate.com | 1665.75 | PASS | PASS | PASS | 3/3 |
| groq | groq.com | 338.63 | PASS | PASS | PASS | 4/4 |
| fireworks | fireworks.ai | 1063.03 | PASS | PASS | PASS | 4/4 |
| baseten | baseten.co | 1857.16 | PASS | PASS | FAIL | 1/1 |
| runpod | runpod.io | 1113.42 | PASS | PASS | PASS | 4/4 |
| anyscale | anyscale.com | 1851.57 | PASS | PASS | FAIL | 1/1 |
| lambda | lambdalabs.com | 1633.97 | PASS | PASS | FAIL | 4/4 |
| stripe | stripe.com | 1213.66 | PASS | PASS | PASS | 3/3 |
| vercel | vercel.com | 401.96 | PASS | PASS | PASS | 3/3 |
| linear | linear.app | 1362.49 | PASS | PASS | PASS | 3/3 |
| supabase | supabase.com | 635.54 | PASS | PASS | PASS | 3/3 |
| consumer_gmail | gmail.com | 0.22 | PASS | PASS | PASS | 0/0 |
| dead_domain | nonexistent-startup-9999.invalid | 246.67 | PASS | PASS | PASS | 0/0 |
