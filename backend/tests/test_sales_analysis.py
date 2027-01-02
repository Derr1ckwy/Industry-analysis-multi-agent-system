import io
import sqlite3
from zipfile import ZipFile

from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import Settings
from app.db.database import Database
from app.domain.models import ReportEvidenceSnapshot, ReportVersion
from app.graph.sales_agents import matching_evidence
from app.services.trend_chart import render_trend_chart

ENGLISH_HEADER = "month,object,caliber,sales,unit,source_url,published_at"
CHINESE_HEADER = "统计月份,统计对象,统计口径,销量,单位,来源网址,发布时间"
OBJECT = "中国新能源汽车"
CALIBER = "批发销量（含出口）"


def create_sales_task(client: TestClient, month: str = "2025-03") -> dict:
    response = client.post(
        "/api/tasks",
        json={
            "report_month": month,
            "statistical_object": OBJECT,
            "statistical_caliber": CALIBER,
            "research_goal": "生成可复查的新能源汽车月度销量分析",
        },
    )
    assert response.status_code == 201
    return response.json()


def sales_csv(header: str = ENGLISH_HEADER) -> str:
    rows = [
        ("2024-01", "8"),
        ("2024-02", "7"),
        ("2024-03", "10"),
        ("2025-01", "9"),
        ("2025-02", "8"),
        ("2025-03", "12"),
    ]
    lines = [header]
    for month, value in rows:
        lines.append(
            f"{month},{OBJECT},{CALIBER},{value},万辆,https://example.com/nev/{month},2025-04-10"
        )
    return "\n".join(lines)


def import_sales(client: TestClient, task_id: str, content: str | None = None):
    return client.post(
        f"/api/tasks/{task_id}/sales-data",
        files={"file": ("sales.csv", (content or sales_csv()).encode(), "text/csv")},
    )


def wait_for_workflow(client: TestClient, task_id: str) -> dict:
    runner = client.app.state.workflow_runner
    with runner.lock:
        future = runner.futures.get(task_id)
    if future is not None:
        future.result(timeout=10)
    response = client.get(f"/api/tasks/{task_id}/workflow")
    assert response.status_code == 200
    return response.json()


def test_sales_import_normalizes_units_and_calculates_metrics(client: TestClient) -> None:
    task = create_sales_task(client)

    response = import_sales(client, task["id"])

    assert response.status_code == 201
    dataset = response.json()
    assert dataset["batch"]["status"] == "ready"
    assert dataset["batch"]["version"] == 1
    assert len(dataset["records"]) == 6
    assert dataset["records"][0]["sales_volume"] == 80000
    assert dataset["records"][0]["original_unit"] == "万辆"
    metrics = {item["metric_type"]: item for item in dataset["metrics"]}
    assert metrics["monthly"]["value"] == 120000
    assert metrics["mom"]["value"] == 50
    assert metrics["mom"]["base_period"] == "2025-02"
    assert metrics["yoy"]["value"] == 20
    assert metrics["yoy"]["base_period"] == "2024-03"
    assert metrics["ytd"]["value"] == 290000


def test_sales_import_accepts_chinese_headers(client: TestClient) -> None:
    task = create_sales_task(client)

    response = import_sales(client, task["id"], sales_csv(CHINESE_HEADER))

    assert response.status_code == 201
    assert response.json()["batch"]["status"] == "ready"


def test_sales_import_rejects_duplicate_negative_and_cross_caliber_rows(client: TestClient) -> None:
    task = create_sales_task(client)
    content = "\n".join(
        [
            ENGLISH_HEADER,
            f"2025-03,{OBJECT},{CALIBER},12,万辆,https://example.com/a,2025-04-10",
            f"2025-03,{OBJECT},{CALIBER},12,万辆,https://example.com/a,2025-04-10",
            f"2025-02,{OBJECT},零售销量（不含出口）,-1,辆,https://example.com/b,2025-03-10",
        ]
    )

    response = import_sales(client, task["id"], content)

    assert response.status_code == 201
    dataset = response.json()
    assert dataset["batch"]["status"] == "rejected"
    assert dataset["records"] == []
    assert dataset["metrics"] == []
    fields = {error["field"] for error in dataset["batch"]["validation_errors"]}
    assert {"month", "statistical_caliber", "sales"} <= fields
    assert client.post(f"/api/tasks/{task['id']}/start").status_code == 409


