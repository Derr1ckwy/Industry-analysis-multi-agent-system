import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import DomainError
from app.db.database import Database
from app.domain.models import ResearchTask, Source
from app.repositories.source_repository import SourceRepository
from app.services.public_sales import (
    CaamSiteSearchClient,
    PublicSalesCollector,
    SearchResult,
)
from app.services.url_safety import URLSafetyValidator
from app.services.web_ingestion import FetchedWebDocument

OBJECT = "中国新能源汽车"
CALIBER = "批发销量（含出口）"
VALUES = {"2025-01": 9, "2025-02": 8, "2025-03": 12, "2024-03": 10}


class FakeSearchClient:
    def __init__(self, include_evil: bool = False, values: dict | None = None) -> None:
        self.include_evil = include_evil
        self.values = dict(VALUES if values is None else values)

    def search(self, query: str, limit: int) -> list[SearchResult]:
        match = re.search(r"(20\d{2})年(\d{1,2})月", query)
        key = f"{match.group(1)}-{int(match.group(2)):02d}"
        if key not in self.values:
            return []
        results = []
        if self.include_evil:
            results.append(SearchResult(title="非授权来源", url="https://evil.example/page"))
        results.append(SearchResult(title=f"{key} 销量", url=f"https://www.caam.org.cn/{key}"))
        return results


class FakeWebFetcher:
    def __init__(self, values: dict | None = None) -> None:
        self.values = dict(VALUES if values is None else values)
        self.urls: list[str] = []

    def fetch(self, url: str) -> FetchedWebDocument:
        self.urls.append(url)
        key = urlsplit(url).path.rsplit("/", 1)[-1]
        if key == "5236308.html":
            text = "发布时间：2023-12-12 来源：工信部装备工业一司。减免车辆购置税政策解读。"
            return FetchedWebDocument(
                url,
                "新能源汽车购置税技术要求解读",
                text,
                "text/html",
                len(text),
                0,
                '<div class="article-body"><p>政策原文</p></div>',
            )
        if key == "sales.csv":
            text = (
                "month,object,caliber,sales,unit,source_url,published_at\n"
                f"2025-01,{OBJECT},{CALIBER},9,万辆,https://example.com/2025-01,2025-02-10\n"
                f"2024-01,{OBJECT},{CALIBER},8,万辆,https://example.com/2024-01,2024-02-10"
            )
            return FetchedWebDocument(url, None, text, "text/csv", len(text), 0)
        year, month = key.split("-")
        value = self.values[key]
        text = (
            f"{year}年{int(month)}月汽车工业经济运行情况\n"
            f"新能源汽车销量达到{value}万辆\n发布时间：{year}-04-10"
        )
        return FetchedWebDocument(
            url, f"{year}年{int(month)}月报告", text, "text/html", len(text), 0
        )


def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{(tmp_path / 'public.db').as_posix()}",
        storage_dir=tmp_path / "storage",
        workflow_checkpoint_path=tmp_path / "checkpoint.sqlite",
        public_sales_delay_seconds=0,
        public_sales_history_months=3,
    )


def collector(settings: Settings, database: Database, fetcher: FakeWebFetcher, values=None):
    return PublicSalesCollector(
        settings,
        database.session_factory,
        URLSafetyValidator(),
        fetcher,
        FakeSearchClient(include_evil=True, values=values),
    )


def add_task(database: Database) -> None:
    with database.session() as session:
        session.add(
            ResearchTask(
                id="task-1",
                topic="2025-03 中国新能源汽车销量分析",
                report_month="2025-03",
                statistical_object=OBJECT,
                statistical_caliber=CALIBER,
            )
        )
        session.commit()


def test_caam_collection_generates_sales_batch_and_metrics(tmp_path: Path) -> None:
    settings_ = settings(tmp_path)
    database = Database(settings_.database_url)
    database.create_schema()
    add_task(database)
    fetcher = FakeWebFetcher()

    result = collector(settings_, database, fetcher).collect("task-1")

    assert result["batch"].status == "ready"
    assert len(result["records"]) == 4
    assert result["collection"] == {
        "mode": "caam_crawl",
        "collected_records": 4,
        "warnings": [],
        "sources": [
            "https://www.caam.org.cn/2025-01",
            "https://www.caam.org.cn/2025-02",
            "https://www.caam.org.cn/2025-03",
            "https://www.caam.org.cn/2024-03",
        ],
        "topic_metrics": [],
        "evidence_sources": [
            {
                "title": "新能源汽车购置税技术要求解读",
                "url": "https://www.caam.org.cn/article/2023/12/5236308.html?from=home",
                "source_id": result["collection"]["evidence_sources"][0]["source_id"],
                "type": "policy",
            }
        ],
    }
    metrics = {metric.metric_type: metric for metric in result["metrics"]}
    assert metrics["monthly"].value == 120000
    assert metrics["mom"].value == 50
    assert metrics["yoy"].value == 20
    assert metrics["ytd"].value == 290000
    assert "https://evil.example/page" not in fetcher.urls
    database.dispose()


