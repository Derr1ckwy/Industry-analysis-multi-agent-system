from hashlib import sha256

import pytest
from sqlalchemy import func, select
from test_workflow_api import create_task, start_and_wait, wait_for_workflow

from app.domain.models import ReportVersion, Review, TaskEvent
from app.repositories.workflow_repository import WorkflowRepository
from app.services.report_diff import MAX_CHARACTERS, MAX_LINES, compare_lines, normalize


def add_version(client, task_id, content, status="draft", created_by="workflow"):
    with client.app.state.database.session() as session:
        report = WorkflowRepository(session).add_report(
            task_id=task_id,
            content_md=content,
            status=status,
            created_by=created_by,
        )
        session.commit()
        return report.id


def diff_url(task_id, report_id):
    return f"/api/tasks/{task_id}/reports/{report_id}/diff"


def test_default_diff_uses_previous_saved_version_and_does_not_mutate(client):
    task = create_task(client)
    first = add_version(client, task["id"], "# 行业报告\n\n旧结论 [1]\n保留内容\n")
    second = add_version(
        client, task["id"], "# 行业报告\n\n新结论 [1]\n保留内容\n", created_by="human"
    )
    with client.app.state.database.session() as session:
        before = [
            session.scalar(select(func.count()).select_from(model))
            for model in (ReportVersion, Review, TaskEvent)
        ]
    response = client.get(diff_url(task["id"], second))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["base"]["id"] == first
    assert data["target"]["id"] == second
    assert data["target"]["created_by"] == "human"
    assert data["has_changes"] is True
    assert (data["added_lines"], data["removed_lines"], data["unchanged_lines"]) == (1, 1, 3)
    removed = [row for h in data["hunks"] for row in h["lines"] if row["kind"] == "removed"]
    assert removed == [{"kind": "removed", "old_line": 3, "new_line": None, "text": "旧结论 [1]"}]
    assert "content_md" not in data["target"]
    assert client.get(f"/api/tasks/{task['id']}").json()["status"] == "created"
    with client.app.state.database.session() as session:
        after = [
            session.scalar(select(func.count()).select_from(model))
            for model in (ReportVersion, Review, TaskEvent)
        ]
    assert after == before


def test_first_version_has_no_base_and_explicit_earlier_base_is_supported(client):
    task = create_task(client)
    first = add_version(client, task["id"], "版本一")
    add_version(client, task["id"], "版本二")
    third = add_version(client, task["id"], "版本三")
    data = client.get(diff_url(task["id"], first)).json()
    assert data["base"] is None
    assert data["hunks"] == [] and data["has_changes"] is False
    data = client.get(diff_url(task["id"], third), params={"base_report_id": first}).json()
    assert data["base"]["version"] == 1 and data["target"]["version"] == 3


def test_comparison_rejects_foreign_missing_and_reversed_versions(client):
    task, other = create_task(client), create_task(client)
    first = add_version(client, task["id"], "旧版")
    second = add_version(client, task["id"], "新版")
    foreign = add_version(client, other["id"], "私有对照内容")
    url = diff_url(task["id"], second)
    assert client.get(diff_url("missing", second)).status_code == 404
    assert client.get(diff_url(task["id"], foreign)).status_code == 404
    assert client.get(diff_url(task["id"], "missing")).status_code == 404
    response = client.get(url, params={"base_report_id": foreign})
    assert response.status_code == 404 and "私有对照内容" not in response.text
    assert client.get(url, params={"base_report_id": "missing"}).status_code == 404
    assert client.get(url, params={"base_report_id": second}).status_code == 422
    assert (
        client.get(diff_url(task["id"], first), params={"base_report_id": second}).status_code
        == 422
    )
    for context in (-1, 11, "invalid"):
        assert client.get(url, params={"context": context}).status_code == 422
    assert client.get(url, params={"base_report_id": ""}).status_code == 422


@pytest.mark.parametrize(
    "old,new,added,removed",
    [
        ("", "新增\n", 1, 0),
        ("删除\n", "", 0, 1),
        ("保留\n\n原值", "保留\n\n新值\n", 1, 1),
        ("结论 [1]", "结论 [2]", 1, 1),
    ],
)
def test_diff_rows_reconstruct_exact_normalized_content(old, new, added, removed):
    hunks, actual_added, actual_removed, _ = compare_lines(old, new, 10)
    rows = [line for hunk in hunks for line in hunk.lines]

    def rebuild(side):
        text = "\n".join(line.text for line in rows if getattr(line, side) is not None)
        original = old if side == "old_line" else new
        return text + ("\n" if original.endswith("\n") else "")

    assert rebuild("old_line") == old
    assert rebuild("new_line") == new
    assert (actual_added, actual_removed) == (added, removed)
    if not old:
        assert hunks[0].old_start == 0 and hunks[0].old_count == 0
    if not new:
        assert hunks[0].new_start == 0 and hunks[0].new_count == 0