def test_sales_import_requires_report_month_and_detects_duplicate_batch(client: TestClient) -> None:
    task = create_sales_task(client)
    content = sales_csv().replace("2025-03", "2025-04")
    response = import_sales(client, task["id"], content)
    assert response.json()["batch"]["status"] == "rejected"
    assert any(
        "报告月份" in error["message"] for error in response.json()["batch"]["validation_errors"]
    )

    valid = import_sales(client, task["id"])
    assert valid.json()["batch"]["status"] == "ready"
    duplicate = import_sales(client, task["id"])
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_sales_data"


def test_missing_and_zero_bases_have_explicit_reasons(client: TestClient) -> None:
    task = create_sales_task(client, "2025-01")
    content = "\n".join(
        [
            ENGLISH_HEADER,
            f"2024-01,{OBJECT},{CALIBER},0,辆,https://example.com/zero,2024-02-10",
            f"2025-01,{OBJECT},{CALIBER},10000,辆,https://example.com/current,2025-02-10",
        ]
    )

    dataset = import_sales(client, task["id"], content).json()

    metrics = {item["metric_type"]: item for item in dataset["metrics"]}
    assert metrics["mom"]["status"] == "unavailable"
    assert "缺少上月" in metrics["mom"]["reason"]
    assert metrics["yoy"]["status"] == "unavailable"
    assert "销量为零" in metrics["yoy"]["reason"]
    assert metrics["ytd"]["value"] == 10000


def test_incomplete_year_marks_ytd_unavailable(client: TestClient) -> None:
    task = create_sales_task(client)
    content = "\n".join(
        line for line in sales_csv().splitlines() if not line.startswith("2025-02,")
    )

    dataset = import_sales(client, task["id"], content).json()

    ytd = next(item for item in dataset["metrics"] if item["metric_type"] == "ytd")
    assert ytd["status"] == "unavailable"
    assert "2025-02" in ytd["reason"]


def test_sales_workflow_generates_fixed_report_with_metric_and_text_evidence(
    client: TestClient,
) -> None:
    task = create_sales_task(client)
    import_sales(client, task["id"])
    source = client.post(
        f"/api/tasks/{task['id']}/sources/files",
        files={
            "file": (
                "background.txt",
                "充电基础设施资料仅作为背景，不能单独证明销量变化的因果关系。".encode(),
                "text/plain",
            )
        },
    )
    assert source.status_code == 201

    started = client.post(f"/api/tasks/{task['id']}/start")
    assert started.status_code == 202
    workflow = wait_for_workflow(client, task["id"])

    assert workflow["status"] == "waiting_human"
    assert [item["title"] for item in workflow["outline"]] == [
        "数据口径与来源",
        "当月销量概况",
        "同比环比及变化趋势",
        "国内销量与出口",
        "政策与产业环境",
        "解释与局限",
        "参考来源",
    ]
    assert workflow["sales_batch_id"]
    assert len(workflow["sales_metrics"]) == 4
    assert len(workflow["sales_trend"]) == 6
    draft = workflow["draft_markdown"]
    assert "| 当月销量 [M:monthly] | 120,000辆 |" in draft
    assert "| 环比 [M:mom] | 50% |" in draft
    assert "| 同比 [M:yoy] | 20% |" in draft
    assert "| 年内累计 [M:ytd] | 290,000辆 |" in draft
    assert "[1]" in draft
    assert workflow["citation_review"]["passed"] is True
    assert workflow["citation_review"]["metric_citation_coverage"] == 1.0

    reports = client.get(f"/api/tasks/{task['id']}/reports").json()
    assert reports[0]["sales_batch_id"] == workflow["sales_batch_id"]
    assert (
        reports[0]["trend_chart_url"]
        == f"/api/tasks/{task['id']}/reports/{reports[0]['id']}/trend-chart"
    )
    chart = client.get(reports[0]["trend_chart_url"])
    assert chart.status_code == 200
    assert chart.headers["content-type"].startswith("image/png")
    assert chart.content.startswith(b"\x89PNG")
    with client.app.state.database.session() as session:
        report = session.get(ReportVersion, reports[0]["id"])
        snapshot = session.get(ReportEvidenceSnapshot, report.id)
        assert len(snapshot.sales_metrics) == 4
        assert len(snapshot.sales_trend) == 6

    exported = client.post(
        f"/api/tasks/{task['id']}/reports/{report.id}/exports", json={"format": "md"}
    )
    assert exported.status_code == 201
    download = client.get(exported.json()["download_url"])
    assert "本版本指标快照" in download.text
    assert "2025-03" in download.text

    docx_export = client.post(
        f"/api/tasks/{task['id']}/reports/{report.id}/exports", json={"format": "docx"}
    )
    assert docx_export.status_code == 201
    docx_download = client.get(docx_export.json()["download_url"])
    with ZipFile(io.BytesIO(docx_download.content)) as archive:
        assert any(name.startswith("word/media/") for name in archive.namelist())


