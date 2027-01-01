from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from test_workflow_api import background_settings, create_task, start_and_wait, wait_for_workflow

from app.domain.models import Artifact, ReportEvidenceSnapshot, utc_now
from app.graph.agents import DeterministicAgentSuite
from app.main import create_app
from app.repositories.workflow_repository import WorkflowRepository
from app.services.report_document import ReportDocument, render_docx, render_markdown


def report_path(task_id, report_id):
    return f"/api/tasks/{task_id}/reports/{report_id}/exports"


def run_with_evidence(client):
    task = create_task(client)
    response = client.post(
        f"/api/tasks/{task['id']}/sources/files",
        files={
            "file": (
                "industry.txt",
                "工业机器人行业规模增长，样本产量100单位。".encode(),
                "text/plain",
            )
        },
    )
    assert response.status_code == 201
    state = start_and_wait(client, task["id"])
    assert state["evidence_items"]
    report = client.get(f"/api/tasks/{task['id']}/reports").json()[0]
    return task, report, state


def export(client, task, report, format="md"):
    response = client.post(report_path(task["id"], report["id"]), json={"format": format})
    assert response.status_code == 201, response.text
    artifact = response.json()
    download = client.get(artifact["download_url"])
    assert download.status_code == 200
    assert sha256(download.content).hexdigest() == artifact["sha256"]
    assert len(download.content) == artifact["size_bytes"]
    assert download.headers["x-content-type-options"] == "nosniff"
    assert download.headers["cache-control"] == "no-store"
    assert download.headers["content-disposition"].startswith("attachment;")
    return artifact, download


def test_export_preserves_body_version_and_evidence_without_approving(client):
    task, report, state = run_with_evidence(client)
    artifact, download = export(client, task, report)
    assert report["content_md"] in download.text
    assert "V1 · 草稿 待人工审核" in download.text
    assert state["evidence_items"][0]["quote"] in download.text
    assert state["evidence_items"][0]["chunk_id"] in download.text
    assert artifact["report_status"] == "draft"
    assert client.get(f"/api/tasks/{task['id']}").json()["status"] == "waiting_human"
    assert "path" not in artifact


def test_published_export_does_not_reuse_draft_labels(client):
    task, report, _ = run_with_evidence(client)
    draft, original = export(client, task, report)
    assert (
        client.post(
            f"/api/tasks/{task['id']}/reviews",
            json={"action": "approve", "expected_report_id": report["id"]},
        ).status_code
        == 202
    )
    assert wait_for_workflow(client, task["id"])["status"] == "completed"
    published, download = export(client, task, report)
    assert published["id"] != draft["id"]
    assert published["report_status"] == "published"
    assert "V1 · 已发布" in download.text
    assert client.get(draft["download_url"]).content == original.content


def test_evidence_snapshots_survive_live_state_changes_and_human_edits(client):
    task, report, state = run_with_evidence(client)
    evidence = state["evidence_items"][0]
    changed = [{**evidence, "quote": "新版来源摘录，与原证据不同"}]
    graph = client.app.state.workflow_graph
    graph.update_state({"configurable": {"thread_id": task["id"]}}, {"evidence_items": changed})
    _, download = export(client, task, report)
    assert "新版来源摘录" not in download.text
    edited = "# 人工修订报告\n\n新版本正文 [1]"
    client.post(
        f"/api/tasks/{task['id']}/reviews",
        json={"action": "approve", "edited_content": edited, "expected_report_id": report["id"]},
    )
    assert wait_for_workflow(client, task["id"])["status"] == "completed"
    latest = client.get(f"/api/tasks/{task['id']}/reports").json()[0]
    assert latest["version"] == 2
    assert latest["created_by"] == "human"
    _, exported = export(client, task, latest, "docx")
    document = Document(BytesIO(exported.content))
    text = "\n".join(p.text for p in document.paragraphs)
    assert "新版来源摘录" in text
    assert "V2 · 已发布" in text
    with client.app.state.database.session() as session:
        assert (
            session.get(ReportEvidenceSnapshot, report["id"]).items[0]["quote"] == evidence["quote"]
        )
        assert session.get(ReportEvidenceSnapshot, latest["id"]).items == changed


def test_task_report_and_artifact_are_scoped_and_formats_validated(client):
    task, report, _ = run_with_evidence(client)
    other = create_task(client)
    start_and_wait(client, other["id"])
    other_report = client.get(f"/api/tasks/{other['id']}/reports").json()[0]
    artifact, _ = export(client, task, report)
    assert (
        client.post(report_path(other["id"], report["id"]), json={"format": "md"}).status_code
        == 404
    )
    wrong = report_path(other["id"], other_report["id"]) + f"/{artifact['id']}/download"
    assert client.get(wrong).status_code == 404
    assert (
        client.post(report_path(task["id"], report["id"]), json={"format": "pdf"}).status_code
        == 422
    )
    assert (
        client.get(report_path(task["id"], report["id"]) + "/missing/download").status_code == 404
    )


@pytest.mark.parametrize("damage", ["missing", "corrupt", "outside"])
def test_download_rejects_missing_tampered_or_outside_files(client, tmp_path, damage):
    task, report, _ = run_with_evidence(client)
    artifact, _ = export(client, task, report)
    with client.app.state.database.session() as session:
        record = session.get(Artifact, artifact["id"])
        path = Path(record.path)
        if damage == "missing":
            path.unlink()
        elif damage == "corrupt":
            path.write_bytes(b"tampered")
        else:
            outside = tmp_path / "outside.md"
            outside.write_bytes(path.read_bytes())
            record.path = str(outside)
            session.commit()
    response = client.get(artifact["download_url"])
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "export_unavailable"
    assert "outside.md" not in response.text
    # Generate a new artifact rather than repairing or overwriting history.
    new, _ = export(client, task, report)
    assert new["id"] != artifact["id"]


