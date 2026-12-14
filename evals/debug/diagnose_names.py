"""Diagnostic script for Task 4: inspect raw HTML metadata for failing name leads."""

import asyncio
import httpx
from bs4 import BeautifulSoup
from gtm_enrichment.tiers.tier1_deterministic import run_tier1

TARGETS = ["nebius.com", "runpod.io", "anyscale.com", "lambdalabs.com", "linear.app"]


async def main() -> None:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; GTM-Enrichment-Agent/0.1)"}
    async with httpx.AsyncClient(timeout=5.0, headers=headers, follow_redirects=True) as client:
        for domain in TARGETS:
            t1 = await run_tier1(domain, timeout=2.0)
            chosen = t1.record.company_name.value
            try:
                resp = await client.get(f"https://{domain}")
                soup = BeautifulSoup(resp.text, "html.parser")
                title = soup.title.string.strip() if soup.title and soup.title.string else None
                og_site = (soup.find("meta", attrs={"property": "og:site_name"}) or {}).get("content")
                og_title = (soup.find("meta", attrs={"property": "og:title"}) or {}).get("content")
                app_name = (soup.find("meta", attrs={"name": "application-name"}) or {}).get("content")
                status = resp.status_code
                final_url = str(resp.url)
            except Exception as exc:
                title = og_site = og_title = app_name = None
                status = f"ERR:{exc}"
                final_url = ""
            print(f"=== {domain} (status={status}, final={final_url}) ===")
            print(f"  chosen={chosen!r}")
            print(f"  title={title!r}")
            print(f"  og:site_name={og_site!r} | og:title={og_title!r} | app_name={app_name!r}")


if __name__ == "__main__":
    asyncio.run(main())
