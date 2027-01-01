import csv
import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import (
    DomainError,
    ResourceNotFoundError,
    SourceOperationError,
    SourceValidationError,
)
from app.domain.enums import TaskStatus
from app.domain.models import ResearchTask, SalesDataBatch, SalesMetric, SalesRecord
from app.repositories.sales_repository import SalesRepository
from app.repositories.task_repository import TaskRepository
from app.services.task_service import TaskService

HEADER_ALIASES = {
    "month": "month",
    "统计月份": "month",
    "object": "statistical_object",
    "统计对象": "statistical_object",
    "caliber": "statistical_caliber",
    "统计口径": "statistical_caliber",
    "sales": "sales",
    "销量": "sales",
    "unit": "unit",
    "单位": "unit",
    "source_url": "source_url",
    "来源网址": "source_url",
    "published_at": "published_at",
    "发布时间": "published_at",
}
REQUIRED_HEADERS = set(HEADER_ALIASES.values())
ALLOWED_CONTENT_TYPES = {
    "text/csv",
    "application/vnd.ms-excel",
    "text/plain",
    "application/octet-stream",
}


@dataclass(frozen=True)
class ParsedSalesRow:
    month: str
    statistical_object: str
    statistical_caliber: str
    sales_volume: int
    original_value: str
    original_unit: str
    source_url: str
    published_at: str


