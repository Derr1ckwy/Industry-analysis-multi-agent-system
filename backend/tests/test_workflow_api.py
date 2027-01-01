from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from time import monotonic, sleep

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import Settings
from app.domain.models import ReportVersion, Review, WorkflowRun
from app.graph.agents import DeterministicAgentSuite
from app.graph.state import ResearchState
from app.main import create_app
from app.schemas.tasks import HumanReviewCreate
from app.services.workflow_service import WorkflowService


class UsageAgentSuite(DeterministicAgentSuite):
    def write(self, state: ResearchState) -> dict:
        return {
            "content": f"# {state['topic']}研究报告\n\n离线模型测试内容。",
            "usage": {
                "node": "analyst",
                "provider": "test-provider",
                "model": "test-model",
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "latency_ms": 25,
                "estimated_cost": "0.001",
            },
        }


def create_task(client: TestClient) -> dict:
    response = client.post(
        "/api/tasks",
        json={
            "topic": "工业机器人行业趋势",
            "research_goal": "分析产业规模、竞争格局与技术趋势",
            "audience": "制造企业管理者",
            "custom_outline": ["市场", "竞争", "趋势"],
            "max_revisions": 2,
        },
    )
    assert response.status_code == 201
    return response.json()


def wait_for_workflow(client: TestClient, task_id: str) -> dict:
    runner = client.app.state.workflow_runner
    with runner.lock:
        future = runner.futures.get(task_id)
    if future is not None:
        future.result(timeout=10)
    response = client.get(f"/api/tasks/{task_id}/workflow")
    assert response.status_code == 200
    return response.json()


def start_and_wait(client: TestClient, task_id: str) -> dict:
    response = client.post(f"/api/tasks/{task_id}/start")
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    return wait_for_workflow(client, task_id)


def review_body(client: TestClient, task_id: str, **fields) -> dict:
    reports = client.get(f"/api/tasks/{task_id}/reports").json()
    return {"expected_report_id": reports[0]["id"] if reports else "no-report", **fields}


def test_workflow_runs_to_human_review_and_can_be_approved(client: TestClient) -> None:
    task = create_task(client)

    state = start_and_wait(client, task["id"])
    assert state["status"] == "waiting_human"
    assert state["current_node"] == "human_review"
    assert state["next_steps"] == ["human_review"]
    assert state["draft_markdown"].startswith("# 工业机器人行业趋势")
    assert state["ai_review"]["decision"] == "pass"

    node_events = [
        event["node"]
        for event in client.get(f"/api/tasks/{task['id']}/events").json()
        if event["event_type"] == "node.completed"
    ]
    assert node_events == ["planner", "researcher", "analyst", "verifier", "reviewer"]

    queried = client.get(f"/api/tasks/{task['id']}/workflow")
    assert queried.status_code == 200
    assert queried.json()["draft_markdown"] == state["draft_markdown"]

    approved = client.post(
        f"/api/tasks/{task['id']}/reviews",
        json=review_body(client, task["id"], action="approve", feedback="内容符合要求"),
    )

    assert approved.status_code == 202
    final_state = wait_for_workflow(client, task["id"])
    assert final_state["status"] == "completed"
    assert final_state["next_steps"] == []
    assert final_state["final_report"] == state["draft_markdown"]

    reports = client.get(f"/api/tasks/{task['id']}/reports")
    assert reports.status_code == 200
    assert len(reports.json()) == 1
    assert reports.json()[0]["status"] == "published"

    repeated = client.post(f"/api/tasks/{task['id']}/start")
    assert repeated.status_code == 409