def test_missing_history_is_warned_without_fabricating_values(tmp_path: Path) -> None:
    settings_ = settings(tmp_path)
    database = Database(settings_.database_url)
    database.create_schema()
    add_task(database)
    values = {key: value for key, value in VALUES.items() if key != "2024-03"}
    fetcher = FakeWebFetcher(values)
    result = PublicSalesCollector(
        settings_,
        database.session_factory,
        URLSafetyValidator(),
        fetcher,
        FakeSearchClient(values=values),
    ).collect("task-1")

    assert result["batch"].status == "ready"
    assert len(result["records"]) == 3
    assert "2024-03" in result["collection"]["warnings"][0]
    metrics = {metric.metric_type: metric for metric in result["metrics"]}
    assert metrics["yoy"].status == "unavailable"
    database.dispose()


def test_missing_target_month_is_rejected(tmp_path: Path) -> None:
    settings_ = settings(tmp_path)
    database = Database(settings_.database_url)
    database.create_schema()
    add_task(database)
    values = {key: value for key, value in VALUES.items() if key != "2025-03"}
    with pytest.raises(DomainError) as error:
        collector(settings_, database, FakeWebFetcher(values), values).collect("task-1")

    assert error.value.code == "auto_sales_collection_failed"
    database.dispose()


def test_public_csv_dataset_uses_same_validation_pipeline(tmp_path: Path) -> None:
    settings_ = settings(tmp_path)
    settings_.public_sales_dataset_url = "https://example.com/sales.csv"
    database = Database(settings_.database_url)
    database.create_schema()
    with database.session() as session:
        session.add(
            ResearchTask(
                id="task-1",
                topic="2025-01 中国新能源汽车销量分析",
                report_month="2025-01",
                statistical_object=OBJECT,
                statistical_caliber=CALIBER,
            )
        )
        session.commit()

    result = PublicSalesCollector(
        settings_,
        database.session_factory,
        URLSafetyValidator(),
        FakeWebFetcher(),
        FakeSearchClient(),
    ).collect("task-1")

    assert result["batch"].status == "ready"
    assert len(result["records"]) == 2
    assert result["collection"]["mode"] == "public_dataset"
    assert result["collection"]["sources"] == ["https://example.com/sales.csv"]
    database.dispose()


def test_collect_endpoint_returns_sources_and_collection_metadata(client: TestClient) -> None:
    client.post(
        "/api/tasks",
        json={
            "report_month": "2025-03",
            "statistical_object": OBJECT,
            "statistical_caliber": CALIBER,
        },
    ).json()
    settings_ = client.app.state.settings
    database = client.app.state.database
    with database.session() as session:
        session.add(
            ResearchTask(
                id="task-1",
                topic="2025-03 中国新能源汽车销量分析",
                report_month="2025-03",
                statistical_object=OBJECT,
                statistical_caliber=CALIBER,
            )
        )
        session.commit()
    client.app.state.sales_collector = PublicSalesCollector(
        settings_,
        database.session_factory,
        URLSafetyValidator(),
        FakeWebFetcher(),
        FakeSearchClient(),
    )

    response = client.post("/api/tasks/task-1/sales-data/collect")

    assert response.status_code == 201
    body = response.json()
    assert body["batch"]["status"] == "ready"
    assert body["collection"]["mode"] == "caam_crawl"
    assert body["collection"]["collected_records"] == 4
    assert len(body["metrics"]) == 4
    refreshed = client.get("/api/tasks/task-1/sales-data").json()
    assert refreshed["collection"]["mode"] == "caam_crawl"
    assert refreshed["collection"]["collected_records"] == 4


def test_caam_site_search_reads_official_statistics_index() -> None:
    class IndexFetcher:
        def fetch(self, url: str) -> FetchedWebDocument:
            html = (
                '<ul><li><a href="../../article/2026/04/5237213.html">'
                "2026年3月新能源汽车产销情况简析</a>"
                '<time datetime="2026-04-08">2026年4月8日</time></li>'
                '<li><a href="../../article/2026/03/5237207.html">'
                "2026年2月新能源汽车产销情况简析</a>"
                '<time datetime="2026-03-08">2026年3月8日</time></li></ul>'
            )
            return FetchedWebDocument(
                final_url=url,
                title="统计数据",
                text="新能源汽车产销情况简析",
                content_type="text/html",
                size_bytes=len(html),
                redirect_count=0,
                html=html,
            )

    results = CaamSiteSearchClient(IndexFetcher(), 1).search(
        "site:caam.org.cn 2026年3月 新能源汽车 销量", 5
    )

    assert len(results) == 1
    assert results[0].title == "2026年3月新能源汽车产销情况简析"
    assert results[0].url == "https://www.caam.org.cn/article/2026/04/5237213.html"
    assert results[0].published_at == "2026-04-08"


