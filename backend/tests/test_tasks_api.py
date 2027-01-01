from fastapi.testclient import TestClient


def task_payload(topic: str = "新能源汽车产业趋势") -> dict:
    return {
        "topic": topic,
        "research_goal": "分析市场、技术路线、竞争格局与主要风险",
        "audience": "企业战略部门",
        "language": "zh-CN",
        "report_length": 6000,
        "time_range": "2024-2026",
        "custom_outline": ["核心摘要", "市场分析", "竞争格局", "趋势与建议"],
        "max_revisions": 3,
    }


def test_create_task_and_record_initial_event(client: TestClient) -> None:
    response = client.post("/api/tasks", json=task_payload())

    assert response.status_code == 201
    task = response.json()
    assert task["topic"] == "新能源汽车产业趋势"
    assert task["status"] == "created"
    assert task["current_node"] is None
    assert task["revision_count"] == 0
    assert task["max_revisions"] == 3

    events_response = client.get(f"/api/tasks/{task['id']}/events")
    assert events_response.status_code == 200
    assert events_response.json() == [
        {
            "sequence": 1,
            "event_type": "task.created",
            "node": None,
            "message": "Research task created",
            "payload": {"status": "created"},
            "created_at": events_response.json()[0]["created_at"],
        }
    ]


def test_list_and_filter_tasks(client: TestClient) -> None:
    first = client.post("/api/tasks", json=task_payload("新能源汽车产业趋势")).json()
    client.post("/api/tasks", json=task_payload("工业机器人产业趋势"))
    cancel_response = client.post(f"/api/tasks/{first['id']}/cancel")

    assert cancel_response.status_code == 200
    assert cancel_response.json()["status"] == "cancelled"

    all_tasks = client.get("/api/tasks?limit=10&offset=0").json()
    assert all_tasks["total"] == 2
    assert len(all_tasks["items"]) == 2

    cancelled = client.get("/api/tasks?status=cancelled").json()
    assert cancelled["total"] == 1
    assert cancelled["items"][0]["id"] == first["id"]


def test_cancelled_task_cannot_be_cancelled_again(client: TestClient) -> None:
    task = client.post("/api/tasks", json=task_payload()).json()

    assert client.post(f"/api/tasks/{task['id']}/cancel").status_code == 200
    response = client.post(f"/api/tasks/{task['id']}/cancel")

    assert response.status_code == 409
    body = response.json()["error"]
    assert body["code"] == "invalid_task_transition"
    assert body["request_id"]


def test_task_validation_rejects_invalid_payload(client: TestClient) -> None:
    payload = task_payload()
    payload["topic"] = " "
    payload["report_length"] = 500

    response = client.post("/api/tasks", json=payload)

    assert response.status_code == 422


def test_get_missing_task_returns_structured_error(client: TestClient) -> None:
    response = client.get("/api/tasks/missing-task")

    assert response.status_code == 404
    body = response.json()["error"]
    assert body["code"] == "task_not_found"
    assert body["request_id"]


def test_sse_event_stream_supports_last_event_id(client: TestClient) -> None:
    task = client.post("/api/tasks", json=task_payload()).json()
    client.post(f"/api/tasks/{task['id']}/cancel")

    response = client.get(
        f"/api/tasks/{task['id']}/events/stream?follow=false",
        headers={"Last-Event-ID": "1"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "id: 1\n" not in response.text
    assert "id: 2\n" in response.text
    assert "event: task\n" in response.text
    assert '"event_type": "task.cancelled"' in response.text