def test_human_rejection_revises_and_edited_approval_creates_versions(
    client: TestClient,
) -> None:
    task = create_task(client)
    start_and_wait(client, task["id"])

    missing_feedback = client.post(
        f"/api/tasks/{task['id']}/reviews",
        json=review_body(client, task["id"], action="reject"),
    )
    assert missing_feedback.status_code == 422

    rejected = client.post(
        f"/api/tasks/{task['id']}/reviews",
        json=review_body(client, task["id"], action="reject", feedback="补充国产厂商竞争格局"),
    )
    assert rejected.status_code == 202
    revised_state = wait_for_workflow(client, task["id"])
    assert revised_state["status"] == "waiting_human"
    assert revised_state["revision_count"] == 1
    assert "补充国产厂商竞争格局" in revised_state["draft_markdown"]

    edited_report = "# 工业机器人行业趋势\n\n人工终审后的报告。"
    approved = client.post(
        f"/api/tasks/{task['id']}/reviews",
        json={
            **review_body(client, task["id"]),
            "action": "approve",
            "feedback": "人工修订后通过",
            "edited_content": edited_report,
        },
    )
    assert approved.status_code == 202
    assert wait_for_workflow(client, task["id"])["final_report"] == edited_report

    with client.app.state.database.session() as session:
        reports = list(
            session.scalars(
                select(ReportVersion)
                .where(ReportVersion.task_id == task["id"])
                .order_by(ReportVersion.version)
            )
        )
        ai_reviews = session.scalar(
            select(func.count())
            .select_from(Review)
            .where(Review.task_id == task["id"], Review.reviewer_type == "ai")
        )
        human_reviews = session.scalar(
            select(func.count())
            .select_from(Review)
            .where(Review.task_id == task["id"], Review.reviewer_type == "human")
        )

    assert [report.version for report in reports] == [1, 2, 3]
    assert reports[-1].content_md == edited_report
    assert reports[-1].created_by == "human"
    assert reports[-1].status == "published"
    assert ai_reviews == 2
    assert human_reviews == 2


def test_review_before_workflow_pause_is_rejected(client: TestClient) -> None:
    task = create_task(client)

    response = client.post(
        f"/api/tasks/{task['id']}/reviews",
        json=review_body(client, task["id"], action="approve"),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_task_transition"


def test_workflow_uses_only_ready_sources(client: TestClient) -> None:
    task = create_task(client)
    evidence_text = (
        "工业机器人市场正在向汽车制造以外的行业扩展，国产厂商持续提高核心零部件"
        "自研比例。技术趋势包括智能感知、柔性协作和更易部署的软件平台。"
    )
    file_response = client.post(
        f"/api/tasks/{task['id']}/sources/files",
        files={"file": ("evidence.txt", evidence_text.encode(), "text/plain")},
        data={"title": "工业机器人调研资料"},
    )
    url_response = client.post(
        f"/api/tasks/{task['id']}/sources/urls",
        json={"url": "https://example.com/pending-report"},
    )
    assert file_response.status_code == 201
    assert url_response.status_code == 201
    assert url_response.json()["processing_status"] == "pending"

    workflow = start_and_wait(client, task["id"])
    assert [item["title"] for item in workflow["outline"]] == ["市场", "竞争", "趋势"]
    assert workflow["evidence_items"]
    assert workflow["evidence_items"][0]["source_id"] == file_response.json()["id"]
    assert workflow["evidence_items"][0]["chunk_id"]
    assert workflow["citation_review"]["passed"] is True
    assert workflow["citation_review"]["citation_coverage"] == 1.0
    assert "[1]" in workflow["draft_markdown"]
    assert "工业机器人调研资料" in workflow["draft_markdown"]

    events = client.get(f"/api/tasks/{task['id']}/events").json()
    start_event = next(event for event in events if event["event_type"] == "workflow.started")
    assert start_event["payload"]["source_count"] == 1


def test_waiting_workflow_resumes_after_application_restart(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{(tmp_path / 'restart.db').as_posix()}",
        storage_dir=tmp_path / "storage",
        workflow_checkpoint_path=tmp_path / "workflow_checkpoints.sqlite",
        cors_origins="http://testserver",
    )

    with TestClient(create_app(settings)) as first_client:
        task = create_task(first_client)
        assert start_and_wait(first_client, task["id"])["status"] == "waiting_human"

    with TestClient(create_app(settings)) as restarted_client:
        restored = restarted_client.get(f"/api/tasks/{task['id']}/workflow")
        assert restored.status_code == 200
        assert restored.json()["next_steps"] == ["human_review"]

        approved = restarted_client.post(
            f"/api/tasks/{task['id']}/reviews",
            json=review_body(
                restarted_client, task["id"], action="approve", feedback="重启恢复测试通过"
            ),
        )
        assert approved.status_code == 202
        assert wait_for_workflow(restarted_client, task["id"])["status"] == "completed"


def test_model_usage_is_persisted_once_across_human_approval(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{(tmp_path / 'usage.db').as_posix()}",
        storage_dir=tmp_path / "storage",
        workflow_checkpoint_path=tmp_path / "usage_workflow.sqlite",
        cors_origins="http://testserver",
    )

    with TestClient(create_app(settings, agent_suite=UsageAgentSuite())) as client:
        task = create_task(client)
        started = start_and_wait(client, task["id"])
        assert len(started["metrics"]["model_usages"]) == 1

        usages = client.get(f"/api/tasks/{task['id']}/model-usages")
        assert usages.status_code == 200
        assert usages.json()[0]["prompt_tokens"] == 100
        assert usages.json()[0]["completion_tokens"] == 50

        approved = client.post(
            f"/api/tasks/{task['id']}/reviews",
            json=review_body(client, task["id"], action="approve"),
        )
        assert approved.status_code == 202
        assert wait_for_workflow(client, task["id"])["status"] == "completed"

        usages_after_approval = client.get(f"/api/tasks/{task['id']}/model-usages")
        assert len(usages_after_approval.json()) == 1


def background_settings(tmp_path, **overrides) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{(tmp_path / 'background.db').as_posix()}",
        storage_dir=tmp_path / "storage",
        workflow_checkpoint_path=tmp_path / "background.sqlite",
        **overrides,
    )


