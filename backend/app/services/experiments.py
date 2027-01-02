import csv
import io
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from statistics import pstdev
from time import perf_counter
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.core.config import Settings
from app.db.database import Database
from app.domain.models import ResearchTask
from app.graph.builder import compile_research_graph
from app.graph.sales_agents import (
    SalesEvidenceAgentSuite,
    SalesModelBackedAgentSuite,
    format_metric_value,
)
from app.graph.state import ResearchState, create_initial_state
from app.services.model_client import ChatModelClient
from app.services.report_quality import report_quality_metrics
from app.services.sales_analysis import SalesAnalysisService

VARIANTS = ("single_agent", "langgraph")
REQUIRED_SECTIONS = (
    "数据口径与来源",
    "当月销量概况",
    "同比环比及变化趋势",
    "国内销量与出口",
    "政策与产业环境",
    "解释与局限",
    "参考来源",
)


class StaticEvidenceRetriever:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items

    def search(self, source_ids: list[str], query: str, *, limit: int = 3):
        selected = [item for item in self.items if item["source_id"] in source_ids]
        return [{**item, "score": 1.0} for item in selected[: max(0, limit)]]


class ExperimentRunner:
    def __init__(self, settings: Settings, model_client: ChatModelClient | None = None) -> None:
        self.settings = settings
        self.model_client = model_client

    def run(self, config: dict[str, Any], output_dir: Path, base_dir: Path) -> dict[str, Any]:
        self._validate_config(config)
        config = {
            **config,
            "model": {
                "provider": self.settings.model_provider,
                "name": self.settings.model_name,
                "temperature": self.settings.model_temperature,
                "max_tokens": self.settings.model_max_tokens,
                "section_max_tokens": self.settings.model_section_max_tokens,
                "editor_max_tokens": self.settings.model_editor_max_tokens,
                "max_attempts": self.settings.model_max_attempts,
            },
        }
        evidence = self._load_evidence(base_dir / config["evidence_path"])
        sales_csv = (base_dir / config["sales_csv_path"]).read_text(encoding="utf-8-sig")
        topic_metrics = self._load_topic_metrics(base_dir / config.get("topic_metrics_path", ""))
        runs = []
        for report_month in config["report_months"]:
            for repetition in range(
                int(config.get("repetition_start", 1)), config["repetitions"] + 1
            ):
                for variant in VARIANTS:
                    runs.append(
                        self._run_one(
                            config=config,
                            report_month=report_month,
                            repetition=repetition,
                            variant=variant,
                            sales_csv=sales_csv,
                            evidence=evidence,
                            topic_metrics=topic_metrics,
                        )
                    )
        summary = self._summarize(config, runs)
        _write_outputs(config, summary, runs, output_dir, sales_csv, evidence)
        return summary

    def _run_one(
        self,
        *,
        config: dict[str, Any],
        report_month: str,
        repetition: int,
        variant: str,
        sales_csv: str,
        evidence: list[dict[str, Any]],
        topic_metrics: list[dict[str, Any]],
    ) -> dict[str, Any]:
        started = perf_counter()
        record = {
            "variant": variant,
            "report_month": report_month,
            "repetition": repetition,
            "success": False,
            "error_type": None,
            "report_markdown": "",
            "citation_review": {},
            "ai_review": {},
            "revision_count": 0,
            "model_usages": [],
            "sales_metrics": [],
            "sales_trend": [],
            "sales_batch_id": None,
        }
        database = None
        try:
            database, agents, state = self._prepare(
                config, report_month, sales_csv, evidence, topic_metrics
            )
            if variant == "single_agent":
                result = self._run_single(agents, state)
            else:
                result = self._run_langgraph(agents, state)
            record.update(result)
            record["success"] = True
            record["sales_batch_id"] = state["sales_batch_id"]
            record["sales_metrics"] = state["sales_metrics"]
            record["sales_trend"] = state["sales_trend"]
            record["topic_metrics"] = state.get("topic_metrics", [])
        except Exception as exc:
            record["error_type"] = type(exc).__name__
        finally:
            if database is not None:
                database.dispose()
        record["latency_ms"] = max(0, round((perf_counter() - started) * 1000))
        return record

    def _prepare(
        self,
        config: dict[str, Any],
        report_month: str,
        sales_csv: str,
        evidence: list[dict[str, Any]],
        topic_metrics: list[dict[str, Any]],
    ):
        evidence = self._items_through_month(evidence, report_month, "published_at")
        topic_metrics = self._items_through_month(
            topic_metrics,
            report_month,
            "month",
        )
        database = Database("sqlite://")
        database.create_schema()
        task_id = str(uuid4())
        statistical_object = config["statistical_object"]
        statistical_caliber = config["statistical_caliber"]
        with database.session() as session:
            session.add(
                ResearchTask(
                    id=task_id,
                    topic=f"{report_month} {statistical_object}销量分析",
                    report_month=report_month,
                    statistical_object=statistical_object,
                    statistical_caliber=statistical_caliber,
                )
            )
            session.commit()
            batch, records, metrics = SalesAnalysisService(session, self.settings).import_csv(
                task_id=task_id,
                filename="experiment.csv",
                content_type="text/csv",
                stream=io.BytesIO(self._filter_sales_csv(sales_csv, report_month)),
                collection={"topic_metrics": topic_metrics},
            )
            if batch.status != "ready":
                raise ValueError("Experiment sales batch failed validation")
        metric_items, trend = SalesAnalysisService.workflow_payload(records, metrics)
        state = create_initial_state(
            task_id=task_id,
            topic=f"{report_month} {statistical_object}销量分析",
            report_month=report_month,
            statistical_object=statistical_object,
            statistical_caliber=statistical_caliber,
            source_ids=list(dict.fromkeys(item["source_id"] for item in evidence)),
            sales_batch_id=batch.id,
            max_revisions=config.get("max_revisions", 1),
        )
        state["sales_metrics"] = metric_items
        state["sales_trend"] = trend
        state["topic_metrics"] = (batch.collection_metadata or {}).get("topic_metrics", [])
        retriever = StaticEvidenceRetriever(evidence)
        if self.model_client is None:
            agents = SalesEvidenceAgentSuite(retriever, database.session_factory)
        else:
            agents = SalesModelBackedAgentSuite(
                retriever,
                database.session_factory,
                self.model_client,
                section_max_tokens=self.settings.model_section_max_tokens,
                editor_max_tokens=self.settings.model_editor_max_tokens,
                review_with_model=config.get("model_review", True),
            )
        return database, agents, state

    @staticmethod
    def _update_research(state: ResearchState, result) -> None:
        if isinstance(result, dict):
            for key, value in result.items():
                state[key] = value
        else:
            state["evidence_items"] = result

    def _run_single(self, agents, state: ResearchState) -> dict[str, Any]:
        state["outline"] = agents.plan(state)
        self._update_research(state, agents.research(state))
        writer = getattr(agents, "write_single_pass", agents.write)
        result = writer(state)
        content, usage = self._content_and_usage(result)
        state["draft_markdown"] = content
        return {
            "report_markdown": content,
            "citation_review": agents.verify(state),
            "ai_review": {},
            "revision_count": 0,
            "model_usages": [usage] if usage else [],
        }

    def _run_langgraph(self, agents, state: ResearchState) -> dict[str, Any]:
        graph = compile_research_graph(agents, checkpointer=InMemorySaver())
        config = {"configurable": {"thread_id": state["task_id"], "recursion_limit": 100}}
        graph.invoke(state, config)
        snapshot = graph.get_state(config)
        if "human_review" in snapshot.next:
            final = graph.invoke(Command(resume={"action": "approve"}), config)
        else:
            final = snapshot.values
        if final.get("status") != "completed":
            raise RuntimeError("Experiment workflow did not complete")
        return {
            "report_markdown": final["final_report"],
            "citation_review": final.get("citation_review", {}),
            "ai_review": final.get("ai_review", {}),
            "revision_count": final.get("revision_count", 0),
            "model_usages": final.get("metrics", {}).get("model_usages", []),
        }

    @staticmethod
    def _content_and_usage(result) -> tuple[str, dict[str, Any] | None]:
        if isinstance(result, str):
            return result, None
        content = str(result.get("content", "")).strip()
        if not content:
            raise ValueError("Experiment writer returned empty content")
        usage = result.get("usage")
        return content, usage if isinstance(usage, dict) else None

    @staticmethod
    def _load_topic_metrics(path: Path) -> list[dict[str, Any]]:
        if not path.is_file():
            return []
        items = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            raise ValueError("Experiment topic metrics must be an array")
        required = {"topic", "label", "month", "value", "unit", "source_url", "published_at"}
        for item in items:
            if not isinstance(item, dict) or not required <= item.keys():
                raise ValueError("Experiment topic metric is missing required fields")
        return items

    @staticmethod
    def _items_through_month(
        items: list[dict[str, Any]], report_month: str, field: str
    ) -> list[dict[str, Any]]:
        return [
            item for item in items if not item.get(field) or str(item[field])[:7] <= report_month
        ]

    @staticmethod
    def _filter_sales_csv(text: str, report_month: str) -> bytes:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValueError("Experiment sales CSV is missing headers")
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=reader.fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in reader:
            if row["month"] <= report_month:
                writer.writerow(row)
        return output.getvalue().encode("utf-8")

    @staticmethod
    def _load_evidence(path: Path) -> list[dict[str, Any]]:
        items = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            raise ValueError("Experiment evidence must be an array")
        required = {"source_id", "chunk_id", "source_title", "quote"}
        for item in items:
            if not isinstance(item, dict) or not required <= item.keys():
                raise ValueError("Experiment evidence item is missing required fields")
        return items

    @staticmethod
    def _validate_config(config: dict[str, Any]) -> None:
        required = {
            "name",
            "mode",
            "report_months",
            "repetitions",
            "statistical_object",
            "statistical_caliber",
            "sales_csv_path",
            "evidence_path",
        }
        if not required <= config.keys():
            raise ValueError("Experiment config is missing required fields")
        if config["mode"] not in {"offline", "openai_compatible"}:
            raise ValueError("Experiment mode must be offline or openai_compatible")
        if not config["report_months"]:
            raise ValueError("Experiment requires at least one report month")
        if not 1 <= int(config["repetitions"]) <= 20:
            raise ValueError("Experiment repetitions must be between 1 and 20")
        if not 1 <= int(config.get("repetition_start", 1)) <= int(config["repetitions"]):
            raise ValueError("Experiment repetition_start must be within repetitions")

    def _summarize(self, config: dict[str, Any], runs: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "name": config["name"],
            "mode": config["mode"],
            "report_months": config["report_months"],
            "repetitions": config["repetitions"],
            "repetition_start": int(config.get("repetition_start", 1)),
            "generated_at": datetime.now(UTC).isoformat(),
            "variants": {
                variant: self._summarize_variant([run for run in runs if run["variant"] == variant])
                for variant in VARIANTS
            },
            "manual_evaluation": {
                "evidence_support_rate": None,
                "human_edit_rate": None,
                "note": "证据支持程度和人工修改量需要独立人工评分，不能由引用编号自动推断。",
            },
        }

    @staticmethod
    def _summarize_variant(runs: list[dict[str, Any]]) -> dict[str, Any]:
        successful = [run for run in runs if run["success"]]
        quality = [report_quality_metrics(run["report_markdown"]) for run in successful]
        usages = [usage for run in runs for usage in run["model_usages"]]
        return {
            "run_count": len(runs),
            "success_count": len(successful),
            "success_rate": _ratio(len(successful), len(runs)),
            "numeric_consistency_rate": _mean([_numeric_consistency(run) for run in successful]),
            "section_completeness_rate": _mean([_section_completeness(run) for run in successful]),
            "citation_reference_rate": _mean(
                [float(run["citation_review"].get("citation_coverage", 0.0)) for run in successful]
            ),
            "topic_reference_rate": _mean(
                [
                    float(run["citation_review"].get("topic_citation_coverage", 1.0))
                    for run in successful
                ]
            ),
            "average_revision_count": _mean([run["revision_count"] for run in successful]),
            "model_calls": len(usages),
            "validation_pass_rate": _mean(
                run["citation_review"].get("passed", False) for run in successful
            ),
            "ai_review_pass_rate": _mean(
                run["ai_review"].get("decision") == "pass" for run in successful
            ),
            "average_report_characters": _mean(
                item["non_whitespace_characters"] for item in quality
            ),
            "core_summary_rate": _mean(item["core_summary_present"] for item in quality),
            "analysis_dimension_coverage_rate": _mean(
                item["analysis_dimension_coverage"] for item in quality
            ),
            "exact_duplicate_paragraph_rate": _mean(
                item["exact_duplicate_paragraph_rate"] for item in quality
            ),
            "prompt_tokens": sum(int(usage.get("prompt_tokens", 0)) for usage in usages),
            "completion_tokens": sum(int(usage.get("completion_tokens", 0)) for usage in usages),
            "average_latency_ms": _mean([run["latency_ms"] for run in successful]),
            "monthly_character_variation": _monthly_variation(
                successful,
                lambda run: report_quality_metrics(run["report_markdown"])[
                    "non_whitespace_characters"
                ],
            ),
            "monthly_latency_variation": _monthly_variation(
                successful, lambda run: run["latency_ms"]
            ),
            "estimated_cost": str(
                sum(
                    (Decimal(str(usage.get("estimated_cost", "0"))) for usage in usages), Decimal(0)
                )
            ),
            "error_types": sorted({run["error_type"] for run in runs if run["error_type"]}),
        }


