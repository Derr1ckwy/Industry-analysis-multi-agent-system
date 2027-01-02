import csv
import io
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

import requests

from app.core.config import Settings
from app.core.errors import DomainError, SourceOperationError
from app.domain.enums import TaskStatus
from app.domain.models import ResearchTask
from app.services.sales_analysis import SalesAnalysisService
from app.services.source_service import SourceService
from app.services.task_service import TaskService
from app.services.url_safety import URLSafetyValidator
from app.services.web_ingestion import SafeWebFetcher

DEFAULT_SUPPLEMENTAL_SOURCES = (
    (
        "中汽协：新能源汽车购置税技术要求解读",
        "https://www.caam.org.cn/article/2023/12/5236308.html?from=home",
    ),
)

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


class CaamListParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[tuple[str, str, str | None]] = []
        self.href = None
        self.title = ""
        self.title_parts: list[str] = []
        self.published_at: str | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "li":
            self.href = None
            self.title = ""
            self.title_parts = []
            self.published_at = None
        elif tag == "a":
            self.href = dict(attrs).get("href")
            self.title_parts = []
        elif tag == "time":
            self.published_at = dict(attrs).get("datetime")

    def handle_data(self, data: str) -> None:
        if self.href is not None:
            self.title_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self.title = " ".join("".join(self.title_parts).split())
            self.title_parts = []
        elif tag == "li" and self.href:
            if self.title:
                self.items.append((self.title, self.href, self.published_at))
            self.href = None
            self.title = ""


class CaamSiteSearchClient:
    def __init__(self, web_fetcher: SafeWebFetcher, max_pages: int) -> None:
        self.web_fetcher = web_fetcher
        self.max_pages = max_pages

    def search(self, query: str, limit: int) -> list[SearchResult]:
        match = re.search(r"(20\d{2})年(\d{1,2})月", query)
        if not match:
            return []
        year, month = match.groups()
        expected = f"{year}年{int(month)}月"
        results: list[SearchResult] = []
        for page in range(1, self.max_pages + 1):
            document = self.web_fetcher.fetch(f"https://www.caam.org.cn/list/2/{page}.html")
            parser = CaamListParser()
            parser.feed(document.html or document.text)
            for title, href, published_at in parser.items:
                if expected in title and "新能源汽车" in title:
                    results.append(
                        SearchResult(title, urljoin(document.final_url, href), published_at)
                    )
                    if len(results) >= limit:
                        return results
        return results