class BlockingAgents(DeterministicAgentSuite):
    def __init__(self) -> None:
        self.entered = Event()
        self.both_entered = Event()
        self.release = Event()
        self.lock = Lock()
        self.topics: list[str] = []
        self.review_calls = 0

    def write(self, state: ResearchState) -> str:
        with self.lock:
            self.topics.append(state["topic"])
            if len(self.topics) == 2:
                self.both_entered.set()
        self.entered.set()
        if not self.release.wait(timeout=5):
            raise TimeoutError("Test did not release the blocked agent")
        return super().write(state)

    def review(self, state: ResearchState) -> dict:
        self.review_calls += 1
        return super().review(state)


def test_start_returns_before_slow_node_and_cancel_prevents_further_nodes(tmp_path) -> None:
    agents = BlockingAgents()
    with TestClient(create_app(background_settings(tmp_path), agents)) as client:
        task = create_task(client)
        try:
            response = client.post(f"/api/tasks/{task['id']}/start")
            assert response.status_code == 202
            assert agents.entered.wait(timeout=3)
            assert client.get("/api/health").status_code == 200
            assert client.get(f"/api/tasks/{task['id']}").json()["status"] == "writing"
            assert client.post(f"/api/tasks/{task['id']}/start").status_code == 409

            cancelled = client.post(f"/api/tasks/{task['id']}/cancel")
            assert cancelled.status_code == 200
            assert cancelled.json()["status"] == "cancelled"
        finally:
            agents.release.set()
        state = wait_for_workflow(client, task["id"])
        assert state["status"] == "cancelled"
        assert agents.review_calls == 0
        assert client.post(f"/api/tasks/{task['id']}/retry").status_code == 409
        assert client.post(
            f"/api/tasks/{task['id']}/reviews",
            json=review_body(client, task["id"], action="approve"),
        ).status_code == 409
        events = client.get(f"/api/tasks/{task['id']}/events").json()
        assert events[-1]["event_type"] == "task.cancelled"
        assert not any(event["event_type"] == "workflow.completed" for event in events)


