# Inbound Latency & Provenance Eval Report

- **Mode:** `fast` | **Sample Size (n):** `16` | **Latency SLA Budget:** `2000 ms`
- **SLA Pass Rate:** **100.0%**
- **Latency:** p50 `1645.82 ms` | p95 `1902.36 ms` | p99 `1902.36 ms` *(with n < 100, p95 and p99 are unstable)*
- **Triage Accuracy (Reachability + Free Email):** **93.8%**
- **Timed out in Tier 1 (reachability unknown):** **0/16**
- **Hit Tier 2/3 budget (partial result):** **0/16**
- **Company Name Accuracy:** **62.5%**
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
| `mx_provider` | 18.8% |
| `ai_ml_hiring` | 87.5% |
| `gpu_or_inference_mentions` | 62.5% |
| `pricing_model` | 68.8% |

## Per-Lead Results

| Lead | Domain | Latency (ms) | SLA | Triage | Name | Grounded Fields |
|---|---|---:|:---:|:---:|:---:|:---:|
| nebius | nebius.com | 1795.38 | PASS | PASS | PASS | 4/4 |
| together | together.ai | 1902.36 | PASS | PASS | PASS | 5/5 |
| modal | modal.com | 1708.03 | PASS | PASS | FAIL | 1/1 |
| replicate | replicate.com | 1645.82 | PASS | PASS | PASS | 5/5 |
| groq | groq.com | 689.06 | PASS | PASS | PASS | 4/4 |
| fireworks | fireworks.ai | 1718.7 | PASS | PASS | FAIL | 1/1 |
| baseten | baseten.co | 1578.83 | PASS | PASS | PASS | 4/4 |
| runpod | runpod.io | 1712.75 | PASS | PASS | FAIL | 1/1 |
| anyscale | anyscale.com | 1719.29 | PASS | PASS | FAIL | 1/1 |
| lambda | lambdalabs.com | 1731.49 | PASS | PASS | FAIL | 5/5 |
| stripe | stripe.com | 1778.1 | PASS | PASS | FAIL | 3/3 |
| vercel | vercel.com | 1033.58 | PASS | PASS | PASS | 4/4 |
| linear | linear.app | 1358.76 | PASS | FAIL | PASS | 4/4 |
| supabase | supabase.com | 1147.21 | PASS | PASS | PASS | 4/4 |
| consumer_gmail | gmail.com | 0.25 | PASS | PASS | PASS | 0/0 |
| dead_domain | nonexistent-startup-9999.invalid | 9.76 | PASS | PASS | PASS | 0/0 |
