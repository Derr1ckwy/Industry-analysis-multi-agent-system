import csv

import pytest

from app.services.human_evaluation import (
    attach_manual_evaluation,
    export_evaluation_workbook,
    summarize_evaluation_workbook,
)


def sample_run() -> dict:
    sections = [
        "数据口径与来源",
        "当月销量概况",
        "同比环比及变化趋势",
        "国内销量与出口",
        "政策与产业环境",
        "解释与局限",
        "参考来源",
    ]
    markdown = "# 月销量\n\n" + "\n\n".join(
        f"## {title}\n\n100辆 [M:monthly] [1]" for title in sections
    )
    return {
        "variant": "single_agent",
        "report_month": "2026-03",
        "repetition": 1,
        "report_markdown": markdown,
        "citation_review": {
            "citation_coverage": 1.0,
            "topic_citation_coverage": 1.0,
            "passed": True,
        },
        "ai_review": {},
        "model_usages": [{"node": "analyst"}],
        "latency_ms": 100,
        "sales_metrics": [
            {
                "metric_type": "monthly",
                "value": 100,
                "unit": "辆",
                "status": "calculated",
                "reason": "",
            }
        ],
    }


def test_manual_evaluation_export_and_summary(tmp_path) -> None:
    output = tmp_path / "evaluation"
    workbook = export_evaluation_workbook([sample_run()], output)
    with workbook.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["supported_claims"] == ""
    assert (output / rows[0]["report_path"]).is_file()

    rows[0].update(
        {
            "evaluator": "test-reviewer",
            "evaluation_date": "2027-01-02",
            "supported_claims": "4",
            "total_claims": "5",
            "numeric_error_count": "1",
            "unsupported_claim_count": "1",
            "edited_character_count": "25",
            "evaluation_notes": "一项解释缺少证据",
        }
    )
    with workbook.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    manual = summarize_evaluation_workbook(workbook)
    variant = manual["variants"]["single_agent"]

    assert manual["evaluated_run_count"] == 1
    assert variant["evidence_support_rate"] == 0.8
    assert variant["human_edit_rate"] == round(25 / int(rows[0]["report_characters"]), 4)
    assert variant["numeric_error_count"] == 1
    updated = attach_manual_evaluation({"variants": {}}, manual)
    assert updated["manual_evaluation"] == manual


def test_manual_evaluation_rejects_invalid_claim_counts(tmp_path) -> None:
    workbook = export_evaluation_workbook([sample_run()], tmp_path / "evaluation")
    with workbook.open(encoding="utf-8-sig", newline="") as handle:
        row = list(csv.DictReader(handle))[0]
    row.update(
        {
            "evaluator": "test-reviewer",
            "supported_claims": "6",
            "total_claims": "5",
            "edited_character_count": "0",
        }
    )
    with workbook.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=row.keys())
        writer.writeheader()
        writer.writerow(row)

    with pytest.raises(ValueError, match="Invalid claim counts"):
        summarize_evaluation_workbook(workbook)
