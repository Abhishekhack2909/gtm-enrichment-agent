"""Automated Inbound Latency & Provenance Eval Suite."""

from __future__ import annotations

import asyncio
import json
import math
import sys
from pathlib import Path
from typing import Any

_SRC = str(Path(__file__).resolve().parent.parent / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from gtm_enrichment.config import Settings
from gtm_enrichment.orchestrator import EnrichmentOrchestrator
from gtm_enrichment.schemas import EnrichRequest, EnrichResponse, EnrichmentMode


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def check_provenance_coverage(res: EnrichResponse) -> tuple[int, int]:
    """Return (grounded_fields, total_non_null_fields) for zero-hallucination audit."""
    rec = res.record
    fields = [
        rec.company_name,
        rec.description,
        rec.industry,
        rec.headcount_range,
        rec.funding_stage,
        rec.hq_location,
        rec.infra_signals.mx_provider,
        rec.infra_signals.ai_ml_hiring,
        rec.infra_signals.gpu_or_inference_mentions,
        rec.infra_signals.pricing_model,
    ]
    non_null = [f for f in fields if f.value is not None]
    grounded = [f for f in non_null if f.source_url and f.evidence_snippet]
    return len(grounded), len(non_null)


def score_case(case: dict[str, Any], res: EnrichResponse) -> dict[str, Any]:
    rec = res.record
    reach_ok = rec.domain_reachable == case["expected_reachable"]
    free_ok = rec.is_free_email_provider == case["expected_free_email"]

    keywords = case.get("expected_company_keywords", [])
    if keywords:
        val = (rec.company_name.value or "").lower()
        name_ok = any(kw.lower() in val for kw in keywords)
    else:
        name_ok = rec.company_name.value is None

    grounded, non_null = check_provenance_coverage(res)
    return {
        "id": case["id"],
        "domain": rec.domain,
        "latency_ms": res.telemetry.latency_ms,
        "sla_met": res.telemetry.sla_met,
        "timed_out_early": res.telemetry.timed_out_early,
        "reach_ok": reach_ok,
        "free_ok": free_ok,
        "name_ok": name_ok,
        "grounded": grounded,
        "non_null": non_null,
        "cost_usd": res.telemetry.estimated_cost_usd,
    }


async def run_benchmark(
    dataset_path: Path,
    budget_ms: int = 2000,
    mode: EnrichmentMode = EnrichmentMode.FAST,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    settings = Settings(cache_db_path=".cache/eval_cache.db")
    orch = EnrichmentOrchestrator(settings=settings)

    rows: list[dict[str, Any]] = []
    for idx, case in enumerate(cases, start=1):
        req = EnrichRequest(
            email=case["email"],
            mode=mode,
            latency_budget_ms=budget_ms,
            bypass_cache=True,
        )
        res = await orch.enrich(req, task_id=f"eval_{idx}")
        rows.append(score_case(case, res))

    latencies = [r["latency_ms"] for r in rows]
    total_non_null = sum(r["non_null"] for r in rows)
    total_grounded = sum(r["grounded"] for r in rows)

    summary = {
        "total_cases": len(rows),
        "budget_ms": budget_ms,
        "mode": mode.value,
        "sla_pass_rate": round(sum(r["sla_met"] for r in rows) / len(rows) * 100, 1),
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
        "p99_ms": percentile(latencies, 99),
        "triage_accuracy_pct": round(
            sum(r["reach_ok"] and r["free_ok"] for r in rows) / len(rows) * 100, 1
        ),
        "company_name_accuracy_pct": round(
            sum(r["name_ok"] for r in rows) / len(rows) * 100, 1
        ),
        "provenance_grounding_pct": round(
            (total_grounded / total_non_null * 100) if total_non_null else 100.0, 1
        ),
        "avg_cost_usd": round(sum(r["cost_usd"] for r in rows) / len(rows), 6),
    }
    return rows, summary


def format_markdown_report(rows: list[dict[str, Any]], summary: dict[str, Any]) -> str:
    lines = [
        "# Inbound Latency & Provenance Eval Report",
        "",
        f"- **Mode:** `{summary['mode']}` | **Latency SLA Budget:** `{summary['budget_ms']} ms`",
        f"- **SLA Pass Rate:** **{summary['sla_pass_rate']}%**",
        f"- **Latency:** p50 `{summary['p50_ms']} ms` | p95 `{summary['p95_ms']} ms` | p99 `{summary['p99_ms']} ms`",
        f"- **Triage Accuracy (Reachability + Free Email):** **{summary['triage_accuracy_pct']}%**",
        f"- **Company Name Accuracy:** **{summary['company_name_accuracy_pct']}%**",
        f"- **Provenance Grounding Rate:** **{summary['provenance_grounding_pct']}%**",
        f"- **Avg Cost / Record:** `${summary['avg_cost_usd']}`",
        "",
        "| Lead | Domain | Latency (ms) | SLA | Triage | Name | Grounded Fields |",
        "|---|---|---:|:---:|:---:|:---:|:---:|",
    ]
    for r in rows:
        lines.append(
            f"| {r['id']} | {r['domain']} | {r['latency_ms']} | "
            f"{'PASS' if r['sla_met'] else 'FAIL'} | "
            f"{'PASS' if (r['reach_ok'] and r['free_ok']) else 'FAIL'} | "
            f"{'PASS' if r['name_ok'] else 'FAIL'} | "
            f"{r['grounded']}/{r['non_null']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    dataset = Path(__file__).parent / "golden_dataset.json"
    rows, summary = asyncio.run(run_benchmark(dataset))
    report = format_markdown_report(rows, summary)
    out_path = Path(__file__).parent / "latest_report.md"
    out_path.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
