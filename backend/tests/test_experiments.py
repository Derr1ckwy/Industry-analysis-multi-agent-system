import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.services.experiments import ExperimentRunner, _monthly_variation
from app.services.model_client import ModelResult

EXPERIMENT_DIR = Path(__file__).resolve().parents[2] / "experiments"


def experiment_config() -> dict:
    return json.loads((EXPERIMENT_DIR / "config.example.json").read_text(encoding="utf-8"))


def settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "_env_file": None,
        "database_url": f"sqlite:///{(tmp_path / 'settings.db').as_posix()}",
        "storage_dir": tmp_path / "storage",
        "workflow_checkpoint_path": tmp_path / "checkpoint.sqlite",
    }
    values.update(overrides)
    return Settings(**values)


def test_offline_experiment_exports_reproducible_runs_and_summaries(tmp_path: Path) -> None:
    config = experiment_config()
    config["report_months"] = ["2024-03", "2025-03"]
    config["repetitions"] = 2
    output = tmp_path / "results"
    runner = ExperimentRunner(settings(tmp_path))

    summary = runner.run(config, output, EXPERIMENT_DIR)
    runs = [
        json.loads(line)
        for line in (output / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    ]

    assert len(runs) == 8
    assert all(run["success"] for run in runs)
    single = summary["variants"]["single_agent"]
    workflow = summary["variants"]["langgraph"]
    for variant in [single, workflow]:
        assert variant["run_count"] == 4
        assert variant["success_rate"] == 1.0
        assert variant["numeric_consistency_rate"] == 1.0
        assert variant["section_completeness_rate"] == 1.0
        assert variant["citation_reference_rate"] == 1.0
        assert variant["model_calls"] == 0
    single_reports = [
        run["report_markdown"].replace(run["sales_batch_id"], "<batch>")
        for run in runs
        if run["variant"] == "single_agent"
    ]
    graph_reports = [
        run["report_markdown"].replace(run["sales_batch_id"], "<batch>")
        for run in runs
        if run["variant"] == "langgraph"
    ]
    assert single_reports == graph_reports
    assert summary["manual_evaluation"]["evidence_support_rate"] is None
    assert summary["manual_evaluation"]["human_edit_rate"] is None
    for filename in [
        "config.resolved.json",
        "sales_snapshot.csv",
        "evidence_snapshot.json",
        "runs.jsonl",
        "summary.json",
        "summary.csv",
        "evaluation.md",
    ]:
        assert (output / filename).exists()
    assert "不能据此得出模型效果" in (output / "evaluation.md").read_text(encoding="utf-8")
    resolved = json.loads((output / "config.resolved.json").read_text(encoding="utf-8"))
    assert resolved["model"]["provider"] == "offline"
    assert "api_key" not in resolved["model"]


def test_experiment_refuses_to_overwrite_existing_results(tmp_path: Path) -> None:
    config = experiment_config()
    config["report_months"] = ["2025-03"]
    config["repetitions"] = 1
    output = tmp_path / "results"
    runner = ExperimentRunner(settings(tmp_path))
    runner.run(config, output, EXPERIMENT_DIR)

    with pytest.raises(FileExistsError):
        runner.run(config, output, EXPERIMENT_DIR)


class FakeModelClient:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, request) -> ModelResult:
        self.calls += 1
        if request.json_mode:
            content = json.dumps(
                {
                    "decision": "pass",
                    "comments": "审查通过",
                    "scores": {"structure": 1, "explanation": 1},
                    "issues": [],
                }
            )
        elif "总编辑" in request.system_prompt:
            content = (
                "# 2025-03 中国新能源汽车销量分析报告\n\n"
                "## 核心摘要\n\n当月销量与趋势均有程序指标支持。\n\n"
                "## 数据口径与来源\n\n统一为辆。\n\n"
                "## 当月销量概况\n\n120,000辆 [M:monthly]。\n\n"
                "## 同比环比及变化趋势\n\n50% [M:mom]；20% [M:yoy]；"
                "290,000辆 [M:ytd]。\n\n"
                "## 国内销量与出口\n\n总销量不拆分。\n\n"
                "## 政策与产业环境\n\n无政策归因。\n\n"
                "## 解释与局限\n\n仅作流程演示 [1] [2]。\n\n"
                "## 参考来源\n\n合成证据 [1] [2]。"
            )
        elif "本次只撰写一个指定章节" in request.system_prompt:
            title = request.user_prompt.split("本章标题：", 1)[1].splitlines()[0]
            sections = {
                "数据口径与来源": "统一为辆，使用同一统计口径。",
                "当月销量概况": "120,000辆 [M:monthly]。",
                "同比环比及变化趋势": "50% [M:mom]；20% [M:yoy]；290,000辆 [M:ytd]。",
                "国内销量与出口": "总销量不拆分。",
                "政策与产业环境": "无政策归因。",
                "解释与局限": "仅作流程演示 [1] [2]。",
            }
            content = f"## {title}\n\n{sections[title]}"
        else:
            content = (
                "# 2025-03 中国新能源汽车销量分析报告\n\n"
                "## 数据口径与来源\n\n统一为辆。\n\n"
                "## 当月销量概况\n\n120,000辆 [M:monthly]。\n\n"
                "## 同比环比及变化趋势\n\n50% [M:mom]；20% [M:yoy]；"
                "290,000辆 [M:ytd]。\n\n"
                "## 国内销量与出口\n\n总销量不拆分。\n\n"
                "## 政策与产业环境\n\n无政策归因。\n\n"
                "## 解释与局限\n\n仅作流程演示 [1] [2]。\n\n"
                "## 参考来源\n\n合成证据 [1] [2]。"
            )
        return ModelResult(
            content=content,
            provider="test-provider",
            model="test-model",
            prompt_tokens=10,
            completion_tokens=5,
            latency_ms=1,
        )


