# Deep-Mode Tier 3 Hallucination Audit

- **Random Seed:** `42` | **Total Non-Null Tier 3 Extractions:** `9`
- **Audit Summary:** **8/9 `supported`**, **1/9 `not supported`** (Row 6 `linear.app` team-distribution phrase, subsequently blocked by Session 4's `hq_location` guard).

| # | Lead | Field | Value | Source URL | Evidence Snippet | Human Review (supported / not supported) |
|---:|---|---|---|---|---|---|
| 1 | fal | `industry` | Generative AI | https://fal.ai/about | Fastest Generative AI Platform for Developers | `supported` |
| 2 | modal | `description` | Serve LLMs, image, video, and audio models, from real-time to batch | https://modal.com/pricing | Serve LLMs, image, video, and audio models, from real-time to batch | `supported` |
| 3 | raycast | `funding_stage` | Series B | https://www.raycast.com/careers | 2024 Series B We announced our Series B of $30M, led by Atomico. | `supported` |
| 4 | fal | `headcount_range` | 150+ employees | https://fal.ai/careers | SF, CA Headquarter 150+ employees and growing | `supported` |
| 5 | subpage_Scale | `hq_location` | San Francisco, CA | https://scale.com/about | Headquarters: San Francisco, CA | `supported` |
| 6 | linear | `hq_location` | North America and Europe | https://linear.app/about | Our team is distributed across North America and Europe | `not supported` *(team distribution != HQ; fixed in Session 4)* |
| 7 | subpage_Scale | `headcount_range` | 1,000+ | https://scale.com/about | Employees 1,000+ | `supported` |
| 8 | subpage_Scale | `industry` | Artificial Intelligence | https://scale.com | Artificial Intelligence Real Research Life Science Medicine Energy Infrastructure Sovereignty Robotics Defense Operations Healthcare Autonomy Logistics | `supported` |
| 9 | fal | `hq_location` | San Francisco, CA | https://fal.ai/about | We are headquartered in San Francisco, but our team spans the globe | `supported` *(state confirmed via row 4)* |