def test_image_article_uses_local_ocr_and_preserves_source(tmp_path: Path) -> None:
    class FakeOCR:
        def __call__(self, _path):
            return self

        txts = [
            "2026年3月新能源汽车产销情况简析",
            "2026年3月，新能源汽车产销分别完成123.1万辆和125.2万\n辆，销量同比增长1.2%。",
            "2026年1-3月，新能源汽车国内销量200.6万辆，同比下降23.8%。",
            "2026年3月，新能源汽车国内销量88.2万辆，环比增长82.4%。",
            "2026年3月，新能源汽车出口37.1万辆，环比增长31.6%。",
        ]

    settings_ = settings(tmp_path)
    database = Database(settings_.database_url)
    database.create_schema()
    add_task(database)
    requested_urls = []

    def fetch_image(url: str) -> Path:
        requested_urls.append(url)
        return tmp_path / "report.png"

    collector = PublicSalesCollector(
        settings_,
        database.session_factory,
        URLSafetyValidator(),
        FakeWebFetcher(),
        FakeSearchClient(),
        ocr_engine=FakeOCR(),
        image_fetcher=fetch_image,
    )
    document = FetchedWebDocument(
        final_url="https://www.caam.org.cn/article/2026/04/5237213.html",
        title="2026年3月新能源汽车产销情况简析",
        text="发布时间：2026-04-08",
        content_type="text/html",
        size_bytes=100,
        redirect_count=0,
        html=(
            '<img src="/assets/logo.png"><div class="article-body">'
            '<p><img src="/2026/07/report.png" /></p></div>'
        ),
    )

    with database.session() as session:
        task = session.get(ResearchTask, "task-1")
    result = collector._parse_document(
        task,
        document,
        SearchResult("2026年3月新能源汽车产销情况简析", document.final_url),
        2026,
        3,
    )

    assert result["sales"] == "125.2"
    assert result["unit"] == "万辆"
    assert result["source_url"] == document.final_url
    assert result["published_at"] == "2026-04-08"
    assert result["topic_metrics"] == [
        {
            "topic": "domestic_sales",
            "label": "国内销量",
            "month": "2026-03",
            "value": 882000,
            "unit": "辆",
            "source_url": document.final_url,
            "published_at": "2026-04-08",
        },
        {
            "topic": "export_sales",
            "label": "出口",
            "month": "2026-03",
            "value": 371000,
            "unit": "辆",
            "source_url": document.final_url,
            "published_at": "2026-04-08",
        },
    ]
    assert requested_urls == ["https://www.caam.org.cn/2026/07/report.png"]
    database.dispose()


def test_policy_source_is_chunked_with_url_and_future_source_is_excluded(tmp_path: Path) -> None:
    settings_ = settings(tmp_path)
    database = Database(settings_.database_url)
    database.create_schema()
    add_task(database)
    document = FetchedWebDocument(
        final_url="https://www.caam.org.cn/article/2023/12/5236308.html",
        title="新能源汽车购置税技术要求解读 - 中国汽车工业协会",
        text=(
            "新能源汽车购置税技术要求解读 导航 新能源汽车购置税技术要求解读 "
            "发布时间：2023-12-12 来源：工信部装备工业一司。减免车辆购置税政策解读。"
            " 分享 点赞 合作协会"
        ),
        content_type="text/html",
        size_bytes=100,
        redirect_count=0,
        html='<div class="article-body"><p>政策原文</p></div>',
    )

    class PolicyFetcher:
        def fetch(self, _url):
            return document

    collector = PublicSalesCollector(
        settings_,
        database.session_factory,
        URLSafetyValidator(),
        PolicyFetcher(),
        FakeSearchClient(),
    )
    with database.session() as session:
        task = session.get(ResearchTask, "task-1")
    result = collector._ingest_evidence_url(
        task,
        "https://www.caam.org.cn/article/2023/12/5236308.html",
        "policy",
    )

    assert result is not None
    assert result["type"] == "policy"
    with database.session() as session:
        source = session.get(Source, result["source_id"])
        assert source.url == document.final_url
        chunks = SourceRepository(session).list_chunks(source.id)
        assert "购置税" in chunks[0].content
        assert source.source_metadata["published_at"] == "2023-12-12"
        assert "合作协会" not in chunks[0].content
        assert "首页 当前页面" not in chunks[0].content

    document = document.__class__(**{**document.__dict__, "text": "发布时间：2026-09-04"})
    assert (
        collector._ingest_evidence_url(
            task,
            "https://www.caam.org.cn/article/2026/09/5237303.html",
            "policy",
        )
        is None
    )
    database.dispose()