def test_queue_capacity_and_cancel_before_worker_starts(tmp_path) -> None:
    agents = BlockingAgents()
    settings = background_settings(tmp_path, workflow_max_workers=1, workflow_max_pending=2)
    with TestClient(create_app(settings, agents)) as client:
        tasks = [create_task(client) for _ in range(3)]
        try:
            assert client.post(f"/api/tasks/{tasks[0]['id']}/start").status_code == 202
            assert agents.entered.wait(timeout=3)
            assert client.post(f"/api/tasks/{tasks[1]['id']}/start").status_code == 202
            full = client.post(f"/api/tasks/{tasks[2]['id']}/start")
            assert full.status_code == 503
            assert full.json()["error"]["code"] == "workflow_capacity_reached"
            assert client.get(f"/api/tasks/{tasks[2]['id']}").json()["status"] == "created"
            assert client.post(f"/api/tasks/{tasks[1]['id']}/cancel").status_code == 200
        finally:
            agents.release.set()
        assert wait_for_workflow(client, tasks[0]["id"])["status"] == "waiting_human"
        assert wait_for_workflow(client, tasks[1]["id"])["status"] == "cancelled"
        assert len(agents.topics) == 1


class FailsOnceAgents(UsageAgentSuite):
    def __init__(self, failure_node: str) -> None:
        self.failure_node = failure_node
        self.failed = False
        self.plan_calls = 0
        self.write_calls = 0

    def _maybe_fail(self, node: str) -> None:
        if self.failure_node == node and not self.failed:
            self.failed = True
            raise RuntimeError("Do not expose provider-secret-or-private-data")

    def plan(self, state: ResearchState) -> list:
        self.plan_calls += 1
        return super().plan(state)

    def write(self, state: ResearchState) -> dict:
        self.write_calls += 1
        self._maybe_fail("analyst")
        return super().write(state)

    def review(self, state: ResearchState) -> dict:
        self._maybe_fail("reviewer")
        return super().review(state)

    def publish(self, state: ResearchState) -> str:
        self._maybe_fail("publisher")
        return super().publish(state)


def test_failure_retries_checkpoint_without_repeating_completed_nodes(tmp_path) -> None:
    agents = FailsOnceAgents("analyst")
    with TestClient(create_app(background_settings(tmp_path), agents)) as client:
        task = create_task(client)
        assert start_and_wait(client, task["id"])["status"] == "failed"
        detail = client.get(f"/api/tasks/{task['id']}").json()
        assert detail["current_node"] == "analyst"
        assert "provider-secret" not in detail["last_error"]
        assert client.post(f"/api/tasks/{task['id']}/retry").status_code == 202
        assert wait_for_workflow(client, task["id"])["status"] == "waiting_human"
        assert agents.plan_calls == 1
        assert agents.write_calls == 2
        usages = client.get(f"/api/tasks/{task['id']}/model-usages").json()
        assert len(usages) == 1


def test_completed_model_call_is_recorded_even_if_later_node_fails(tmp_path) -> None:
    agents = FailsOnceAgents("reviewer")
    with TestClient(create_app(background_settings(tmp_path), agents)) as client:
        task = create_task(client)
        assert start_and_wait(client, task["id"])["status"] == "failed"
        assert len(client.get(f"/api/tasks/{task['id']}/model-usages").json()) == 1
        assert len(client.get(f"/api/tasks/{task['id']}/reports").json()) == 1
        assert client.post(f"/api/tasks/{task['id']}/retry").status_code == 202
        assert wait_for_workflow(client, task["id"])["status"] == "waiting_human"
        assert agents.write_calls == 1


