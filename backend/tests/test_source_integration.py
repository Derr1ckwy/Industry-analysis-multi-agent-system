from test_workflow_api import create_task, start_and_wait

from app.services.url_safety import URLSafetyValidator
from app.services.web_ingestion import SafeWebFetcher
from scripts.acceptance_fixtures import FixtureWebSession, fixture_dns


def configure_fetcher(client):
    transport = FixtureWebSession()
    validator = URLSafetyValidator(resolver=fixture_dns)
    client.app.state.url_validator = validator
    client.app.state.web_fetcher = SafeWebFetcher(
        client.app.state.settings, validator, transport
    )
    return transport


def test_web_fetch_failure_retry_and_html_to_report_pipeline(client):
    transport = configure_fetcher(client)
    task_id = create_task(client)["id"]
    source = client.post(
        f"/api/tasks/{task_id}/sources/urls", json={"url": "https://fixture.example/retry"}
    ).json()
    path = f"/api/tasks/{task_id}/sources/{source['id']}"
    failure = client.post(f"{path}/process")
    assert failure.status_code == 502
    assert failure.json()["error"]["code"] == "web_fetch_failed"
    assert client.get(f"/api/tasks/{task_id}/sources").json()[0]["processing_status"] == "failed"
    assert client.get(f"{path}/chunks").json() == []

    processed = client.post(f"{path}/process")
    assert processed.status_code == 200
    assert processed.json()["title"] == "合成网页行业资料"
    assert processed.json()["processing_status"] == "ready"
    chunks = client.get(f"{path}/chunks").json()
    text = "".join(chunk["content"] for chunk in chunks)
    assert "123单位" in text
    assert "隐藏脚本标记" not in text and "隐藏样式标记" not in text
    assert all(chunk["page_no"] is None for chunk in chunks)
    state = start_and_wait(client, task_id)
    assert state["status"] == "waiting_human"
    assert all(item["source_id"] == source["id"] for item in state["evidence_items"])
    events = client.get(f"/api/tasks/{task_id}/events").json()
    assert sum(event["event_type"] == "source.failed" for event in events) == 1
    assert sum(event["event_type"] == "source.ready" for event in events) == 1
    assert transport.attempts == {"https://fixture.example/retry": 2}


def test_web_redirect_runs_url_validation_and_stops_private_destination(client):
    transport = configure_fetcher(client)
    task_id = create_task(client)["id"]
    for route in ("redirect", "unsafe-redirect"):
        source = client.post(
            f"/api/tasks/{task_id}/sources/urls",
            json={"url": f"https://fixture.example/{route}"},
        ).json()
        response = client.post(f"/api/tasks/{task_id}/sources/{source['id']}/process")
        if route == "redirect":
            assert response.status_code == 200
            assert response.json()["url"] == "https://fixture.example/report"
        else:
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "unsafe_url"
    assert transport.attempts == {
        "https://fixture.example/redirect": 1,
        "https://fixture.example/report": 1,
        "https://fixture.example/unsafe-redirect": 1,
    }
