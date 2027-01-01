"""Create a synthetic multipage DOCX for export layout QA, without a database."""

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.report_document import ReportDocument, render_docx  # noqa: E402


def main() -> None:
    target = Path(__file__).resolve().parents[1] / "outputs" / "export-qa" / "sample.docx"
    rows = "\n".join(
        f"| {2020 + index} | 样本{index + 1} | "
        "仅用于排版检验，不代表真实市场数据，需核对原始资料。 |"
        for index in range(16)
    )
    content = (
        "# 2025年3月中国新能源汽车销量分析报告——"
        "数据口径、同比环比、年内累计及证据可追溯性综合排版验收样本\n\n"
        "## 研究范围与主要观察\n\n"
        "本报告使用合成样本检验报告导出的中文排版、版本标识和引用定位。"
        "报告正文应与保存版本一致，引用来源随版本保存。样本只能支持流程演示 [1]。\n\n"
        "### 数据解释与使用范围\n\n"
        "1. 明确数据对应的时间范围。\n2. 检查研究结论的证据。\n"
        "   - 记录来源页码与分块编号。\n   - 区分事实与推测。\n\n"
        "> 合成数据不能用于实际投资或经营决策。\n\n"
        "## 样本记录\n\n| 年份 | 样本 | 解释 |\n| --- | --- | --- |\n"
        + rows
        + "\n\n## 分析方法\n\n"
        "对资料分块进行检索，再依据证据编写正文。**引用编号**保留在结论之后。"
        "网页链接作为可读文本保留，例如 [样本来源](https://example.com/research)。\n\n"
        "```text\n资料解析 → 证据检索 → 正文生成 → 引用核验 → 人工审核\n```\n\n"
        "![演示图片](https://example.com/not-fetched.png)\n\n"
        "## 研究局限\n\n"
        + (
            "样本规模有限，结论需要进一步核验。应先补充资料，再评估其时间范围和适用场景 [1]。\n\n"
            * 6
        )
    )
    now = datetime.now(UTC)
    report = ReportDocument(
        topic="新能源汽车行业研究",
        version=3,
        status="draft",
        report_id="synthetic-qa-version-3",
        created_at=now,
        exported_at=now,
        content_md=content,
        evidence=[
            {
                "citation_id": 1,
                "source_title": "行业演示资料",
                "source_id": "synthetic-source-1",
                "chunk_id": "synthetic-chunk-1",
                "ordinal": 0,
                "page_no": 2,
                "quote": "合成样本用于验证引用与排版，不代表真实行业统计。",
                "url": "https://example.com/research/monthly-sales/2025-03/statistical-caliber-and-source-tracking",
            }
        ],
        sales_metrics=[
            {
                "metric_type": "monthly",
                "period": "2025-03",
                "value": 120000,
                "unit": "辆",
                "base_period": None,
                "base_value": None,
                "reason": "",
            },
            {
                "metric_type": "mom",
                "period": "2025-03",
                "value": 50,
                "unit": "%",
                "base_period": "2025-02",
                "base_value": 80000,
                "reason": "",
            },
            {
                "metric_type": "yoy",
                "period": "2025-03",
                "value": 20,
                "unit": "%",
                "base_period": "2024-03",
                "base_value": 100000,
                "reason": "",
            },
            {
                "metric_type": "ytd",
                "period": "2025-03",
                "value": 290000,
                "unit": "辆",
                "base_period": "2025-01",
                "base_value": None,
                "reason": "",
            },
        ],
        sales_trend=[
            {
                "month": f"2025-{index:02d}",
                "sales_volume": 70000 + index * 10000,
                "source_url": f"https://example.com/nev/2025-{index:02d}",
                "published_at": "2025-04-10",
            }
            for index in range(1, 4)
        ],
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(render_docx(report))
    print(target)


if __name__ == "__main__":
    main()
