# Inbound Latency & Provenance Eval Report

- **Mode:** `fast` | **Sample Size (n):** `16` | **Latency SLA Budget:** `2000 ms`
- **SLA Pass Rate:** **100.0%**
- **Latency:** p50 `1606.39 ms` | p95 `1886.81 ms` | p99 `1886.81 ms` *(with n < 100, p95 and p99 are unstable)*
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
| `description` | 18.8% |
| `industry` | 100.0% |
| `headcount_range` | 100.0% |
| `funding_stage` | 100.0% |
| `hq_location` | 100.0% |
| `mx_provider` | 18.8% |
| `ai_ml_hiring` | 100.0% |
| `gpu_or_inference_mentions` | 43.8% |
| `pricing_model` | 81.2% |

## Per-Lead Results

| Lead | Domain | Latency (ms) | SLA | Triage | Name | Grounded Fields |
|---|---|---:|:---:|:---:|:---:|:---:|
| nebius | nebius.com | 1516.21 | PASS | PASS | PASS | 4/4 |
| together | together.ai | 1650.15 | PASS | PASS | PASS | 3/3 |
| modal | modal.com | 1722.56 | PASS | PASS | FAIL | 1/1 |
| replicate | replicate.com | 1606.39 | PASS | PASS | PASS | 5/5 |
| groq | groq.com | 757.99 | PASS | PASS | PASS | 4/4 |
| fireworks | fireworks.ai | 1655.91 | PASS | PASS | PASS | 4/4 |
| baseten | baseten.co | 1637.31 | PASS | PASS | PASS | 4/4 |
| runpod | runpod.io | 1379.25 | PASS | PASS | PASS | 4/4 |
| anyscale | anyscale.com | 1612.28 | PASS | PASS | PASS | 4/4 |
| lambda | lambdalabs.com | 1886.81 | PASS | PASS | FAIL | 4/4 |
| stripe | stripe.com | 1655.48 | PASS | PASS | FAIL | 3/3 |
| vercel | vercel.com | 826.31 | PASS | PASS | PASS | 4/4 |
| linear | linear.app | 1636.66 | PASS | PASS | PASS | 3/3 |
| supabase | supabase.com | 1017.1 | PASS | PASS | PASS | 4/4 |
| consumer_gmail | gmail.com | 0.19 | PASS | PASS | PASS | 0/0 |
| dead_domain | nonexistent-startup-9999.invalid | 41.12 | PASS | PASS | PASS | 0/0 |
