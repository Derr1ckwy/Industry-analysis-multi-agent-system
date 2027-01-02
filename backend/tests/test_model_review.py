import json

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.database import Database
from app.graph.sales_agents import (
    MODEL_SECTION_GUIDANCE,
    SALES_OUTLINE,
    SalesModelBackedAgentSuite,
    normalize_full_report,
    parse_model_review,
)
from app.main import create_app
from app.services.evidence_retrieval import SQLAlchemyEvidenceRetriever
from app.services.model_client import ModelProviderError, ModelRequest, ModelResult


class ScriptedChatClient:
    def __init__(self, responses: list[str]) -> None:
        self.responses = responses
        self.requests: list[ModelRequest] = []

    def generate(self, request: ModelRequest) -> ModelResult:
        self.requests.append(request)
        content = self.responses.pop(0)
        return ModelResult(
            content=content,
            provider="test-provider",
            model="test-model",
            prompt_tokens=10,
            completion_tokens=5,
            latency_ms=1,
        )


def review_json(decision: str = "pass") -> str:
    return json.dumps(
        {
            "decision": decision,
            "comments": "章节完整，解释与证据一致" if decision == "pass" else "解释缺乏证据",
            "scores": {"structure": 0.9, "explanation": 0.8, "citation": 0.1},
            "issues": [],
        },
        ensure_ascii=False,
    )


def test_parse_model_review_accepts_json_code_fence() -> None:
    review = parse_model_review(f"```json\n{review_json()}\n```")

    assert review["decision"] == "pass"
    assert review["scores"] == {"structure": 0.9, "explanation": 0.8}


@pytest.mark.parametrize(
    "content",
    [
        "not-json",
        '{"decision":"unknown","comments":"无效","scores":{"structure":1,"explanation":1}}',
        '{"decision":"pass","comments":"越界","scores":{"structure":2,"explanation":1}}',
        '{"decision":"pass","comments":"问题格式错误","scores":{"structure":1,"explanation":1},"issues":[{}]}',
        '{"decision":"pass","comments":"额外内容",'
        '"scores":{"structure":1,"explanation":1}} trailing',
    ],
)
def test_parse_model_review_rejects_invalid_structured_output(content: str) -> None:
    with pytest.raises(ModelProviderError):
        parse_model_review(content)


def test_hard_check_failure_skips_model_review_call() -> None:
    model = ScriptedChatClient([])
    agents = SalesModelBackedAgentSuite(None, None, model)

    result = agents.review({"citation_review": {"passed": False}, "draft_markdown": "草稿"})

    assert result["decision"] == "reject"
    assert model.requests == []


def test_model_review_and_analyst_usages_are_persisted_by_node(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{(tmp_path / 'model-review.db').as_posix()}",
        storage_dir=tmp_path / "storage",
        workflow_checkpoint_path=tmp_path / "checkpoint.sqlite",
    )
    database = Database(settings.database_url)
    model = ScriptedChatClient(["# 模型生成报告\n\n正文内容。", review_json()])
    agents = SalesModelBackedAgentSuite(
        SQLAlchemyEvidenceRetriever(database.session_factory),
        database.session_factory,
        model,
    )

    with TestClient(create_app(settings, agents)) as client:
        task = client.post("/api/tasks", json={"topic": "模型审查工作流"}).json()
        assert client.post(f"/api/tasks/{task['id']}/start").status_code == 202
        runner = client.app.state.workflow_runner
        with runner.lock:
            future = runner.futures.get(task["id"])
        if future is not None:
            future.result(timeout=10)
        workflow = client.get(f"/api/tasks/{task['id']}/workflow").json()
        usages = client.get(f"/api/tasks/{task['id']}/model-usages").json()

    assert workflow["status"] == "waiting_human"
    assert workflow["ai_review"]["decision"] == "pass"
    assert workflow["ai_review"]["scores"]["explanation"] == 0.8
    assert workflow["ai_review"]["scores"]["citation"] == 0.0
    assert [usage["node"] for usage in usages] == ["analyst", "reviewer"]
    assert len(model.requests) == 2
    assert model.requests[0].json_mode is False
    assert model.requests[1].json_mode is True
    assert "解释是否得到原文支持" in model.requests[1].system_prompt
    database.dispose()


def test_model_rejection_revises_and_records_each_node_usage(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{(tmp_path / 'model-revision.db').as_posix()}",
        storage_dir=tmp_path / "storage",
        workflow_checkpoint_path=tmp_path / "checkpoint.sqlite",
    )
    database = Database(settings.database_url)
    model = ScriptedChatClient(
        ["# 第一版报告", review_json("reject"), "# 第二版报告", review_json("pass")]
    )
    agents = SalesModelBackedAgentSuite(
        SQLAlchemyEvidenceRetriever(database.session_factory),
        database.session_factory,
        model,
    )

    with TestClient(create_app(settings, agents)) as client:
        task = client.post("/api/tasks", json={"topic": "模型驳回修订"}).json()
        client.post(f"/api/tasks/{task['id']}/start")
        runner = client.app.state.workflow_runner
        with runner.lock:
            future = runner.futures.get(task["id"])
        if future is not None:
            future.result(timeout=10)
        workflow = client.get(f"/api/tasks/{task['id']}/workflow").json()
        usages = client.get(f"/api/tasks/{task['id']}/model-usages").json()
        reports = client.get(f"/api/tasks/{task['id']}/reports").json()

    assert workflow["status"] == "waiting_human"
    assert workflow["revision_count"] == 1
    assert workflow["draft_markdown"] == "# 第二版报告"
    assert len(reports) == 2
    assert [usage["node"] for usage in usages] == [
        "analyst",
        "reviewer",
        "analyst",
        "reviewer",
    ]
    assert [request.json_mode for request in model.requests] == [False, True, False, True]
    database.dispose()