def test_review_failure_retry_keeps_exactly_one_human_decision(tmp_path) -> None:
    agents = FailsOnceAgents("publisher")
    with TestClient(create_app(background_settings(tmp_path), agents)) as client:
        task = create_task(client)
        start_and_wait(client, task["id"])
        approved = client.post(
            f"/api/tasks/{task['id']}/reviews",
            json=review_body(client, task["id"], action="approve"),
        )
        assert approved.status_code == 202
        assert wait_for_workflow(client, task["id"])["status"] == "failed"
        assert client.post(f"/api/tasks/{task['id']}/retry").status_code == 202
        assert wait_for_workflow(client, task["id"])["status"] == "completed"
        with client.app.state.database.session() as session:
            count = session.scalar(
                select(func.count()).select_from(Review).where(
                    Review.task_id == task["id"], Review.reviewer_type == "human"
                )
            )
        assert count == 1
        assert agents.write_calls == 1


def test_two_jobs_execute_in_parallel_without_mixing_reports(tmp_path) -> None:
    agents = BlockingAgents()
    with TestClient(create_app(background_settings(tmp_path), agents)) as client:
        first = create_task(client)
        second = client.post("/api/tasks", json={"topic": "新能源电池行业"}).json()
        try:
            assert client.post(f"/api/tasks/{first['id']}/start").status_code == 202
            assert client.post(f"/api/tasks/{second['id']}/start").status_code == 202
            assert agents.both_entered.wait(timeout=3)
        finally:
            agents.release.set()
        for task in [first, second]:
            state = wait_for_workflow(client, task["id"])
            assert state["status"] == "waiting_human"
            assert task["topic"] in state["draft_markdown"]
            events = client.get(f"/api/tasks/{task['id']}/events").json()
            assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))


def test_simultaneous_start_accepts_only_one_execution(tmp_path) -> None:
    agents = BlockingAgents()
    with TestClient(create_app(background_settings(tmp_path), agents)) as client:
        task = create_task(client)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                requests = [
                    pool.submit(client.post, f"/api/tasks/{task['id']}/start") for _ in range(2)
                ]
                assert sorted(request.result().status_code for request in requests) == [202, 409]
            assert agents.entered.wait(timeout=3)
        finally:
            agents.release.set()
        assert wait_for_workflow(client, task["id"])["status"] == "waiting_human"
        assert len(agents.topics) == 1


def test_restart_recovers_persisted_request_before_worker_started(tmp_path) -> None:
    settings = background_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        task = create_task(client)
        with client.app.state.database.session() as session:
            WorkflowService(session, client.app.state.workflow_graph).prepare_start(task["id"])

    with TestClient(create_app(settings)) as restarted:
        assert restarted.get(f"/api/tasks/{task['id']}").json()["status"] == "failed"
        assert restarted.post(f"/api/tasks/{task['id']}/retry").status_code == 202
        assert wait_for_workflow(restarted, task["id"])["status"] == "waiting_human"
        with restarted.app.state.database.session() as session:
            runs = list(session.scalars(select(WorkflowRun).order_by(WorkflowRun.created_at)))
            assert [run.status for run in runs] == ["interrupted", "finished"]


def test_restart_replays_accepted_review_without_duplicate_review(tmp_path) -> None:
    settings = background_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        task = create_task(client)
        start_and_wait(client, task["id"])
        payload = review_body(client, task["id"], action="approve", feedback="已接受待执行")
        with client.app.state.database.session() as session:
            WorkflowService(session, client.app.state.workflow_graph).prepare_review(
                task["id"], HumanReviewCreate(**payload)
            )

    with TestClient(create_app(settings)) as restarted:
        assert restarted.get(f"/api/tasks/{task['id']}").json()["status"] == "failed"
        assert restarted.post(f"/api/tasks/{task['id']}/retry").status_code == 202
        assert wait_for_workflow(restarted, task["id"])["status"] == "completed"
        with restarted.app.state.database.session() as session:
            count = session.scalar(
                select(func.count()).select_from(Review).where(Review.reviewer_type == "human")
            )
            assert count == 1


