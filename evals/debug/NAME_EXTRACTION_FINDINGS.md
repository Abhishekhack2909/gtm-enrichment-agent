# Name Extraction Diagnostic Findings (Task 4)

## Root Causes Identified
1. **Marketing-tagline `<title>` without `og:site_name` (`nebius.com`):**
   - `title="The Ultimate AI Cloud"`, `og:site_name=None`, `application-name=None`.
   - Previous logic fell back to `<title>` (`"The Ultimate AI Cloud"`) and never checked JSON-LD `Organization.name`, footer copyright (`© ... Nebius`), or exact domain-stem presence in homepage text.
2. **Timeout cancellation on `www.` / cross-domain redirects (`runpod.io`, `anyscale.com`, `lambdalabs.com`):**
   - `runpod.io -> https://www.runpod.io/`, `anyscale.com -> https://www.anyscale.com/`, `lambdalabs.com -> https://lambda.com/` each incur a redirect hop + extra DNS/TLS handshake.
   - Redundant `socket.getaddrinfo` on hop 0 plus a tight `1.65s` gather window caused `results[0]` (homepage) to be cancelled (`chosen=None`).

## Generic Fix Applied (`src/gtm_enrichment/tiers/tier1_deterministic.py`)
- Extracted `jsonld_org_name` from `application/ld+json` `Organization` schema before stripping `<script>` tags.
- When `og:site_name`, `application-name`, `jsonld_org_name`, and domain-stem `<title>` matches are absent, check copyright notice / exact domain-stem word in homepage text before falling back to a generic `<title>` tagline.
- Skipped redundant `socket.getaddrinfo` on hop 0 (`prechecked_host=domain`) and set `per_req_timeout = min(timeout, 1.9)`.

## Diagnostic Before/After (`evals/debug/diagnose_names.py`, `timeout=2.0`)
- `nebius.com`: `'The Ultimate AI Cloud'` -> `'Nebius'`
- `runpod.io`: `None` -> `'Runpod'`
- `linear.app`: `'Linear'` (app_name) -> `'Linear'`
- `anyscale.com`: `None` -> `None` (redirect to `www.anyscale.com` exceeded 2.0s)
- `lambdalabs.com`: `None` -> `None` (redirect to `lambda.com` exceeded 2.0s)
