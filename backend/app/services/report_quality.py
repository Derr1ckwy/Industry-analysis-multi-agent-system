import re
from collections import Counter
from typing import Any


def report_quality_metrics(markdown: str) -> dict[str, Any]:
    dimensions = {
        "核心摘要": "## 核心摘要" in markdown,
        "指标比较": all(marker in markdown for marker in ("[M:mom]", "[M:yoy]", "[M:ytd]")),
        "历史趋势": len(set(re.findall(r"\b20\d{2}-\d{2}\b", markdown))) >= 4,
        "国内与出口": "## 国内销量与出口" in markdown,
        "政策环境": "## 政策与产业环境" in markdown,
        "证据溯源": "## 参考来源" in markdown and bool(re.search(r"\[\d+\]", markdown)),
        "局限与观察": any(
            keyword in markdown for keyword in ("不可计算", "数据缺口", "证据不足", "统计口径限制")
        )
        and "观察" in markdown,
    }
    paragraphs = [
        " ".join(line.strip() for line in block.splitlines()).strip()
        for block in re.split(r"\n\s*\n", markdown)
    ]
    eligible = [
        paragraph
        for paragraph in paragraphs
        if len(paragraph) >= 40 and not paragraph.startswith(("#", "|", "-", ">", "["))
    ]
    counts = Counter(eligible)
    duplicate_count = sum(count - 1 for count in counts.values() if count > 1)
    return {
        "non_whitespace_characters": len(re.sub(r"\s+", "", markdown)),
        "core_summary_present": dimensions["核心摘要"],
        "analysis_dimension_coverage": round(sum(dimensions.values()) / len(dimensions), 4),
        "analysis_dimensions": dimensions,
        "exact_duplicate_paragraph_rate": round(duplicate_count / len(eligible), 4)
        if eligible
        else 0.0,
    }