class PublicSalesCollector:
    def __init__(
        self,
        settings: Settings,
        session_factory,
        url_validator: URLSafetyValidator,
        web_fetcher: SafeWebFetcher,
        search_client: SearchClient | None = None,
        ocr_engine=None,
        image_fetcher: Callable[[str], Path] | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.url_validator = url_validator
        self.web_fetcher = web_fetcher
        self.ocr_engine = ocr_engine
        self.image_fetcher = image_fetcher or self._fetch_image
        self.search_client = search_client or CaamSiteSearchClient(
            web_fetcher, settings.public_sales_max_index_pages
        )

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
        result = self._import_csv(
            task,
            document.text,
            mode="public_dataset",
            sources=[document.final_url],
            warnings=[],
        )
        return self._enrich_evidence(task, result)

    def _collect_from_caam(self, task: ResearchTask) -> dict[str, Any]:
        if "批发" not in task.statistical_caliber:
            raise CollectionError("自动采集当前仅支持批发销量口径，请改用手动 CSV 导入")
        rows: list[dict[str, Any]] = []
        topic_metrics: list[dict[str, Any]] = []
        warnings: list[str] = []
        sources: list[str] = []
        months = required_collection_months(
            task.report_month, self.settings.public_sales_history_months
        )
        for index, (year, month) in enumerate(months):
            try:
                row = self._collect_month(task, year, month)
                topic_metrics.extend(row.pop("topic_metrics"))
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
        result = self._import_csv(
            task,
            output.getvalue(),
            mode="caam_crawl",
            sources=list(dict.fromkeys(sources)),
            warnings=warnings,
            topic_metrics=topic_metrics,
        )
        return self._enrich_evidence(task, result)

    def _enrich_evidence(self, task: ResearchTask, result: dict[str, Any]) -> dict[str, Any]:
        evidence_sources = []
        for url in result["collection"]["sources"]:
            if "caam.org.cn/article/" not in url:
                continue
            try:
                evidence_sources.append(self._ingest_evidence_url(task, url, "official_report"))
            except (CollectionError, DomainError) as exc:
                result["collection"]["warnings"].append(f"文本证据 {url}：{exc}")
        for title, url in self._supplemental_sources():
            try:
                evidence_sources.append(self._ingest_evidence_url(task, url, "policy", title))
            except (CollectionError, DomainError) as exc:
                result["collection"]["warnings"].append(f"补充资料 {url}：{exc}")
        result["collection"]["evidence_sources"] = [
            item for item in evidence_sources if item is not None
        ]
        with self.session_factory() as session:
            SalesAnalysisService(session, self.settings).update_collection_metadata(
                result["batch"].id, result["collection"]
            )
        return result

    def _supplemental_sources(self) -> list[tuple[str, str]]:
        if not self.settings.public_sales_supplemental_urls:
            return list(DEFAULT_SUPPLEMENTAL_SOURCES)
        return [
            ("补充公开资料", url.strip())
            for url in self.settings.public_sales_supplemental_urls.split(",")
            if url.strip()
        ]

    def _ingest_evidence_url(
        self, task: ResearchTask, url: str, source_kind: str, title: str | None = None
    ) -> dict[str, str] | None:
        document = self.web_fetcher.fetch(url)
        published_at = _extract_publication_date(document.text)
        if not published_at:
            raise CollectionError("补充资料缺少可识别的发布时间")
        if published_at[:7] > task.report_month:
            return None
        ocr_text = ""
        if (
            source_kind == "official_report"
            and document.html
            and 'class="article-body"' in document.html
        ):
            ocr_text = self._ocr_article_images(document)
        article_text = document.text
        if "分享 点赞" in article_text:
            article_text = article_text.split("分享 点赞", 1)[0]
        if "合作协会" in article_text:
            article_text = article_text.split("合作协会", 1)[0]
        title_text = (document.title or "").partition(" - ")[0]
        if title_text and title_text in article_text[1:]:
            article_text = article_text[article_text.rfind(title_text) :]
        article_text = article_text.strip()
        content = (
            f"{document.title or title or '公开资料'}\n"
            f"发布时间：{published_at}\n{article_text}\n{ocr_text}"
        )
        with self.session_factory() as session:
            source, _ = SourceService(
                session, self.settings, self.url_validator, self.web_fetcher
            ).add_file(
                task_id=task.id,
                filename=f"{uuid4()}.txt",
                content_type="text/plain",
                stream=io.BytesIO(content.encode("utf-8")),
                title=document.title or title or "公开资料",
                source_url=document.final_url,
                published_at=published_at,
            )
        return {
            "title": document.title or title or "公开资料",
            "url": document.final_url,
            "source_id": source.id,
            "type": source_kind,
        }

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
        sales = self._find_sales(text)
        if sales is None and document.html:
            text = f"{text}\n{self._ocr_article_images(document)}"
            sales = self._find_sales(text)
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
            "topic_metrics": extract_topic_metrics(
                text,
                month=f"{year}-{month:02d}",
                source_url=document.final_url,
                published_at=published_at,
            ),
        }

    @staticmethod
    def _find_sales(text: str) -> str | None:
        normalized = re.sub(r"万\s*\n\s*辆", "万辆", text)
        for pattern in SALES_PATTERNS:
            match = re.search(pattern, normalized)
            if match:
                return match.group(1)
        return None

    def _ocr_article_images(self, document) -> str:
        if self.ocr_engine is None:
            try:
                from rapidocr import RapidOCR
            except ImportError as exc:
                raise CollectionError("图片报告 OCR 依赖未安装") from exc
            self.ocr_engine = RapidOCR()
        article_match = re.search(
            r"<div class=[\"']article-body[\"'][^>]*>(.*?)</div>", document.html, re.DOTALL
        )
        article_html = article_match.group(1) if article_match else document.html
        image_urls = re.findall(r"<img[^>]+src=[\"']([^\"']+)[\"']", article_html)
        texts: list[str] = []
        for image_url in image_urls[:3]:
            url = urljoin(document.final_url, image_url)
            if not self._is_allowed_url(url):
                continue
            path = self.image_fetcher(url)
            result = self.ocr_engine(str(path))
            texts.extend(getattr(result, "txts", []))
        return "\n".join(texts)

    def _fetch_image(self, url: str) -> Path:
        session = requests.Session()
        session.trust_env = False
        current_url = url
        try:
            for redirect_count in range(self.settings.max_web_redirects + 1):
                safe_url = self.url_validator.validate(current_url)
                try:
                    response = session.get(
                        safe_url,
                        allow_redirects=False,
                        stream=True,
                        timeout=self.settings.web_request_timeout_seconds,
                        headers={"User-Agent": self.settings.web_user_agent},
                    )
                except requests.RequestException as exc:
                    raise CollectionError("图片报告下载失败") from exc
                try:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        if redirect_count >= self.settings.max_web_redirects:
                            raise CollectionError("图片报告重定向次数过多")
                        location = response.headers.get("Location")
                        if not location:
                            raise CollectionError("图片报告重定向缺少目标地址")
                        current_url = urljoin(safe_url, location)
                        continue
                    if response.status_code != 200:
                        raise CollectionError("图片报告下载失败")
                    content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                    if content_type not in {"image/png", "image/jpeg"}:
                        raise CollectionError("报告附件不是支持的 PNG/JPEG 图片")
                    payload = bytearray()
                    for chunk in response.iter_content(64 * 1024):
                        payload.extend(chunk)
                        if len(payload) > self.settings.max_web_bytes:
                            raise CollectionError("图片报告超过大小限制")
                    path = (
                        self.settings.storage_dir
                        / "public-sales-images"
                        / f"{uuid4()}{'.png' if content_type == 'image/png' else '.jpg'}"
                    )
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(payload)
                    return path
                finally:
                    response.close()
            raise CollectionError("图片报告重定向次数过多")
        finally:
            session.close()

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
        topic_metrics: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        collection = {
            "topic_metrics": topic_metrics or [],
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


TOPIC_PATTERNS = {
    "domestic_sales": ("国内销量", r"新能源汽车国内销量\s*([\d,.]+)万辆"),
    "export_sales": ("出口", r"新能源汽车出口\s*([\d,.]+)万辆"),
}


def extract_topic_metrics(
    text: str, *, month: str, source_url: str, published_at: str
) -> list[dict[str, Any]]:
    year, month_number = month.split("-")
    target_month = f"{year}年{int(month_number)}月"
    segments = re.split(r"[\n。；]+", text)
    metrics = []
    for topic, (label, pattern) in TOPIC_PATTERNS.items():
        for segment in segments:
            compact = re.sub(r"\s+", "", segment)
            if target_month not in compact:
                continue
            match = re.search(pattern, compact)
            if match is None:
                continue
            value = Decimal(match.group(1).replace(",", "")) * 10000
            if not value.is_finite() or value < 0 or value != value.to_integral_value():
                continue
            metrics.append(
                {
                    "topic": topic,
                    "label": label,
                    "month": month,
                    "value": int(value),
                    "unit": "辆",
                    "source_url": source_url,
                    "published_at": published_at,
                }
            )
            break
    return metrics


def required_collection_months(
    report_month: str, history_months: int = 12
) -> list[tuple[int, int]]:
    year, month = map(int, report_month.split("-"))
    end = year * 12 + month - 1
    months = [
        (absolute // 12, absolute % 12 + 1) for absolute in range(end - history_months + 1, end + 1)
    ]
    previous_year = (year - 1, month)
    if previous_year not in months:
        months.append(previous_year)
    return months


def _extract_publication_date(text: str) -> str | None:
    match = re.search(r"(?:发布时间|发布日期|时间)[:：]?\s*(20\d{2}[-/]\d{1,2}[-/]\d{1,2})", text)
    if match:
        return date.fromisoformat(match.group(1).replace("/", "-")).isoformat()
    match = re.search(r"(20\d{2})年(\d{1,2})月(\d{1,2})日", text)
    if match:
        return date(*map(int, match.groups())).isoformat()
    return None
