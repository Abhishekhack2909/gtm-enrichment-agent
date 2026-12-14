# Deep & Provenance Eval Report

- **Mode:** `deep` | **Sample Size (n):** `50` | **Latency SLA Budget:** `15000 ms`
- **SLA Pass Rate:** **68.0%**
- **Latency:** p50 `4785.81 ms` | p95 `15013.16 ms` | p99 `15016.65 ms` *(with n < 100, p95 and p99 are unstable)*
- **Triage Accuracy (Reachability + Free Email):** **100.0%**
- **Timed out in Tier 1 (reachability unknown):** **0/50**
- **Hit Tier 2/3 budget (partial result):** **16/50**
- **Company Name Accuracy:** **82.0%**
- **Provenance Grounding (Overall):** **100.0%** | Tier 1: **100.0%** | Tier 3: **100.0%** (`9` fields)
- **Tokens (Total):** `32552` in / `23193` out | **Avg Est. Cost / Record:** `$0.000376` *(estimated at `$0.15`/1M in, `$0.6`/1M out)*

## Field Abstention Rates (% null)

| Field | Abstention Rate |
|---|---:|
| `company_name` | 28.0% |
| `description` | 32.0% |
| `industry` | 96.0% |
| `headcount_range` | 96.0% |
| `funding_stage` | 98.0% |
| `hq_location` | 94.0% |
| `mx_provider` | 22.0% |
| `ai_ml_hiring` | 92.0% |
| `gpu_or_inference_mentions` | 62.0% |
| `pricing_model` | 60.0% |

## Per-Lead Results

| Lead | Domain | Latency (ms) | SLA | Triage | Name | Grounded Fields |
|---|---|---:|:---:|:---:|:---:|:---:|
| nebius | nebius.com | 5218.01 | PASS | PASS | PASS | 4/4 |
| together | together.ai | 3132.52 | PASS | PASS | PASS | 5/5 |
| modal | modal.com | 4623.63 | PASS | PASS | PASS | 5/5 |
| replicate | replicate.com | 6472.73 | PASS | PASS | PASS | 5/5 |
| groq | groq.com | 15012.76 | FAIL | PASS | PASS | 4/4 |
| fireworks | fireworks.ai | 15016.65 | FAIL | PASS | PASS | 6/6 |
| baseten | baseten.co | 15010.18 | FAIL | PASS | PASS | 4/4 |
| runpod | runpod.io | 10538.33 | PASS | PASS | PASS | 5/5 |
| anyscale | anyscale.com | 1899.33 | PASS | PASS | FAIL | 1/1 |
| lambda | lambdalabs.com | 15013.16 | FAIL | PASS | FAIL | 5/5 |
| coreweave | coreweave.com | 3585.9 | PASS | PASS | PASS | 4/4 |
| crusoe | crusoe.ai | 15004.5 | FAIL | PASS | PASS | 5/5 |
| cerebras | cerebras.ai | 2014.49 | PASS | PASS | FAIL | 1/1 |
| sambanova | sambanova.ai | 4621.97 | PASS | PASS | PASS | 4/4 |
| weights_biases | wandb.ai | 14359.92 | PASS | PASS | FAIL | 2/2 |
| huggingface | huggingface.co | 15002.47 | FAIL | PASS | PASS | 4/4 |
| vllm | vllm.ai | 2272.35 | PASS | PASS | PASS | 4/4 |
| fal | fal.ai | 14584.09 | PASS | PASS | FAIL | 8/8 |
| hyperbolic | hyperbolic.xyz | 15008.66 | FAIL | PASS | PASS | 4/4 |
| tensordock | tensordock.com | 1910.69 | PASS | PASS | PASS | 3/3 |
| stripe | stripe.com | 15002.01 | FAIL | PASS | FAIL | 4/4 |
| vercel | vercel.com | 15014.12 | FAIL | PASS | PASS | 4/4 |
| linear | linear.app | 8780.12 | PASS | PASS | PASS | 6/6 |
| supabase | supabase.com | 15012.75 | FAIL | PASS | PASS | 4/4 |
| posthog | posthog.com | 3754.26 | PASS | PASS | PASS | 4/4 |
| resend | resend.com | 15000.58 | FAIL | PASS | PASS | 4/4 |
| neon | neon.tech | 5768.78 | PASS | PASS | PASS | 4/4 |
| clerk | clerk.com | 15004.25 | FAIL | PASS | PASS | 5/5 |
| raycast | raycast.com | 9798.06 | PASS | PASS | PASS | 5/5 |
| fly | fly.io | 15005.92 | FAIL | PASS | PASS | 3/3 |
| consumer_gmail | gmail.com | 0.13 | PASS | PASS | PASS | 0/0 |
| consumer_yahoo | yahoo.com | 0.14 | PASS | PASS | PASS | 0/0 |
| consumer_outlook | outlook.com | 0.1 | PASS | PASS | PASS | 0/0 |
| consumer_proton | proton.me | 0.09 | PASS | PASS | PASS | 0/0 |
| consumer_icloud | icloud.com | 0.1 | PASS | PASS | PASS | 0/0 |
| dead_1 | nonexistent-startup-9999.invalid | 303.88 | PASS | PASS | PASS | 0/0 |
| dead_2 | no-such-ai-cloud-8821.invalid | 148.16 | PASS | PASS | PASS | 0/0 |
| dead_3 | defunct-gpu-host-7741.invalid | 36.42 | PASS | PASS | PASS | 0/0 |
| dead_4 | missing-dns-record-6612.invalid | 76.2 | PASS | PASS | PASS | 0/0 |
| dead_5 | expired-domain-test-5530.invalid | 52.7 | PASS | PASS | PASS | 0/0 |
| js_notion | notion.so | 3027.39 | PASS | PASS | FAIL | 0/0 |
| js_figma | figma.com | 3360.37 | PASS | PASS | FAIL | 1/1 |
| js_openai | openai.com | 4785.81 | PASS | PASS | PASS | 3/3 |
| js_anthropic | anthropic.com | 15004.44 | FAIL | PASS | PASS | 3/3 |
| js_databricks | databricks.com | 8215.98 | PASS | PASS | PASS | 4/4 |
| subpage_github | github.com | 15013.11 | FAIL | PASS | PASS | 4/4 |
| subpage_cloudflare | cloudflare.com | 4401.11 | PASS | PASS | PASS | 3/3 |
| subpage_datadog | datadoghq.com | 4214.5 | PASS | PASS | PASS | 4/4 |
| subpage_snowflake | snowflake.com | 15007.59 | FAIL | PASS | FAIL | 4/4 |
| subpage_Scale | scale.com | 3795.92 | PASS | PASS | PASS | 8/8 |
