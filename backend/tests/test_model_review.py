import json

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.database import Database
from app.graph.sales_agents import SalesModelBackedAgentSuite, parse_model_review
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
