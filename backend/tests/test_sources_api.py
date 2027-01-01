from fastapi.testclient import TestClient

from app.services.web_ingestion import FetchedWebDocument


class StubWebFetcher:
    def fetch(self, raw_url: str) -> FetchedWebDocument:
        return FetchedWebDocument(
            final_url=raw_url,
            title="新能源汽车行业报告",
            text=(
                "新能源汽车市场销量保持增长，动力电池技术持续演进。"
                "行业竞争正在从单一产品转向供应链、软件与服务能力。"
            ),
            content_type="text/html",
            size_bytes=180,
            redirect_count=0,
        )


def create_task(client: TestClient) -> str:
    response = client.post(
        "/api/tasks",
        json={"topic": "人工智能产业分析", "report_length": 5000},
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_upload_text_source_parses_chunks_and_hides_storage_path(
    client: TestClient,
) -> None:
    task_id = create_task(client)
    text = (
        "第一部分介绍行业背景与市场规模。第二部分分析主要参与者和竞争格局。"
        "第三部分总结技术趋势、潜在风险以及企业实施建议。"
        "本段用于验证长文本可以被稳定切分并保留来源关系。"
    )

    response = client.post(
        f"/api/tasks/{task_id}/sources/files",
        files={"file": ("industry-notes.txt", text.encode("utf-8"), "text/plain")},
        data={"title": "行业研究笔记"},
    )

    assert response.status_code == 201
    source = response.json()
    assert source["source_type"] == "file"
    assert source["processing_status"] == "ready"
    assert source["original_filename"] == "industry-notes.txt"
    assert source["title"] == "行业研究笔记"
    assert source["content_hash"]
    assert source["chunk_count"] >= 2
    assert "file_path" not in source

    listed = client.get(f"/api/tasks/{task_id}/sources")
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == source["id"]
    assert listed.json()[0]["chunk_count"] == source["chunk_count"]

    chunks = client.get(f"/api/tasks/{task_id}/sources/{source['id']}/chunks")
    assert chunks.status_code == 200
    assert len(chunks.json()) == source["chunk_count"]
    assert chunks.json()[0]["source_id"] == source["id"]
    assert chunks.json()[0]["ordinal"] == 0
    assert "行业背景" in chunks.json()[0]["content"]

    events = client.get(f"/api/tasks/{task_id}/events").json()
    assert [event["event_type"] for event in events] == ["task.created", "source.added"]
    assert events[1]["payload"]["chunk_count"] == source["chunk_count"]


def test_duplicate_file_content_is_rejected(client: TestClient) -> None:
    task_id = create_task(client)
    content = "这是用于验证内容哈希去重的行业资料。".encode()
    files = {"file": ("first.txt", content, "text/plain")}

    assert client.post(f"/api/tasks/{task_id}/sources/files", files=files).status_code == 201
    duplicate = client.post(
        f"/api/tasks/{task_id}/sources/files",
        files={"file": ("renamed.txt", content, "text/plain")},
    )

    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_source"


def test_upload_rejects_unsupported_and_oversized_files(client: TestClient) -> None:
    task_id = create_task(client)

    unsupported = client.post(
        f"/api/tasks/{task_id}/sources/files",
        files={"file": ("payload.exe", b"not executable", "application/octet-stream")},
    )
    assert unsupported.status_code == 415
    assert unsupported.json()["error"]["code"] == "unsupported_file_type"

    oversized = client.post(
        f"/api/tasks/{task_id}/sources/files",
        files={"file": ("large.txt", b"a" * 300, "text/plain")},
    )
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "file_too_large"


def test_add_url_normalizes_and_rejects_duplicates(client: TestClient) -> None:
    task_id = create_task(client)

    response = client.post(
        f"/api/tasks/{task_id}/sources/urls",
        json={"url": "https://Example.com:443/reports?q=ai#section", "title": "报告"},
    )

    assert response.status_code == 201
    source = response.json()
    assert source["url"] == "https://example.com/reports?q=ai"
    assert source["processing_status"] == "pending"
    assert source["chunk_count"] == 0

    duplicate = client.post(
        f"/api/tasks/{task_id}/sources/urls",
        json={"url": "https://example.com/reports?q=ai"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_source"


def test_process_url_source_creates_searchable_chunks(client: TestClient) -> None:
    task_id = create_task(client)
    source = client.post(
        f"/api/tasks/{task_id}/sources/urls",
        json={"url": "https://example.com/industry-report"},
    ).json()
    client.app.state.web_fetcher = StubWebFetcher()

    response = client.post(
        f"/api/tasks/{task_id}/sources/{source['id']}/process"
    )

    assert response.status_code == 200
    processed = response.json()
    assert processed["processing_status"] == "ready"
    assert processed["title"] == "新能源汽车行业报告"
    assert processed["content_hash"]
    assert processed["chunk_count"] >= 1
    assert processed["size_bytes"] == 180

    chunks = client.get(
        f"/api/tasks/{task_id}/sources/{source['id']}/chunks"
    ).json()
    assert "新能源汽车市场" in chunks[0]["content"]

    repeated = client.post(
        f"/api/tasks/{task_id}/sources/{source['id']}/process"
    )
    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "source_processing_not_allowed"

    event_types = [
        event["event_type"]
        for event in client.get(f"/api/tasks/{task_id}/events").json()
    ]
    assert event_types == [
        "task.created",
        "source.added",
        "source.processing",
        "source.ready",
    ]


def test_add_url_rejects_loopback_address(client: TestClient) -> None:
    task_id = create_task(client)

    response = client.post(
        f"/api/tasks/{task_id}/sources/urls",
        json={"url": "http://127.0.0.1/private"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsafe_url"


def test_cancelled_task_rejects_new_sources(client: TestClient) -> None:
    task_id = create_task(client)
    assert client.post(f"/api/tasks/{task_id}/cancel").status_code == 200

    response = client.post(
        f"/api/tasks/{task_id}/sources/files",
        files={"file": ("notes.txt", "测试资料".encode(), "text/plain")},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "source_operation_not_allowed"


def test_source_chunks_are_scoped_to_the_owning_task(client: TestClient) -> None:
    first_task_id = create_task(client)
    second_task_id = create_task(client)
    source = client.post(
        f"/api/tasks/{first_task_id}/sources/files",
        files={"file": ("notes.txt", "行业证据资料".encode(), "text/plain")},
    ).json()

    response = client.get(
        f"/api/tasks/{second_task_id}/sources/{source['id']}/chunks"
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "source_not_found"