class BlockingPublisher(BlockingAgents):
    def __init__(self) -> None:
        super().__init__()
        self.release.set()
        self.publish_entered = Event()
        self.publish_release = Event()

    def publish(self, state: ResearchState) -> str:
        self.publish_entered.set()
        if not self.publish_release.wait(timeout=5):
            raise TimeoutError("Test did not release publisher")
        return super().publish(state)


def test_cancel_during_publication_cannot_publish_report(tmp_path) -> None:
    agents = BlockingPublisher()
    with TestClient(create_app(background_settings(tmp_path), agents)) as client:
        task = create_task(client)
        start_and_wait(client, task["id"])
        try:
            assert client.post(
                f"/api/tasks/{task['id']}/reviews",
                json=review_body(client, task["id"], action="approve"),
            ).status_code == 202
            assert agents.publish_entered.wait(timeout=3)
            assert client.post(
                f"/api/tasks/{task['id']}/reviews",
                json=review_body(client, task["id"], action="approve"),
            ).status_code == 409
            assert client.post(f"/api/tasks/{task['id']}/cancel").status_code == 200
        finally:
            agents.publish_release.set()
        state = wait_for_workflow(client, task["id"])
        assert state["status"] == "cancelled"
        assert state["final_report"] == ""
        reports = client.get(f"/api/tasks/{task['id']}/reports").json()
        assert all(report["status"] == "draft" for report in reports)


def test_shutdown_stops_at_node_boundary_before_closing_connections(tmp_path) -> None:
    agents = BlockingAgents()
    with TestClient(create_app(background_settings(tmp_path), agents)) as client:
        task = create_task(client)
        client.post(f"/api/tasks/{task['id']}/start")
        assert agents.entered.wait(timeout=3)
        runner = client.app.state.workflow_runner
        with ThreadPoolExecutor(max_workers=1) as pool:
            shutdown = pool.submit(runner.shutdown)
            try:
                deadline = monotonic() + 3
                while not runner.closing and monotonic() < deadline:
                    sleep(0.01)
                assert runner.closing
            finally:
                agents.release.set()
            shutdown.result(timeout=5)
        assert wait_for_workflow(client, task["id"])["status"] == "failed"
        assert agents.review_calls == 0
        assert client.get("/api/health").status_code == 200


def test_rejected_review_retry_does_not_apply_rejection_twice(tmp_path) -> None:
    agents = FailsOnceAgents("disabled")
    with TestClient(create_app(background_settings(tmp_path), agents)) as client:
        task = create_task(client)
        start_and_wait(client, task["id"])
        agents.failure_node = "analyst"
        assert client.post(
            f"/api/tasks/{task['id']}/reviews",
            json=review_body(client, task["id"], action="reject", feedback="补充竞争格局"),
        ).status_code == 202
        assert wait_for_workflow(client, task["id"])["status"] == "failed"
        assert client.post(f"/api/tasks/{task['id']}/retry").status_code == 202
        state = wait_for_workflow(client, task["id"])
        assert state["status"] == "waiting_human"
        assert state["revision_count"] == 1
        with client.app.state.database.session() as session:
            count = session.scalar(
                select(func.count()).select_from(Review).where(Review.reviewer_type == "human")
            )
            assert count == 1


def test_sse_closes_after_failed_run(tmp_path) -> None:
    agents = FailsOnceAgents("analyst")
    with TestClient(create_app(background_settings(tmp_path), agents)) as client:
        task = create_task(client)
        assert start_and_wait(client, task["id"])["status"] == "failed"
        response = client.get(f"/api/tasks/{task['id']}/events/stream")
        assert response.status_code == 200
        assert '"event_type": "node.failed"' in response.text
        assert '"event_type": "workflow.failed"' in response.text
