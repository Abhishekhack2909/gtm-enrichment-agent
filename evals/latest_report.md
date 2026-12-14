# Inbound Latency & Provenance Eval Report

- **Mode:** `fast` | **Latency SLA Budget:** `2000 ms`
- **SLA Pass Rate:** **93.8%**
- **Latency:** p50 `1298.12 ms` | p95 `2010.71 ms` | p99 `2010.71 ms`
- **Triage Accuracy (Reachability + Free Email):** **93.8%**
- **Company Name Accuracy:** **62.5%**
- **Provenance Grounding Rate:** **100.0%**
- **Avg Cost / Record:** `$0.0`

| Lead | Domain | Latency (ms) | SLA | Triage | Name | Grounded Fields |
|---|---|---:|:---:|:---:|:---:|:---:|
| nebius | nebius.com | 960.1 | PASS | PASS | FAIL | 4/4 |
| together | together.ai | 1708.41 | PASS | PASS | PASS | 5/5 |
| modal | modal.com | 1674.81 | PASS | PASS | PASS | 4/4 |
| replicate | replicate.com | 1667.22 | PASS | PASS | PASS | 5/5 |
| groq | groq.com | 432.8 | PASS | PASS | PASS | 4/4 |
| fireworks | fireworks.ai | 1391.71 | PASS | PASS | PASS | 6/6 |
| baseten | baseten.co | 2010.71 | FAIL | FAIL | FAIL | 0/0 |
| runpod | runpod.io | 1567.82 | PASS | PASS | FAIL | 1/1 |
| anyscale | anyscale.com | 1662.23 | PASS | PASS | FAIL | 1/1 |
| lambda | lambdalabs.com | 1298.12 | PASS | PASS | FAIL | 5/5 |
| stripe | stripe.com | 1227.1 | PASS | PASS | PASS | 4/4 |
| vercel | vercel.com | 837.38 | PASS | PASS | PASS | 4/4 |
| linear | linear.app | 1683.09 | PASS | PASS | FAIL | 1/1 |
| supabase | supabase.com | 866.9 | PASS | PASS | PASS | 4/4 |
| consumer_gmail | gmail.com | 0.1 | PASS | PASS | PASS | 0/0 |
| dead_domain | nonexistent-startup-9999.invalid | 28.63 | PASS | PASS | PASS | 0/0 |
