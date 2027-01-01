import csv
import io
import re
import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol
from urllib.parse import urlsplit

from app.core.config import Settings
from app.core.errors import DomainError, SourceOperationError
from app.domain.enums import TaskStatus
from app.domain.models import ResearchTask
from app.services.sales_analysis import SalesAnalysisService
from app.services.task_service import TaskService
from app.services.url_safety import URLSafetyValidator
from app.services.web_ingestion import SafeWebFetcher

SALES_PATTERNS = (
    r"新能源汽车(?:批发)?销量(?:达到|为)?\s*([\d,.]+)万辆",
    r"新能源汽车销售(?:达到|为)?\s*([\d,.]+)万辆",
    r"新能源汽车[^\n。]{0,50}?和\s*([\d,.]+)万辆",
)


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    published_at: str | None = None


class SearchClient(Protocol):
    def search(self, query: str, limit: int) -> list[SearchResult]: ...


class DuckDuckGoSearchClient:
    def search(self, query: str, limit: int) -> list[SearchResult]:
        from ddgs import DDGS

        try:
            with DDGS() as client:
                results = client.text(query, max_results=limit)
                return [
                    SearchResult(
                        title=str(item.get("title", "")),
                        url=str(item.get("href") or item.get("url") or ""),
                    )
                    for item in results
                ]
        except Exception as exc:
            raise CollectionError("公开搜索服务暂时不可用") from exc


class CollectionError(RuntimeError):
    pass


class PublicSalesCollector:
    def __init__(
        self,
        settings: Settings,
        session_factory,
        url_validator: URLSafetyValidator,
        web_fetcher: SafeWebFetcher,
        search_client: SearchClient | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.url_validator = url_validator
        self.web_fetcher = web_fetcher
        self.search_client = search_client or DuckDuckGoSearchClient()

    def collect(self, task_id: str) -> dict[str, Any]:
        with self.session_factory() as session:
            task = TaskService(session).get_task(task_id)
        if task.status not in {TaskStatus.CREATED.value, TaskStatus.FAILED.value}:
            raise SourceOperationError(task.status)
        if not task.report_month:
            raise CollectionError("任务缺少报告月份")
        if self.settings.public_sales_dataset_url:
            return self._collect_dataset(task)
        return self._collect_from_caam(task)

    def _collect_dataset(self, task: ResearchTask) -> dict[str, Any]:
        url = self.url_validator.validate(self.settings.public_sales_dataset_url)
        document = self.web_fetcher.fetch(url)
        return self._import_csv(
            task,
            document.text,
            mode="public_dataset",
            sources=[document.final_url],
            warnings=[],
        )

    def _collect_from_caam(self, task: ResearchTask) -> dict[str, Any]:
        if "批发" not in task.statistical_caliber:
            raise CollectionError("自动采集当前仅支持批发销量口径，请改用手动 CSV 导入")
        rows: list[dict[str, str]] = []
        warnings: list[str] = []
        sources: list[str] = []
        months = required_collection_months(task.report_month)
        for index, (year, month) in enumerate(months):
            try:
                row = self._collect_month(task, year, month)
                rows.append(row)
                sources.append(row["source_url"])
            except (CollectionError, DomainError) as exc:
                warnings.append(f"{year}-{month:02d}：{exc}")
            if index + 1 < len(months) and self.settings.public_sales_delay_seconds:
                time.sleep(self.settings.public_sales_delay_seconds)
        if not any(row["month"] == task.report_month for row in rows):
            raise DomainError(
                "auto_sales_collection_failed",
                "Could not collect the report month from allowed public sources",
                502,
            )
        output = io.StringIO()
        fieldnames = [
            "month",
            "object",
            "caliber",
            "sales",
            "unit",
            "source_url",
            "published_at",
        ]
        writer = csv.DictWriter(output, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        return self._import_csv(
            task,
            output.getvalue(),
            mode="caam_crawl",
            sources=list(dict.fromkeys(sources)),
            warnings=warnings,
        )

    def _collect_month(self, task: ResearchTask, year: int, month: int) -> dict[str, str]:
        query = f"site:caam.org.cn {year}年{month}月 新能源汽车 销量"
        results = self.search_client.search(query, self.settings.public_sales_max_candidates)
        last_error = "未找到允许采集的公开页面"
        for result in results:
            if not self._is_allowed_url(result.url):
                continue
            try:
                document = self.web_fetcher.fetch(result.url)
                return self._parse_document(task, document, result, year, month)
            except (CollectionError, DomainError) as exc:
                last_error = str(exc)
        raise CollectionError(last_error)

    def _parse_document(
        self,
        task: ResearchTask,
        document,
        result: SearchResult,
        year: int,
        month: int,
    ) -> dict[str, str]:
        text = document.text
        context = f"{document.title or ''}\n{text[:800]}"
        if f"{year}年{month}月" not in context:
            raise CollectionError("页面月份与目标月份不一致")
        sales = None
        for pattern in SALES_PATTERNS:
            match = re.search(pattern, text)
            if match:
                sales = match.group(1)
                break
        if sales is None:
            raise CollectionError("页面中未找到可识别的新能源汽车销量")
        try:
            value = Decimal(sales.replace(",", ""))
            if not value.is_finite() or value < 0:
                raise InvalidOperation
        except InvalidOperation as exc:
            raise CollectionError("页面销量不是有效数值") from exc
        published_at = result.published_at or _extract_publication_date(text)
        if not published_at:
            raise CollectionError("页面缺少可识别的发布时间")
        return {
            "month": f"{year}-{month:02d}",
            "object": task.statistical_object,
            "caliber": task.statistical_caliber,
            "sales": sales,
            "unit": "万辆",
            "source_url": document.final_url,
            "published_at": published_at,
        }

    def _is_allowed_url(self, url: str) -> bool:
        try:
            hostname = (urlsplit(url).hostname or "").lower()
        except ValueError:
            return False
        allowed = {
            item.strip().lower()
            for item in self.settings.public_sales_allowed_domains.split(",")
            if item.strip()
        }
        return any(hostname == domain or hostname.endswith(f".{domain}") for domain in allowed)

    def _import_csv(
        self,
        task: ResearchTask,
        text: str,
        *,
        mode: str,
        sources: list[str],
        warnings: list[str],
    ) -> dict[str, Any]:
        collection = {
            "mode": mode,
            "collected_records": 0,
            "warnings": warnings,
            "sources": sources,
        }
        with self.session_factory() as session:
            batch, records, metrics = SalesAnalysisService(session, self.settings).import_csv(
                task_id=task.id,
                filename="auto-public-sales.csv",
                content_type="text/csv",
                stream=io.BytesIO(text.lstrip("\ufeff").encode("utf-8")),
                collection=collection,
            )
        collection["collected_records"] = len(records)
        return {
            "batch": batch,
            "records": records,
            "metrics": metrics,
            "collection": collection,
        }


def required_collection_months(report_month: str) -> list[tuple[int, int]]:
    year, month = map(int, report_month.split("-"))
    return [(year, value) for value in range(1, month + 1)] + [(year - 1, month)]


def _extract_publication_date(text: str) -> str | None:
    match = re.search(r"(?:发布时间|发布日期|时间)[:：]?\s*(20\d{2}[-/]\d{1,2}[-/]\d{1,2})", text)
    if match:
        return date.fromisoformat(match.group(1).replace("/", "-")).isoformat()
    match = re.search(r"(20\d{2})年(\d{1,2})月(\d{1,2})日", text)
    if match:
        return date(*map(int, match.groups())).isoformat()
    return None