def test_sales_data_is_isolated_by_task(client: TestClient) -> None:
    first = create_sales_task(client)
    second = create_sales_task(client)
    import_sales(client, first["id"])

    first_data = client.get(f"/api/tasks/{first['id']}/sales-data").json()
    second_data = client.get(f"/api/tasks/{second['id']}/sales-data").json()

    assert first_data["batch"]["task_id"] == first["id"]
    assert second_data == {"records": [], "metrics": []}


def test_legacy_sqlite_schema_is_upgraded_without_losing_data(tmp_path) -> None:
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE research_tasks (id VARCHAR(36) PRIMARY KEY, topic VARCHAR(200) NOT NULL);
            INSERT INTO research_tasks (id, topic) VALUES ('legacy-task', '旧课题任务');
            CREATE TABLE report_versions (id VARCHAR(36) PRIMARY KEY);
            CREATE TABLE report_evidence_snapshots (
                report_version_id VARCHAR(36) PRIMARY KEY,
                items JSON NOT NULL
            );
            """
        )
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{path.as_posix()}",
        storage_dir=tmp_path,
        workflow_checkpoint_path=tmp_path / "checkpoint.sqlite",
    )
    database = Database(settings.database_url)

    database.create_schema()

    with sqlite3.connect(path) as connection:
        task = connection.execute(
            "SELECT topic FROM research_tasks WHERE id = 'legacy-task'"
        ).fetchone()
        task_columns = {row[1] for row in connection.execute("PRAGMA table_info(research_tasks)")}
        report_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(report_versions)")
        }
        migration_version = connection.execute(
            "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
        ).fetchone()
        snapshot_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(report_evidence_snapshots)")
        }
    assert "trend_chart_path" in report_columns
    assert "topic_metrics" in snapshot_columns
    assert migration_version == ("0004_topic_metrics",)
    assert task == ("旧课题任务",)
    assert {"report_month", "statistical_object", "statistical_caliber"} <= task_columns
    assert "sales_batch_id" in report_columns
    assert {"sales_metrics", "sales_trend"} <= snapshot_columns
    database.dispose()


def test_matching_evidence_deduplicates_sources() -> None:
    items = [
        {
            "source_id": "source-1",
            "source_title": "月报",
            "quote": "国内销量和出口数据",
            "citation_id": 1,
        },
        {
            "source_id": "source-1",
            "source_title": "月报",
            "quote": "出口继续增长",
            "citation_id": 2,
        },
        {"source_id": "source-2", "source_title": "政策", "quote": "购置税政策", "citation_id": 3},
    ]

    result = matching_evidence(items, ("出口", "购置税"))

    assert [item["source_id"] for item in result] == ["source-1", "source-2"]


def test_trend_chart_adds_domestic_and_export_panel(tmp_path) -> None:
    records = [
        {"month": "2026-02", "sales_volume": 765000},
        {"month": "2026-03", "sales_volume": 1252000},
    ]
    topics = [
        {"topic": "domestic_sales", "month": "2026-03", "value": 882000},
        {"topic": "export_sales", "month": "2026-03", "value": 371000},
    ]

    relative = render_trend_chart(tmp_path, "task-1", "report-1", records, topic_metrics=topics)

    with Image.open(tmp_path / relative) as image:
        assert image.size == (1200, 1100)