def test_experiment_records_model_call_and_token_differences(tmp_path: Path) -> None:
    config = experiment_config()
    config["report_months"] = ["2025-03"]
    config["repetitions"] = 1
    config["mode"] = "openai_compatible"
    model = FakeModelClient()

    summary = ExperimentRunner(
        settings(
            tmp_path,
            model_provider="openai_compatible",
            model_name="test-model",
            model_api_key="test-key",
            model_base_url="https://model.example/v1",
        ),
        model,
    ).run(config, tmp_path / "results", EXPERIMENT_DIR)

    single = summary["variants"]["single_agent"]
    workflow = summary["variants"]["langgraph"]
    assert single["model_calls"] == 1

    assert workflow["model_calls"] == 8
    assert single["prompt_tokens"] == 10
    assert workflow["prompt_tokens"] == 80
    assert single["completion_tokens"] == 5
    assert workflow["completion_tokens"] == 40
    assert single["numeric_consistency_rate"] == 1.0
    assert workflow["numeric_consistency_rate"] == 1.0
    assert workflow["average_revision_count"] == 0
    assert workflow["core_summary_rate"] == 1.0
    assert workflow["average_report_characters"] > single["average_report_characters"]
    assert workflow["exact_duplicate_paragraph_rate"] == 0.0
    assert single["validation_pass_rate"] == 1.0
    assert workflow["validation_pass_rate"] == 1.0
    assert single["ai_review_pass_rate"] == 0.0
    assert workflow["ai_review_pass_rate"] == 1.0
    assert workflow["topic_reference_rate"] == 1.0
    assert model.calls == 9


def test_snapshot_filters_future_evidence_and_topic_metrics(tmp_path: Path) -> None:
    evidence = [
        {"published_at": "2026-02-10", "value": "current"},
        {"published_at": "2026-03-09", "value": "future"},
        {"value": "undated"},
    ]
    filtered = ExperimentRunner._items_through_month(evidence, "2026-02", "published_at")

    assert [item["value"] for item in filtered] == ["current", "undated"]
    topics = [
        {
            "topic": "domestic_sales",
            "label": "国内销量",
            "month": "2026-03",
            "value": 882000,
            "unit": "辆",
            "source_url": "https://example.com/current",
            "published_at": "2026-04-08",
        },
        {
            "topic": "export_sales",
            "label": "出口",
            "month": "2026-04",
            "value": 400000,
            "unit": "辆",
            "source_url": "https://example.com/future",
            "published_at": "2026-05-08",
        },
    ]
    path = tmp_path / "topics.json"
    path.write_text(json.dumps(topics), encoding="utf-8")
    loaded = ExperimentRunner._load_topic_metrics(path)
    filtered_topics = ExperimentRunner._items_through_month(loaded, "2026-03", "month")

    assert [item["value"] for item in filtered_topics] == [882000]


def test_repetition_start_resumes_and_computes_stability(tmp_path: Path) -> None:
    config = experiment_config()
    config["report_months"] = ["2024-03", "2025-03"]
    config["repetitions"] = 2
    config["repetition_start"] = 2
    output = tmp_path / "results"

    summary = ExperimentRunner(settings(tmp_path)).run(config, output, EXPERIMENT_DIR)
    runs = [
        json.loads(line)
        for line in (output / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    ]

    assert len(runs) == 4
    assert {run["repetition"] for run in runs} == {2}
    assert summary["repetition_start"] == 2
    assert summary["variants"]["single_agent"]["monthly_character_variation"] == 0.0
    assert summary["variants"]["langgraph"]["monthly_character_variation"] == 0.0


def test_monthly_variation_uses_coefficient_of_variation() -> None:
    runs = [
        {"report_month": "2026-01", "value": 100},
        {"report_month": "2026-01", "value": 200},
        {"report_month": "2026-02", "value": 10},
        {"report_month": "2026-02", "value": 20},
        {"report_month": "2026-03", "value": 50},
    ]

    assert _monthly_variation(runs, lambda run: run["value"]) == 0.3333