def test_separate_hunks_context_and_whitespace_are_not_silently_ignored():
    before = [f"第 {index} 行" for index in range(20)]
    after = before.copy()
    after[1] = "第 1 行 "
    after[18] = "修改后的第 18 行"
    hunks, added, removed, unchanged = compare_lines("\n".join(before), "\n".join(after), 1)
    assert len(hunks) == 2
    assert (added, removed, unchanged) == (2, 2, 18)
    assert (hunks[0].old_start, hunks[0].old_count, hunks[0].new_start, hunks[0].new_count) == (
        1,
        3,
        1,
        3,
    )
    zero, *_ = compare_lines("\n".join(before), "\n".join(after), 0)
    assert all(row.kind != "context" for h in zero for row in h.lines)


def test_normalizes_crlf_but_reports_final_newline_change_and_identical_body(client):
    task = create_task(client)
    add_version(client, task["id"], "正文\r\n下一行\r\n")
    same = add_version(client, task["id"], "正文\n下一行\n", status="published")
    data = client.get(diff_url(task["id"], same)).json()
    assert data["has_changes"] is False and data["hunks"] == []
    assert data["unchanged_lines"] == 2
    last = add_version(client, task["id"], "正文\n下一行")
    data = client.get(diff_url(task["id"], last)).json()
    assert data["has_changes"] is True and data["hunks"] == []
    assert data["base_ends_with_newline"] and not data["target_ends_with_newline"]
    assert normalize("a\rb\r\n") == "a\nb\n"


@pytest.mark.parametrize(
    "content",
    ["行\n" * (MAX_LINES + 1), "字" * MAX_CHARACTERS],
    ids=["line-limit", "character-limit"],
)
def test_oversized_comparison_returns_recoverable_error_without_content(client, content):
    task = create_task(client)
    add_version(client, task["id"], "原文")
    target = add_version(client, task["id"], content)
    response = client.get(diff_url(task["id"], target))
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "report_comparison_too_large"
    assert content not in response.text


def test_repetitive_input_is_bounded_and_small_edits_in_long_reports_still_work():
    from app.core.errors import DomainError

    with pytest.raises(DomainError) as error:
        compare_lines("\n".join(["a", "b"] * 800), "\n".join(["b", "a"] * 800), 3)
    assert error.value.code == "report_comparison_too_large"
    original = [str(i) for i in range(MAX_LINES)]
    changed = original.copy()
    changed[1000] = "局部修改"
    hunks, added, removed, unchanged = compare_lines("\n".join(original), "\n".join(changed), 3)
    assert (added, removed, unchanged) == (1, 1, MAX_LINES - 1)
    assert len(hunks) == 1 and len(hunks[0].lines) == 8


def test_workflow_revision_diff_preserves_export_and_review_behavior(client):
    task = create_task(client)
    state = start_and_wait(client, task["id"])
    original = client.get(f"/api/tasks/{task['id']}/reports").json()[0]
    edited = state["draft_markdown"] + "\n\n## 人工补充\n已核对限制条件。"
    client.post(
        f"/api/tasks/{task['id']}/reviews",
        json={"action": "approve", "edited_content": edited, "expected_report_id": original["id"]},
    )
    assert wait_for_workflow(client, task["id"])["status"] == "completed"
    published = client.get(f"/api/tasks/{task['id']}/reports").json()[0]
    data = client.get(diff_url(task["id"], published["id"])).json()
    assert data["base"]["id"] == original["id"] and data["target"]["status"] == "published"
    assert any(
        row["text"] == "## 人工补充"
        for h in data["hunks"]
        for row in h["lines"]
        if row["kind"] == "added"
    )
    artifact = client.post(
        f"/api/tasks/{task['id']}/reports/{published['id']}/exports", json={"format": "md"}
    ).json()
    download = client.get(artifact["download_url"])
    assert sha256(download.content).hexdigest() == artifact["sha256"]
    assert edited in download.text