class SalesAnalysisService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.repository = SalesRepository(session)

    def import_csv(
        self,
        *,
        task_id: str,
        filename: str,
        content_type: str | None,
        stream,
        collection: dict | None = None,
    ) -> tuple[SalesDataBatch, list[SalesRecord], list[SalesMetric]]:
        task = TaskService(self.session).get_task(task_id)
        if task.status not in {TaskStatus.CREATED.value, TaskStatus.FAILED.value}:
            raise SourceOperationError(task.status)
        if not task.report_month:
            raise SourceValidationError(
                "report_month_required", "A report month is required before importing sales data"
            )
        original_filename = Path(filename or "sales.csv").name.strip()[:255]
        if Path(original_filename).suffix.lower() != ".csv":
            raise SourceValidationError(
                "unsupported_sales_file", "Only CSV sales data files are supported", 415
            )
        mime_type = (content_type or "application/octet-stream").split(";", 1)[0].lower()
        if mime_type not in ALLOWED_CONTENT_TYPES:
            raise SourceValidationError(
                "unsupported_sales_media_type", "The sales file must use a CSV content type", 415
            )
        payload = stream.read(self.settings.max_sales_upload_bytes + 1)
        if len(payload) > self.settings.max_sales_upload_bytes:
            raise SourceValidationError(
                "sales_file_too_large", "The sales CSV exceeds the configured size limit", 413
            )
        if not payload:
            raise SourceValidationError("empty_sales_file", "The sales CSV is empty")
        try:
            text = payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise SourceValidationError(
                "invalid_sales_encoding", "Sales CSV files must use UTF-8 encoding"
            ) from exc

        content_hash = sha256(payload).hexdigest()
        if self.repository.find_by_hash(task_id, content_hash) is not None:
            raise DomainError(
                "duplicate_sales_data", "The same sales data batch already exists", 409
            )
        rows, errors, row_count = self._parse(text, task)
        batch_id = str(uuid4())
        batch = SalesDataBatch(
            id=batch_id,
            task_id=task_id,
            version=self.repository.next_version(task_id),
            original_filename=original_filename,
            file_path=f"sales/{task_id}/{batch_id}.csv",
            content_hash=content_hash,
            status="rejected" if errors else "ready",
            row_count=row_count,
            validation_errors=errors,
            collection_metadata=(
                {
                    **collection,
                    "collected_records": 0 if errors else len(rows),
                }
                if collection is not None
                else {}
            ),
        )
        path = self.settings.storage_dir / batch.file_path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as handle:
                handle.write(payload)
            self.session.add(batch)
            self.session.flush()
            records: list[SalesRecord] = []
            metrics: list[SalesMetric] = []
            if not errors:
                records = [
                    SalesRecord(id=str(uuid4()), batch_id=batch_id, **vars(row)) for row in rows
                ]
                self.session.add_all(records)
                metrics = calculate_sales_metrics(batch_id, task.report_month, records)
                self.session.add_all(metrics)
            TaskRepository(self.session).add_event(
                task_id=task_id,
                event_type="sales_data.imported",
                message="Sales data batch imported",
                payload={
                    "batch_id": batch_id,
                    "version": batch.version,
                    "status": batch.status,
                    "row_count": row_count,
                    "error_count": len(errors),
                },
            )
            self.session.commit()
        except Exception:
            self.session.rollback()
            path.unlink(missing_ok=True)
            raise
        return batch, records, metrics

    def update_collection_metadata(self, batch_id: str, collection: dict) -> None:
        batch = self.session.get(SalesDataBatch, batch_id)
        if batch is None:
            raise ResourceNotFoundError("sales_data_batch", batch_id)
        batch.collection_metadata = dict(collection)
        self.session.commit()

    def get_dataset(
        self, task_id: str
    ) -> tuple[SalesDataBatch | None, list[SalesRecord], list[SalesMetric]]:
        TaskService(self.session).get_task(task_id)
        batch = self.repository.latest_batch(task_id)
        if batch is None:
            return None, [], []
        records = self.repository.list_records(batch.id) if batch.status == "ready" else []
        metrics = self.repository.list_metrics(batch.id) if batch.status == "ready" else []
        return batch, records, metrics

    @staticmethod
    def workflow_payload(
        records: list[SalesRecord], metrics: list[SalesMetric]
    ) -> tuple[list[dict], list[dict]]:
        trend = [
            {
                "record_id": record.id,
                "month": record.month,
                "sales_volume": record.sales_volume,
                "unit": "辆",
                "source_url": record.source_url,
                "published_at": record.published_at,
            }
            for record in records
        ]
        metric_items = [
            {
                "metric_id": metric.id,
                "metric_type": metric.metric_type,
                "period": metric.period,
                "value": metric.value,
                "unit": metric.unit,
                "base_period": metric.base_period,
                "base_value": metric.base_value,
                "status": metric.status,
                "reason": metric.reason,
            }
            for metric in metrics
        ]
        return metric_items, trend

    def _parse(self, text: str, task: ResearchTask) -> tuple[list[ParsedSalesRow], list[dict], int]:
        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames is None:
            return [], [{"row": 0, "field": "header", "message": "缺少 CSV 表头"}], 0
        reader.fieldnames = [
            HEADER_ALIASES.get((name or "").strip(), "") for name in reader.fieldnames
        ]
        missing = sorted(REQUIRED_HEADERS - set(reader.fieldnames))
        if missing:
            return (
                [],
                [{"row": 0, "field": "header", "message": f"缺少字段：{', '.join(missing)}"}],
                0,
            )

        rows: list[ParsedSalesRow] = []
        errors: list[dict] = []
        seen: set[tuple[str, str, str]] = set()
        row_count = 0
        for line_number, raw in enumerate(reader, start=2):
            if not any(str(value or "").strip() for value in raw.values()):
                continue
            row_count += 1
            values = {key: str(raw.get(key) or "").strip() for key in REQUIRED_HEADERS}
            row, row_errors = self._parse_row(values, line_number, task)
            if row is not None:
                key = (row.month, row.statistical_object, row.statistical_caliber)
                if key in seen:
                    row_errors.append(
                        {
                            "row": line_number,
                            "field": "month",
                            "message": "同月份、对象和口径的数据重复",
                        }
                    )
                else:
                    seen.add(key)
            errors.extend(row_errors)
            if row is not None and not row_errors:
                rows.append(row)
        if not any(
            error["field"] == "month" and "报告月份" in error["message"] for error in errors
        ):
            if not any(row.month == task.report_month for row in rows):
                errors.append(
                    {
                        "row": 0,
                        "field": "month",
                        "message": f"缺少报告月份 {task.report_month} 的销量记录",
                    }
                )
        return rows, errors[:200], row_count

    @staticmethod
    def _parse_row(
        values: dict[str, str], line_number: int, task: ResearchTask
    ) -> tuple[ParsedSalesRow | None, list[dict]]:
        errors: list[dict] = []

        def error(field: str, message: str) -> None:
            errors.append({"row": line_number, "field": field, "message": message})

        month = values["month"]
        try:
            parsed_date = date.fromisoformat(f"{month}-01")
            if len(month) != 7 or parsed_date.strftime("%Y-%m") != month:
                raise ValueError
        except ValueError:
            error("month", "统计月份必须使用 YYYY-MM 格式")
        if month > (task.report_month or ""):
            error("month", "不能包含报告月份之后的数据")
        statistical_object = values["statistical_object"]
        statistical_caliber = values["statistical_caliber"]
        if statistical_object != task.statistical_object:
            error("statistical_object", f"统计对象必须为“{task.statistical_object}”")
        if statistical_caliber != task.statistical_caliber:
            error("statistical_caliber", f"统计口径必须为“{task.statistical_caliber}”")
        original_value = values["sales"]
        original_unit = values["unit"]
        sales_volume: int | None = None
        try:
            value = Decimal(original_value)
            if not value.is_finite():
                raise InvalidOperation
            if value < 0:
                error("sales", "销量不能为负数")
            if original_unit not in {"辆", "万辆"}:
                error("unit", "单位仅支持“辆”或“万辆”")
            else:
                normalized = value * (10000 if original_unit == "万辆" else 1)
                if normalized != normalized.to_integral_value():
                    error("sales", "销量统一为辆后必须是整数")
                else:
                    sales_volume = int(normalized)
        except (InvalidOperation, ValueError):
            error("sales", "销量必须是有限数值")
        source_url = values["source_url"]
        try:
            parsed_url = urlsplit(source_url)
            if (
                parsed_url.scheme not in {"http", "https"}
                or not parsed_url.hostname
                or parsed_url.username
                or parsed_url.password
                or any(character.isspace() or character == "|" for character in source_url)
            ):
                raise ValueError
        except ValueError:
            error("source_url", "来源网址必须是无凭据的 HTTP/HTTPS 地址")
        published_at = values["published_at"]
        try:
            date.fromisoformat(published_at[:10])
            if len(published_at) < 10:
                raise ValueError
        except ValueError:
            error("published_at", "发布时间必须以 YYYY-MM-DD 开头")
        if errors:
            return None, errors
        return (
            ParsedSalesRow(
                month=month,
                statistical_object=statistical_object,
                statistical_caliber=statistical_caliber,
                sales_volume=int(sales_volume or 0),
                original_value=original_value,
                original_unit=original_unit,
                source_url=source_url,
                published_at=published_at,
            ),
            [],
        )


