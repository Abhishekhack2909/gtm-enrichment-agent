# Inbound Latency & Provenance Eval Report

- **Mode:** `fast` | **Sample Size (n):** `16` | **Latency SLA Budget:** `2000 ms`
- **SLA Pass Rate:** **100.0%**
- **Latency:** p50 `1343.51 ms` | p95 `1729.9 ms` | p99 `1729.9 ms` *(with n < 100, p95 and p99 are unstable)*
- **Triage Accuracy (Reachability + Free Email):** **100.0%**
- **Timed out in Tier 1 (reachability unknown):** **0/16**
- **Hit Tier 2/3 budget (partial result):** **0/16**
- **Company Name Accuracy:** **81.2%**
- **Provenance Grounding (Overall):** **100.0%** | Tier 1: **100.0%** | Tier 3: NOT RUN (no Tier 3 extractions)
- **Tokens (Total):** `0` in / `0` out | **Avg Est. Cost / Record:** `$0.0` *(estimated at `$0.15`/1M in, `$0.6`/1M out)*

## Field Abstention Rates (% null)

| Field | Abstention Rate |
|---|---:|
| `company_name` | 18.8% |
| `description` | 25.0% |
| `industry` | 100.0% |
| `headcount_range` | 100.0% |
| `funding_stage` | 100.0% |
| `hq_location` | 100.0% |
| `mx_provider` | 12.5% |
| `ai_ml_hiring` | 81.2% |
| `gpu_or_inference_mentions` | 43.8% |
| `pricing_model` | 43.8% |

## Per-Lead Results

| Lead | Domain | Latency (ms) | SLA | Triage | Name | Grounded Fields |
|---|---|---:|:---:|:---:|:---:|:---:|
| nebius | nebius.com | 1343.51 | PASS | PASS | PASS | 4/4 |
| together | together.ai | 1729.9 | PASS | PASS | PASS | 5/5 |
| modal | modal.com | 1710.24 | PASS | PASS | PASS | 4/4 |
| replicate | replicate.com | 1688.54 | PASS | PASS | PASS | 5/5 |
| groq | groq.com | 481.49 | PASS | PASS | PASS | 4/4 |
| fireworks | fireworks.ai | 1308.36 | PASS | PASS | PASS | 6/6 |
| baseten | baseten.co | 1718.48 | PASS | PASS | PASS | 4/4 |
| runpod | runpod.io | 1327.54 | PASS | PASS | PASS | 5/5 |
| anyscale | anyscale.com | 1719.25 | PASS | PASS | FAIL | 1/1 |
| lambda | lambdalabs.com | 1674.35 | PASS | PASS | FAIL | 5/5 |
| stripe | stripe.com | 1383.85 | PASS | PASS | FAIL | 4/4 |
| vercel | vercel.com | 1616.75 | PASS | PASS | PASS | 4/4 |
| linear | linear.app | 999.55 | PASS | PASS | PASS | 5/5 |
| supabase | supabase.com | 738.91 | PASS | PASS | PASS | 4/4 |
| consumer_gmail | gmail.com | 0.12 | PASS | PASS | PASS | 0/0 |
| dead_domain | nonexistent-startup-9999.invalid | 2.35 | PASS | PASS | PASS | 0/0 |
