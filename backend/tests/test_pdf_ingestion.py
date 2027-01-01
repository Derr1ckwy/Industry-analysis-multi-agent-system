import pytest
from test_workflow_api import create_task, start_and_wait

from scripts.acceptance_fixtures import pdf_bytes


def upload_pdf(client, task_id, kind):
    return client.post(
        f"/api/tasks/{task_id}/sources/files",
        files={"file": (f"{kind}.pdf", pdf_bytes(kind), "application/pdf")},
    )


def test_pdf_page_provenance_survives_ingestion_retrieval_and_report_snapshot(client):
    client.app.state.settings.max_upload_bytes = 10000
    task_id = create_task(client)["id"]
    response = upload_pdf(client, task_id, "text")
    assert response.status_code == 201
    source = response.json()
    assert source["processing_status"] == "ready"
    chunks = client.get(f"/api/tasks/{task_id}/sources/{source['id']}/chunks").json()
    assert [chunk["page_no"] for chunk in chunks] == [1, 2]
    assert [chunk["ordinal"] for chunk in chunks] == [0, 1]
    assert "page 2" in chunks[1]["content"]
    state = start_and_wait(client, task_id)
    assert state["status"] == "waiting_human"
    assert {item["page_no"] for item in state["evidence_items"]} == {1, 2}
    report = client.get(f"/api/tasks/{task_id}/reports").json()[0]
    exported = client.post(
        f"/api/tasks/{task_id}/reports/{report['id']}/exports", json={"format": "md"}
    )
    assert exported.status_code == 201
    markdown = client.get(exported.json()["download_url"]).text
    assert "page 1" in markdown and "page 2" in markdown


@pytest.mark.parametrize(
    ("kind", "code"),
    [("encrypted", "encrypted_pdf"), ("invalid", "invalid_pdf"), ("blank", "empty_document")],
)
def test_unreadable_pdf_leaves_no_source_event_or_upload_file(client, kind, code):
    client.app.state.settings.max_upload_bytes = 10000
    task_id = create_task(client)["id"]
    response = upload_pdf(client, task_id, kind)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code
    assert client.get(f"/api/tasks/{task_id}/sources").json() == []
    assert len(client.get(f"/api/tasks/{task_id}/events").json()) == 1
    upload_dir = client.app.state.settings.storage_dir / "uploads" / task_id
    assert list(upload_dir.iterdir()) == []