def test_legacy_report_without_snapshot_does_not_borrow_latest_evidence(client):
    task, _, _ = run_with_evidence(client)
    with client.app.state.database.session() as session:
        report = WorkflowRepository(session).add_report(
            task_id=task["id"],
            content_md="# 历史正文\n\n结论 [9]",
            created_by="workflow",
            status="draft",
        )
        session.commit()
        report_id = report.id
    _, download = export(client, task, {"id": report_id})
    assert "未保存证据快照" in download.text
    assert "结论 [9]" in download.text
    assert "证据摘录" not in download.text


def test_failed_commit_cleans_only_new_export_files(client, monkeypatch):
    task, report, _ = run_with_evidence(client)
    original, download = export(client, task, report)
    root = client.app.state.settings.storage_dir / "exports"
    existing = set(root.rglob("*.*"))
    with monkeypatch.context() as patch:
        patch.setattr(
            Session, "commit", lambda self: (_ for _ in ()).throw(SQLAlchemyError("private path"))
        )
        response = client.post(report_path(task["id"], report["id"]), json={"format": "md"})
        assert response.status_code == 503
        assert "private path" not in response.text
    assert set(root.rglob("*.*")) == existing
    assert client.get(original["download_url"]).content == download.content
    with client.app.state.database.session() as session:
        assert session.scalar(select(func.count()).select_from(Artifact)) == 1


def mixed_document():
    return ReportDocument(
        topic="行业研究导出验收",
        version=3,
        status="draft",
        report_id="synthetic-report-3",
        created_at=utc_now(),
        exported_at=utc_now(),
        content_md=(
            "# 新能源汽车行业研究报告\n\n本报告讨论演示样本的行业变化。\n\n"
            "## 市场规模与趋势\n\n正文 **重点** 与 *假设*，引用 [1]。\n\n"
            "| 年份 | 观察 |\n| --- | --- |\n| 2026 | 仅为演示样本，不代表真实统计 |\n\n"
            "3. 第一项\n4. 第二项\n   - 嵌套要点\n\n> 需要人工核对事实。\n\n"
            "```python\nvalue = 100\n```\n\n"
            "[公开网页](https://example.com/report)\n\n"
            "![外部图片](https://example.com/never-fetch.png)\n\n"
            "<script>alert('unsafe')</script>\n\n控制字符\x01仍保留可读文字。"
        ),
        evidence=[
            {
                "citation_id": 1,
                "source_title": "演示资料",
                "source_id": "source-1",
                "chunk_id": "chunk-1",
                "ordinal": 0,
                "page_no": 2,
                "url": "https://example.com/report",
                "quote": "演示样本摘录，不是真实行业统计。",
            }
        ],
    )


def test_docx_structure_styles_markdown_and_inert_external_content():
    report = mixed_document()
    output = render_docx(report)
    document = Document(BytesIO(output))
    text = "\n".join(p.text for p in document.paragraphs)
    assert document.paragraphs[0].style.name == "Title"
    assert text.count("新能源汽车行业研究报告") == 1
    assert "重点" in text and "3. 第一项" in text and "4. 第二项" in text
    assert "• 嵌套要点" in text and "value = 100" in text
    assert "导出未嵌入" in text and "<script>" in text
    assert "第 2 页" in text and "chunk-1" in text
    assert "\x01" not in text
    assert document.tables[0].cell(1, 1).text == "仅为演示样本，不代表真实统计"
    with ZipFile(BytesIO(output)) as archive:
        xml = archive.read("word/document.xml").decode()
        assert "tblHeader" in xml and "D9D9D9" in xml
        assert 'w:hRule="exact"' not in xml
        assert not any(name.startswith("word/media/") for name in archive.namelist())
        assert b'TargetMode="External"' not in archive.read("word/_rels/document.xml.rels")
    assert report.content_md in render_markdown(report).decode()


def test_no_h1_empty_evidence_and_heading_safety():
    report = mixed_document()
    from dataclasses import replace

    output = render_docx(
        replace(report, content_md="无一级标题正文\n\n---\n\n###### 六级标题", evidence=[])
    )
    document = Document(BytesIO(output))
    assert document.paragraphs[0].text == report.topic
    assert "此版本未记录证据条目。" in [p.text for p in document.paragraphs]


def test_long_report_title_preserves_body_and_valid_core_properties():
    from dataclasses import replace

    title = "行业研究" * 100
    report = replace(mixed_document(), content_md=f"# {title}\n\n正文")
    document = Document(BytesIO(render_docx(report)))
    assert document.paragraphs[0].text == title
    assert document.core_properties.title == title[:255]
    assert document.core_properties.created.date() == report.created_at.date()


def test_draft_evidence_is_persisted_before_a_later_node_failure(tmp_path):
    class FailingVerifier(DeterministicAgentSuite):
        def research(self, state):
            return [
                {
                    "citation_id": 1,
                    "source_id": "original-source",
                    "chunk_id": "original-chunk",
                    "quote": "节点失败前的原证据",
                }
            ]

        def verify(self, state):
            raise RuntimeError("simulated verification failure")

    with TestClient(create_app(background_settings(tmp_path), FailingVerifier())) as client:
        task = create_task(client)
        assert start_and_wait(client, task["id"])["status"] == "failed"
        report = client.get(f"/api/tasks/{task['id']}/reports").json()[0]
        _, download = export(client, task, report)
        assert "节点失败前的原证据" in download.text
        with client.app.state.database.session() as session:
            snapshot = session.get(ReportEvidenceSnapshot, report["id"])
            assert snapshot.items[0]["chunk_id"] == "original-chunk"