def _monthly_variation(runs: list[dict[str, Any]], value) -> float:
    by_month: dict[str, list[float]] = {}
    for run in runs:
        by_month.setdefault(run["report_month"], []).append(float(value(run)))
    variations = []
    for values in by_month.values():
        if len(values) < 2:
            continue
        average = sum(values) / len(values)
        if average:
            variations.append(pstdev(values) / average)
    return _mean(variations)


def _numeric_consistency(run: dict[str, Any]) -> float:
    metrics = run["sales_metrics"]
    if not metrics:
        return 0.0
    correct = 0
    for metric in metrics:
        marker = f"[M:{metric['metric_type']}]"
        if marker not in run["report_markdown"]:
            continue
        if metric["status"] == "calculated":
            expected = format_metric_value(metric)
            correct += int(expected in run["report_markdown"])
        else:
            correct += int(metric["reason"] in run["report_markdown"])
    return correct / len(metrics)


def _section_completeness(run: dict[str, Any]) -> float:
    found = sum(f"## {section}" in run["report_markdown"] for section in REQUIRED_SECTIONS)
    return found / len(REQUIRED_SECTIONS)


def _mean(values) -> float:
    values = list(values)
    return round(sum(values) / len(values), 4) if values else 0.0


def _ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def _write_outputs(
    config: dict[str, Any],
    summary: dict[str, Any],
    runs: list[dict[str, Any]],
    output_dir: Path,
    sales_csv: str,
    evidence: list[dict[str, Any]],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=False)
    (output_dir / "sales_snapshot.csv").write_text(sales_csv, encoding="utf-8")
    (output_dir / "evidence_snapshot.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "config.resolved.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (output_dir / "runs.jsonl").open("x", encoding="utf-8") as handle:
        for run in runs:
            handle.write(json.dumps(run, ensure_ascii=False) + "\n")
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    fields = [
        "monthly_character_variation",
        "monthly_latency_variation",
        "validation_pass_rate",
        "ai_review_pass_rate",
        "average_report_characters",
        "core_summary_rate",
        "analysis_dimension_coverage_rate",
        "exact_duplicate_paragraph_rate",
        "variant",
        "run_count",
        "success_count",
        "success_rate",
        "numeric_consistency_rate",
        "section_completeness_rate",
        "citation_reference_rate",
        "topic_reference_rate",
        "average_revision_count",
        "model_calls",
        "prompt_tokens",
        "completion_tokens",
        "average_latency_ms",
        "estimated_cost",
        "error_types",
    ]
    with (output_dir / "summary.csv").open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for variant, values in summary["variants"].items():
            writer.writerow({"variant": variant, **values})
    lines = [
        f"# {config['name']} 实验说明",
        "",
        f"- 模式：{config['mode']}",
        f"- 月份：{', '.join(config['report_months'])}",
        f"- 每种方案每月重复：{config['repetitions']} 次",
        "- 两组共用同一 CSV 快照、指标计算服务和文本证据。",
        "- `single_agent` 执行规划、检索和撰写；`langgraph` 额外执行检查、审查和审核恢复。",
        "",
        "## 自动指标口径",
        "",
        "- 数字一致率：指标标识、已计算数值或不可计算原因与指标快照一致的比例。",
        "- 章节完整率：七个固定二级标题的完成比例。",
        "- 引用编号覆盖率：报告引用的文本证据占已检索证据的比例，不等于原文支持程度。",
        "- 指标：运行与用量、非空白字符数、核心摘要、分析维度覆盖率和精确重复段落率。",
        "",
        "## 汇总",
        "",
        "| 方案 | 完成率 | 核验通过率 | AI审查通过率 | 数字一致率 | "
        "章节完整率 | 文本引用 | 主题引用 | 模型调用 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for variant, values in summary["variants"].items():
        success = f"{values['success_rate']:.2%}"
        numeric = f"{values['numeric_consistency_rate']:.2%}"
        sections = f"{values['section_completeness_rate']:.2%}"
        citations = f"{values['citation_reference_rate']:.2%}"
        validation = f"{values['validation_pass_rate']:.2%}"
        ai_review = f"{values['ai_review_pass_rate']:.2%}"
        topics = f"{values['topic_reference_rate']:.2%}"
        lines.append(
            f"| {variant} | {success} | {validation} | {ai_review} | {numeric} | {sections} "
            f"| {citations} | {topics} | {values['model_calls']} |"
        )
    lines.extend(
        [
            "",
            "## 限制",
            "",
            "证据支持程度与人工修改量需要独立人工评分。离线模式仅验证实验管线，",
            "不能据此得出模型效果、效率或质量提升结论。真实模型实验需记录模型、参数、",
            "网络失败和费用；原始报告与每次运行见 `runs.jsonl`。",
        ]
    )
    (output_dir / "evaluation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def experiment_slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", value).strip("-").lower()
    return slug or "experiment"