def sectioned_state() -> dict:
    return {
        "report_month": "2025-03",
        "statistical_object": "中国新能源汽车",
        "statistical_caliber": "批发销量（含出口）",
        "sales_batch_id": "batch-1",
        "sales_metrics": [
            {
                "metric_type": "monthly",
                "period": "2025-03",
                "value": 120000,
                "unit": "辆",
                "status": "calculated",
            },
            {
                "metric_type": "mom",
                "period": "2025-03",
                "value": 50,
                "unit": "%",
                "status": "calculated",
                "base_period": "2025-02",
                "base_value": 80000,
            },
            {
                "metric_type": "yoy",
                "period": "2025-03",
                "value": 20,
                "unit": "%",
                "status": "calculated",
                "base_period": "2024-03",
                "base_value": 100000,
            },
            {
                "metric_type": "ytd",
                "period": "2025-03",
                "value": 290000,
                "unit": "辆",
                "status": "calculated",
                "base_period": "2025-01",
            },
        ],
        "sales_trend": [
            {
                "month": month,
                "sales_volume": value,
                "source_url": f"https://example.com/{month}",
                "published_at": "2025-04-10",
            }
            for month, value in [
                ("2024-12", 70000),
                ("2025-01", 90000),
                ("2025-02", 80000),
                ("2025-03", 120000),
            ]
        ],
        "evidence_items": [
            {
                "citation_id": 1,
                "source_id": "source-1",
                "source_title": "公开月度简析",
                "quote": "新能源汽车销量同比增长。",
                "url": "https://example.com/source",
                "ordinal": 0,
            }
        ],
    }


def test_sectioned_sales_writer_calls_sections_and_editor() -> None:
    sections = [
        f"## {title}\n\n{title}的具体分析，保留数据边界。" for title, _, _ in MODEL_SECTION_GUIDANCE
    ]
    complete_report = (
        "# 2025-03 中国新能源汽车销量分析报告\n\n"
        "## 核心摘要\n\n- 本月销量处于近四个月首位。\n\n"
        + "\n\n".join(sections)
        + "\n\n## 参考来源\n\n- [1] 公开月度简析。"
    )
    model = ScriptedChatClient([*sections, complete_report])
    agents = SalesModelBackedAgentSuite(None, None, model)

    result = agents.write(sectioned_state())

    assert "## 核心摘要" in result["content"]
    for marker in ("[M:monthly]", "[M:mom]", "[M:yoy]", "[M:ytd]"):
        assert marker in result["content"]
    assert len(model.requests) == 7
    assert [request.max_tokens for request in model.requests] == [2048] * 6 + [8192]
    assert [item["node"] for item in result["usages"]] == [
        *(f"analyst.section_{index:02d}" for index in range(1, 7)),
        "editor",
    ]
    assert 'current_rank_high_to_low": 1' in model.requests[0].user_prompt
    assert "本章文本证据" in model.requests[0].user_prompt


def test_sectioned_sales_writer_rejects_wrong_section_heading() -> None:
    model = ScriptedChatClient(["## 错误标题\n\n正文"])
    agents = SalesModelBackedAgentSuite(None, None, model)

    with pytest.raises(ModelProviderError):
        agents.write(sectioned_state())


def test_full_report_removes_placeholders_and_editor_payload_leakage() -> None:
    sections = "\n\n".join(f"## {title}\n\n正文[数字]。" for title, _ in SALES_OUTLINE[:-1])
    content = (
        "# 月销量报告\n\n## 核心摘要\n\n摘要[数字1]。\n\n"
        + sections
        + "\n\n## 参考来源\n\n- [1] 公开资料。"
        + '\n结构化指标：[{"value": 1}]\n程序派生统计：{"rank": 1}'
    )

    cleaned = normalize_full_report(content)

    assert "[数字" not in cleaned
    assert "结构化指标：[" not in cleaned
    assert "程序派生统计：{" not in cleaned
    assert cleaned.endswith("- [1] 公开资料。")


def test_topic_metrics_are_inserted_and_verified() -> None:
    state = sectioned_state()
    state["sales_metrics"][0]["value"] = 1252000
    state["topic_metrics"] = [
        {
            "topic": "domestic_sales",
            "label": "国内销量",
            "month": "2025-03",
            "value": 882000,
            "unit": "辆",
            "source_url": "https://example.com/domestic",
            "published_at": "2025-04-08",
        },
        {
            "topic": "export_sales",
            "label": "出口",
            "month": "2025-03",
            "value": 371000,
            "unit": "辆",
            "source_url": "https://example.com/export",
            "published_at": "2025-04-08",
        },
    ]
    sections = [
        f"## {title}\n\n{title}的具体分析，保留数据边界。" for title, _, _ in MODEL_SECTION_GUIDANCE
    ]
    complete_report = (
        "# 2025-03 中国新能源汽车销量分析报告\n\n"
        "## 核心摘要\n\n- 国内与出口已经分项披露。\n\n"
        + "\n\n".join(sections)
        + "\n\n## 参考来源\n\n- [1] 公开月度简析。"
    )
    model = ScriptedChatClient([*sections, complete_report])
    agents = SalesModelBackedAgentSuite(None, None, model)

    result = agents.write(state)
    verification = agents.verify({**state, "draft_markdown": result["content"]})

    assert "[T:domestic_sales]" in result["content"]
    assert "[T:export_sales]" in result["content"]
    assert "70.4473%" in result["content"]
    assert "1,000 辆" in result["content"]
    assert verification["passed"] is True
    assert verification["topic_citation_coverage"] == 1.0
