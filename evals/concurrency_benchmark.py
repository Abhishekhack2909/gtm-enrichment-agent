"""Caller-side sequential vs. 10-concurrent inbound latency benchmark."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import httpx

_SRC = str(Path(__file__).resolve().parent.parent / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from gtm_enrichment.app import create_app
from gtm_enrichment.config import Settings
from gtm_enrichment.orchestrator import EnrichmentOrchestrator


async def _call_enrich(
    client: httpx.AsyncClient,
    case: dict[str, Any],
    budget_ms: int,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    resp = await client.post(
        "/enrich",
        json={
            "email": case["email"],
            "mode": "fast",
            "latency_budget_ms": budget_ms,
            "bypass_cache": True,
        },
    )
    caller_ms = round((time.perf_counter() - t0) * 1000, 1)
    body = resp.json()
    name_val = body["record"]["company_name"]["value"]
    val = (name_val or "").lower()
    keywords = case.get("expected_company_keywords", [])
    name_ok = (
        any(re.search(rf"\b{re.escape(kw.lower())}\b", val) for kw in keywords)
        if keywords
        else name_val is None
    )
    return {
        "id": case["id"],
        "caller_ms": caller_ms,
        "within_2s": caller_ms <= budget_ms,
        "name_ok": name_ok,
        "cutoff_hit": name_val is None and caller_ms >= 1750,
    }


async def run_suite(cases: list[dict[str, Any]], concurrency: int, budget_ms: int) -> dict[str, Any]:
    cache_path = Path(f".cache/concurrency_bench_c{concurrency}.db")
    if cache_path.exists():
        cache_path.unlink()

    orch = EnrichmentOrchestrator(settings=Settings(cache_db_path=str(cache_path)))
    app = create_app(orchestrator=orch)
    sem = asyncio.Semaphore(concurrency)

    async def _bounded(client: httpx.AsyncClient, c: dict[str, Any]) -> dict[str, Any]:
        async with sem:
            return await _call_enrich(client, c, budget_ms)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://caller-bench",
        timeout=10.0,
    ) as client:
        results = await asyncio.gather(*(_bounded(client, c) for c in cases))

    lats = sorted(r["caller_ms"] for r in results)
    n = len(results)
    return {
        "n": n,
        "concurrency": concurrency,
        "within_2s": sum(1 for r in results if r["within_2s"]),
        "name_and_within_2s": sum(1 for r in results if r["within_2s"] and r["name_ok"]),
        "cutoff_hits": sum(1 for r in results if r["cutoff_hit"]),
        "p50_ms": lats[n // 2],
        "p95_ms": lats[min(n - 1, int(n * 0.95))],
    }


async def main_async(dataset_path: Path, limit: int, budget_ms: int) -> None:
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))[:limit]
    seq = await run_suite(cases, concurrency=1, budget_ms=budget_ms)
    conc = await run_suite(cases, concurrency=10, budget_ms=budget_ms)
    print(
        f"Sequential (c=1, n={seq['n']}): name+<=2s={seq['name_and_within_2s']}/{seq['n']}, "
        f"cutoff_hits={seq['cutoff_hits']}, within_2s={seq['within_2s']}/{seq['n']}, "
        f"p50={seq['p50_ms']}ms, p95={seq['p95_ms']}ms"
    )
    print(f"  within_2s includes empty responses at cutoff: {seq['cutoff_hits']}")
    print(
        f"Concurrent (c=10, n={conc['n']}): name+<=2s={conc['name_and_within_2s']}/{conc['n']}, "
        f"cutoff_hits={conc['cutoff_hits']}, within_2s={conc['within_2s']}/{conc['n']}, "
        f"p50={conc['p50_ms']}ms, p95={conc['p95_ms']}ms"
    )
    print(f"  within_2s includes empty responses at cutoff: {conc['cutoff_hits']}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", type=str, default=str(Path(__file__).parent / "golden_dataset_100.json"))
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--budget-ms", type=int, default=2000)
    args = p.parse_args()
    asyncio.run(main_async(Path(args.dataset), args.limit, args.budget_ms))


if __name__ == "__main__":
    main()
