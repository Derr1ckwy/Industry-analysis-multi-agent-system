import pytest
from sqlalchemy import func, select
from test_workflow_api import create_task, review_body, start_and_wait, wait_for_workflow

from app.domain.models import ReportVersion, Review, TaskEvent, WorkflowRun


def counts(client, task_id):
    with client.app.state.database.session() as session:
        return tuple(
            session.scalar(select(func.count()).select_from(model).where(model.task_id == task_id))
            for model in (ReportVersion, Review, TaskEvent, WorkflowRun)
        )


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_stale_review_cannot_overwrite_a_new_revision(client, action):
    task_id = create_task(client)["id"]
    start_and_wait(client, task_id)
    stale = review_body(client, task_id, action=action, feedback="旧标签页的意见")
    assert client.post(
        f"/api/tasks/{task_id}/reviews",
        json=review_body(client, task_id, action="reject", feedback="补充新版风险"),
    ).status_code == 202
    assert wait_for_workflow(client, task_id)["status"] == "waiting_human"
    before = counts(client, task_id)

    response = client.post(f"/api/tasks/{task_id}/reviews", json=stale)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "review_version_conflict"
    assert counts(client, task_id) == before
    assert client.get(f"/api/tasks/{task_id}").json()["status"] == "waiting_human"
    assert client.post(
        f"/api/tasks/{task_id}/reviews", json=review_body(client, task_id, action="approve")
    ).status_code == 202
    assert wait_for_workflow(client, task_id)["status"] == "completed"


def test_review_requires_a_report_token_from_the_same_task(client):
    task_id = create_task(client)["id"]
    foreign_id = create_task(client)["id"]
    start_and_wait(client, task_id)
    start_and_wait(client, foreign_id)
    before = counts(client, task_id)
    missing = client.post(f"/api/tasks/{task_id}/reviews", json={"action": "approve"})
    assert missing.status_code == 422
    foreign = client.post(
        f"/api/tasks/{task_id}/reviews", json=review_body(client, foreign_id, action="approve")
    )
    assert foreign.status_code == 409
    assert foreign.json()["error"]["code"] == "review_version_conflict"
    assert counts(client, task_id) == before
