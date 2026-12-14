"""Automated Inbound Latency & Deep Provenance Eval Suite."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import sys
from pathlib import Path
from typing import Any

_SRC = str(Path(__file__).resolve().parent.parent / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from gtm_enrichment.config import Settings
from gtm_enrichment.orchestrator import EnrichmentOrchestrator
from gtm_enrichment.schemas import (
    EnrichRequest,
    EnrichResponse,
    EnrichmentMode,
    EnrichmentTier,
)
from gtm_enrichment.tiers.tier3_llm import _PRICE_PER_1M_INPUT, _PRICE_PER_1M_OUTPUT

_FIELD_NAMES = (
    "company_name",
    "description",
    "industry",
    "headcount_range",
    "funding_stage",
    "hq_location",
    "mx_provider",
    "ai_ml_hiring",
    "gpu_or_inference_mentions",
    "pricing_model",
)


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def _iter_record_fields(res: EnrichResponse):
    rec = res.record
    return [
        ("company_name", rec.company_name),
        ("description", rec.description),
        ("industry", rec.industry),
        ("headcount_range", rec.headcount_range),
        ("funding_stage", rec.funding_stage),
        ("hq_location", rec.hq_location),
        ("mx_provider", rec.infra_signals.mx_provider),
        ("ai_ml_hiring", rec.infra_signals.ai_ml_hiring),
        ("gpu_or_inference_mentions", rec.infra_signals.gpu_or_inference_mentions),
        ("pricing_model", rec.infra_signals.pricing_model),
    ]


def check_provenance_coverage(res: EnrichResponse) -> tuple[int, int]:
    """Return (grounded_fields, total_non_null_fields) for provenance audit."""
    fields = [f for _, f in _iter_record_fields(res)]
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
    t1_non_null = t1_grounded = t3_non_null = t3_grounded = 0
    null_fields: dict[str, bool] = {}
    t3_samples: list[dict[str, Any]] = []

    for fname, field in _iter_record_fields(res):
        is_null = field.value is None
        null_fields[fname] = is_null
        if is_null:
            continue
        has_prov = bool(field.source_url and field.evidence_snippet)
        if field.tier == EnrichmentTier.TIER_1_DETERMINISTIC:
            t1_non_null += 1
            if has_prov:
                t1_grounded += 1
        elif field.tier == EnrichmentTier.TIER_3_LLM_EXTRACTION:
            t3_non_null += 1
            if has_prov:
                t3_grounded += 1
            t3_samples.append(
                {
                    "lead": case["id"],
                    "domain": rec.domain,
                    "field": fname,
                    "value": field.value,
                    "source_url": field.source_url,
                    "evidence_snippet": field.evidence_snippet,
                }
            )

    return {
        "id": case["id"],
        "domain": rec.domain,
        "latency_ms": res.telemetry.latency_ms,
        "sla_met": res.telemetry.sla_met,
        "timed_out_early": res.telemetry.timed_out_early,
        "domain_reachable": rec.domain_reachable,
        "reach_unknown": rec.domain_reachable is None,
        "reach_ok": reach_ok,
        "free_ok": free_ok,
        "name_ok": name_ok,
        "grounded": grounded,
        "non_null": non_null,
        "t1_grounded": t1_grounded,
        "t1_non_null": t1_non_null,
        "t3_grounded": t3_grounded,
        "t3_non_null": t3_non_null,
        "null_fields": null_fields,
        "t3_samples": t3_samples,
        "prompt_tokens": res.telemetry.prompt_tokens,
        "completion_tokens": res.telemetry.completion_tokens,
        "cost_usd": res.telemetry.estimated_cost_usd,
        "llm_error": res.telemetry.llm_error,
    }


async def run_benchmark(
    dataset_path: Path,
    budget_ms: int = 2000,
    mode: EnrichmentMode = EnrichmentMode.FAST,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    # Clear ONLY eval_cache.db before running so cached results cannot inflate numbers
    eval_cache = Path(".cache/eval_cache.db")
    if eval_cache.exists():
        eval_cache.unlink()

    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    settings = Settings(cache_db_path=str(eval_cache))
    orch = EnrichmentOrchestrator(settings=settings)

    debug_timing = os.environ.get("GTM_DEBUG_TIMING") == "1"
    timing_rows: list[dict[str, Any]] = []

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
        if debug_timing:
            from gtm_enrichment.tiers.tier1_deterministic import run_tier1
            t1_dbg = await run_tier1(
                domain=req.domain,
                lead_email=req.email,
                timeout=budget_ms / 1000.0,
            )
            t = t1_dbg.timing or {}
            timing_rows.append({"id": case["id"], "domain": req.domain, **t})

    if debug_timing and timing_rows:
        dbg_lines = [
            "# Tier 1 Timing Breakdown (`GTM_DEBUG_TIMING=1`)",
            "",
            "| Lead | Domain | DNS (ms) | SSRF (ms) | MX (ms) | Homepage (ms) | Secondary [/about, /pricing, /careers] (ms) | Redirect Hops (ms) | Total (ms) |",
            "|---|---|---:|---:|---:|---:|---|---|---:|",
        ]
        for tr in timing_rows:
            dbg_lines.append(
                f"| {tr['id']} | {tr['domain']} | {tr.get('dns_ms', 0.0)} | "
                f"{tr.get('ssrf_ms', 0.0)} | {tr.get('mx_ms', 0.0)} | "
                f"{tr.get('homepage_ms', 0.0)} | {tr.get('secondary_ms', [])} | "
                f"{tr.get('redirect_hops_ms', [])} | {tr.get('total_ms', 0.0)} |"
            )
        dbg_path = Path(__file__).parent / "debug" / "timing_breakdown.md"
        dbg_path.parent.mkdir(parents=True, exist_ok=True)
        dbg_path.write_text("\n".join(dbg_lines) + "\n", encoding="utf-8")

    latencies = [r["latency_ms"] for r in rows]
    total_non_null = sum(r["non_null"] for r in rows)
    total_grounded = sum(r["grounded"] for r in rows)
    t1_non_null = sum(r["t1_non_null"] for r in rows)
    t1_grounded = sum(r["t1_grounded"] for r in rows)
    t3_non_null = sum(r["t3_non_null"] for r in rows)
    t3_grounded = sum(r["t3_grounded"] for r in rows)

    abstention_rates = {
        fname: round(sum(1 for r in rows if r["null_fields"][fname]) / len(rows) * 100, 1)
        for fname in _FIELD_NAMES
    }

    summary = {
        "total_cases": len(rows),
        "budget_ms": budget_ms,
        "mode": mode.value,
        "llm_provider": settings.active_llm_provider,
        "sla_pass_rate": round(sum(r["sla_met"] for r in rows) / len(rows) * 100, 1),
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
        "p99_ms": percentile(latencies, 99),
        "triage_accuracy_pct": round(
            sum(r["reach_ok"] and r["free_ok"] for r in rows) / len(rows) * 100, 1
        ),
        "timed_out_unknown_count": sum(1 for r in rows if r["reach_unknown"]),
        "timed_out_tier23_count": sum(
            1 for r in rows if r["timed_out_early"] and not r["reach_unknown"]
        ),
        "company_name_accuracy_pct": round(
            sum(r["name_ok"] for r in rows) / len(rows) * 100, 1
        ),
        "provenance_grounding_pct": round(
            (total_grounded / total_non_null * 100) if total_non_null else 100.0, 1
        ),
        "t1_grounding_pct": round(
            (t1_grounded / t1_non_null * 100) if t1_non_null else 100.0, 1
        ),
        "t3_grounding_pct": round(
            (t3_grounded / t3_non_null * 100) if t3_non_null else 0.0, 1
        )
        if t3_non_null
        else None,
        "t3_non_null_count": t3_non_null,
        "abstention_rates": abstention_rates,
        "total_prompt_tokens": sum(r["prompt_tokens"] for r in rows),
        "total_completion_tokens": sum(r["completion_tokens"] for r in rows),
        "avg_cost_usd": round(sum(r["cost_usd"] for r in rows) / len(rows), 6),
        "price_per_1m_input": _PRICE_PER_1M_INPUT,
        "price_per_1m_output": _PRICE_PER_1M_OUTPUT,
    }
    return rows, summary


def format_markdown_report(rows: list[dict[str, Any]], summary: dict[str, Any]) -> str:
    n = summary["total_cases"]
    stability_note = " *(with n < 100, p95 and p99 are unstable)*" if n < 100 else ""
    t3_line = (
        f"**{summary['t3_grounding_pct']}%** (`{summary['t3_non_null_count']}` fields)"
        if summary["t3_grounding_pct"] is not None
        else "NOT RUN (no Tier 3 extractions)"
    )
    if summary["mode"] == "deep" and summary["llm_provider"] == "deterministic_only":
        t3_line = "Tier 3: NOT RUN (no API key in environment)"

    lines = [
        f"# {'Deep' if summary['mode'] == 'deep' else 'Inbound Latency'} & Provenance Eval Report",
        "",
        f"- **Mode:** `{summary['mode']}` | **Sample Size (n):** `{n}` | **Latency SLA Budget:** `{summary['budget_ms']} ms`",
        f"- **SLA Pass Rate:** **{summary['sla_pass_rate']}%**",
        f"- **Latency:** p50 `{summary['p50_ms']} ms` | p95 `{summary['p95_ms']} ms` | p99 `{summary['p99_ms']} ms`{stability_note}",
        f"- **Triage Accuracy (Reachability + Free Email):** **{summary['triage_accuracy_pct']}%**",
        f"- **Timed out in Tier 1 (reachability unknown):** **{summary['timed_out_unknown_count']}/{n}**",
        f"- **Hit Tier 2/3 budget (partial result):** **{summary['timed_out_tier23_count']}/{n}**",
        f"- **Company Name Accuracy:** **{summary['company_name_accuracy_pct']}%**",
        f"- **Provenance Grounding (Overall):** **{summary['provenance_grounding_pct']}%** | Tier 1: **{summary['t1_grounding_pct']}%** | Tier 3: {t3_line}",
        f"- **Tokens (Total):** `{summary['total_prompt_tokens']}` in / `{summary['total_completion_tokens']}` out | **Avg Est. Cost / Record:** `${summary['avg_cost_usd']}` *(estimated at `${summary['price_per_1m_input']}`/1M in, `${summary['price_per_1m_output']}`/1M out)*",
        "",
        "## Field Abstention Rates (% null)",
        "",
        "| Field | Abstention Rate |",
        "|---|---:|",
    ]
    for fname, rate in summary["abstention_rates"].items():
        lines.append(f"| `{fname}` | {rate}% |")

    lines.extend([
        "",
        "## Per-Lead Results",
        "",
        "| Lead | Domain | Latency (ms) | SLA | Triage | Name | Grounded Fields |",
        "|---|---|---:|:---:|:---:|:---:|:---:|",
    ])
    for r in rows:
        lines.append(
            f"| {r['id']} | {r['domain']} | {r['latency_ms']} | "
            f"{'PASS' if r['sla_met'] else 'FAIL'} | "
            f"{'PASS' if (r['reach_ok'] and r['free_ok']) else 'FAIL'} | "
            f"{'PASS' if r['name_ok'] else 'FAIL'} | "
            f"{r['grounded']}/{r['non_null']} |"
        )
    return "\n".join(lines) + "\n"


def format_audit_markdown(rows: list[dict[str, Any]], seed: int = 42, sample_size: int = 20) -> str:
    all_t3 = [s for r in rows for s in r["t3_samples"]]
    lines = [
        "# Deep-Mode Tier 3 Hallucination Audit",
        "",
        f"- **Random Seed:** `{seed}` | **Total Non-Null Tier 3 Extractions:** `{len(all_t3)}`",
        "- Instructions: Mark each sampled row as `supported` or `not supported` after checking `source_url`.",
        "",
    ]
    if not all_t3:
        lines.append("No non-null Tier 3 extractions were produced in this run.")
        return "\n".join(lines) + "\n"

    rng = random.Random(seed)
    sampled = rng.sample(all_t3, min(sample_size, len(all_t3)))
    lines.extend([
        "| # | Lead | Field | Value | Source URL | Evidence Snippet | Human Review (supported / not supported) |",
        "|---:|---|---|---|---|---|---|",
    ])
    for idx, item in enumerate(sampled, start=1):
        ev = str(item["evidence_snippet"]).replace("|", "\\|").replace("\n", " ")
        val = str(item["value"]).replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {idx} | {item['lead']} | `{item['field']}` | {val} | {item['source_url']} | {ev} | |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run GTM Data Enrichment Agent evals.")
    parser.add_argument("--mode", choices=["fast", "deep"], default="fast")
    parser.add_argument("--dataset", type=str, default=None)
    parser.add_argument("--budget-ms", type=int, default=None)
    args = parser.parse_args()

    mode = EnrichmentMode(args.mode)
    base_dir = Path(__file__).parent
    if args.dataset:
        dataset = Path(args.dataset)
    else:
        dataset = base_dir / (
            "golden_dataset_deep.json" if mode == EnrichmentMode.DEEP else "golden_dataset.json"
        )
    budget_ms = args.budget_ms or (15000 if mode == EnrichmentMode.DEEP else 2000)

    rows, summary = asyncio.run(run_benchmark(dataset, budget_ms=budget_ms, mode=mode))
    report = format_markdown_report(rows, summary)

    out_name = "deep_report.md" if mode == EnrichmentMode.DEEP else "latest_report.md"
    (base_dir / out_name).write_text(report, encoding="utf-8")

    if mode == EnrichmentMode.DEEP:
        audit = format_audit_markdown(rows)
        (base_dir / "deep_audit.md").write_text(audit, encoding="utf-8")

    print(report)


if __name__ == "__main__":
    main()