def calculate_sales_metrics(
    batch_id: str, report_month: str, records: list[SalesRecord]
) -> list[SalesMetric]:
    by_month = {record.month: record for record in records}
    current = by_month[report_month]
    previous_month = shift_month(report_month, -1)
    previous_year = f"{int(report_month[:4]) - 1}{report_month[4:]}"
    year = int(report_month[:4])
    month = int(report_month[5:])
    expected_year_months = [f"{year}-{value:02d}" for value in range(1, month + 1)]
    missing_year_months = [value for value in expected_year_months if value not in by_month]

    metrics = [
        SalesMetric(
            batch_id=batch_id,
            metric_type="monthly",
            period=report_month,
            value=float(current.sales_volume),
            unit="辆",
            status="calculated",
        )
    ]
    for metric_type, base_period, label in [
        ("mom", previous_month, "上月"),
        ("yoy", previous_year, "上年同月"),
    ]:
        base = by_month.get(base_period)
        if base is None:
            metrics.append(
                SalesMetric(
                    batch_id=batch_id,
                    metric_type=metric_type,
                    period=report_month,
                    value=None,
                    unit="%",
                    base_period=base_period,
                    base_value=None,
                    status="unavailable",
                    reason=f"缺少{label}（{base_period}）的同口径销量",
                )
            )
        elif base.sales_volume == 0:
            metrics.append(
                SalesMetric(
                    batch_id=batch_id,
                    metric_type=metric_type,
                    period=report_month,
                    value=None,
                    unit="%",
                    base_period=base_period,
                    base_value=0.0,
                    status="unavailable",
                    reason=f"{label}（{base_period}）销量为零，增长率不可计算",
                )
            )
        else:
            value = (current.sales_volume - base.sales_volume) / base.sales_volume * 100
            metrics.append(
                SalesMetric(
                    batch_id=batch_id,
                    metric_type=metric_type,
                    period=report_month,
                    value=round(value, 4),
                    unit="%",
                    base_period=base_period,
                    base_value=float(base.sales_volume),
                    status="calculated",
                )
            )
    if missing_year_months:
        metrics.append(
            SalesMetric(
                batch_id=batch_id,
                metric_type="ytd",
                period=report_month,
                value=None,
                unit="辆",
                base_period=f"{year}-01",
                status="unavailable",
                reason=f"年内累计缺少月份：{', '.join(missing_year_months)}",
            )
        )
    else:
        metrics.append(
            SalesMetric(
                batch_id=batch_id,
                metric_type="ytd",
                period=report_month,
                value=float(sum(by_month[value].sales_volume for value in expected_year_months)),
                unit="辆",
                base_period=f"{year}-01",
                status="calculated",
            )
        )
    return metrics


def shift_month(month: str, offset: int) -> str:
    year, value = map(int, month.split("-"))
    absolute = year * 12 + value - 1 + offset
    return f"{absolute // 12}-{absolute % 12 + 1:02d}"
