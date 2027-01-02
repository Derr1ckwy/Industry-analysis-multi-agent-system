import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

MANUAL_FIELDS = [
    "evaluator",
    "evaluation_date",
    "supported_claims",
    "total_claims",
    "numeric_error_count",
    "unsupported_claim_count",
    "edited_character_count",
    "evaluation_notes",
]
AUTOMATIC_FIELDS = [
    "run_id",
    "variant",
    "report_month",
    "repetition",
    "report_path",
    "report_characters",
    "numeric_consistency_rate",
    "section_completeness_rate",
    "citation_reference_rate",
    "topic_reference_rate",
    "validation_passed",
    "ai_review_decision",
    "model_calls",
    "latency_ms",
]
FIELDNAMES = [*AUTOMATIC_FIELDS, *MANUAL_FIELDS]


def export_evaluation_workbook(runs: list[dict[str, Any]], output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=False)
    reports_dir = output_dir / "reports"
    reports_dir.mkdir()
    rows = []
    for index, run in enumerate(runs, start=1):
        filename = f"{index:02d}-{run['variant']}-{run['report_month']}-r{run['repetition']}.md"
        (reports_dir / filename).write_text(run["report_markdown"], encoding="utf-8")
        quality = _run_quality(run)
        rows.append(
            {
                "run_id": f"{run['variant']}-{run['report_month']}-r{run['repetition']}",
                "variant": run["variant"],
                "report_month": run["report_month"],
                "repetition": run["repetition"],
                "report_path": f"reports/{filename}",
                "report_characters": quality["non_whitespace_characters"],
                "numeric_consistency_rate": _numeric_consistency(run),
                "section_completeness_rate": _section_completeness(run),
                "citation_reference_rate": run["citation_review"].get("citation_coverage", 0.0),
                "topic_reference_rate": run["citation_review"].get("topic_citation_coverage", 1.0),
                "validation_passed": run["citation_review"].get("passed", False),
                "ai_review_decision": run["ai_review"].get("decision", ""),
                "model_calls": len(run["model_usages"]),
                "latency_ms": run["latency_ms"],
                **{field: "" for field in MANUAL_FIELDS},
            }
        )
    path = output_dir / "human_evaluation.csv"
    with path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)
    return path


def summarize_evaluation_workbook(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if not row["evaluator"].strip():
            continue
        total_claims = _nonnegative_int(row, "total_claims")
        supported = _nonnegative_int(row, "supported_claims")
        if total_claims <= 0 or supported > total_claims:
            raise ValueError(f"Invalid claim counts for {row['run_id']}")
        edited = _nonnegative_int(row, "edited_character_count")
        report_characters = int(row["report_characters"])
        if report_characters <= 0:
            raise ValueError(f"Invalid report length for {row['run_id']}")
        grouped[row["variant"]].append(
            {
                "run_id": row["run_id"],
                "evaluator": row["evaluator"].strip(),
                "evaluation_date": row["evaluation_date"].strip(),
                "supported_claims": supported,
                "total_claims": total_claims,
                "numeric_error_count": _nonnegative_int(row, "numeric_error_count"),
                "unsupported_claim_count": _nonnegative_int(row, "unsupported_claim_count"),
                "edited_character_count": edited,
                "report_characters": report_characters,
                "evidence_support_rate": supported / total_claims,
                "human_edit_rate": edited / report_characters,
                "evaluation_notes": row["evaluation_notes"].strip(),
            }
        )
    variants = {}
    for variant in sorted({row["variant"] for row in rows}):
        evaluated = grouped[variant]
        variants[variant] = {
            "run_count": sum(row["variant"] == variant for row in rows),
            "evaluated_run_count": len(evaluated),
            "evidence_support_rate": _mean(item["evidence_support_rate"] for item in evaluated),
            "human_edit_rate": _mean(item["human_edit_rate"] for item in evaluated),
            "numeric_error_count": sum(item["numeric_error_count"] for item in evaluated),
            "unsupported_claim_count": sum(item["unsupported_claim_count"] for item in evaluated),
            "supported_claims": sum(item["supported_claims"] for item in evaluated),
            "total_claims": sum(item["total_claims"] for item in evaluated),
            "edited_character_count": sum(item["edited_character_count"] for item in evaluated),
            "evaluators": sorted({item["evaluator"] for item in evaluated}),
            "items": evaluated,
        }
    return {
        "evaluated_run_count": sum(item["evaluated_run_count"] for item in variants.values()),
        "run_count": len(rows),
        "variants": variants,
        "note": "仅汇总已填写评价人的记录；未评分报告不参与人工指标均值。",
    }


def attach_manual_evaluation(summary: dict[str, Any], manual: dict[str, Any]) -> dict[str, Any]:
    result = json.loads(json.dumps(summary))
    result["manual_evaluation"] = manual
    return result


def _nonnegative_int(row: dict[str, str], field: str) -> int:
    value = row[field].strip()
    if not value:
        raise ValueError(f"Missing {field} for {row['run_id']}")
    number = int(value)
    if number < 0:
        raise ValueError(f"Negative {field} for {row['run_id']}")
    return number


def _run_quality(run: dict[str, Any]) -> dict[str, int]:
    from app.services.report_quality import report_quality_metrics

    return report_quality_metrics(run["report_markdown"])


def _numeric_consistency(run: dict[str, Any]) -> float:
    from app.graph.sales_agents import format_metric_value

    metrics = run["sales_metrics"]
    if not metrics:
        return 0.0
    correct = 0
    for metric in metrics:
        marker = f"[M:{metric['metric_type']}]"
        if marker not in run["report_markdown"]:
            continue
        expected = (
            metric["reason"] if metric["status"] != "calculated" else format_metric_value(metric)
        )
        correct += int(expected in run["report_markdown"])
    return correct / len(metrics)


def _section_completeness(run: dict[str, Any]) -> float:
    from app.services.experiments import REQUIRED_SECTIONS

    found = sum(f"## {section}" in run["report_markdown"] for section in REQUIRED_SECTIONS)
    return found / len(REQUIRED_SECTIONS)


def _mean(values) -> float:
    values = list(values)
    return round(sum(values) / len(values), 4) if values else 0.0
