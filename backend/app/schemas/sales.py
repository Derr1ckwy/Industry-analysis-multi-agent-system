from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.domain.models import SalesDataBatch, SalesMetric, SalesRecord


class SalesDataBatchRead(BaseModel):
    id: str
    task_id: str
    version: int
    original_filename: str
    content_hash: str
    status: str
    row_count: int
    validation_errors: list[dict[str, Any]]
    created_at: datetime

    @classmethod
    def from_entity(cls, batch: SalesDataBatch) -> "SalesDataBatchRead":
        return cls(
            id=batch.id,
            task_id=batch.task_id,
            version=batch.version,
            original_filename=batch.original_filename,
            content_hash=batch.content_hash,
            status=batch.status,
            row_count=batch.row_count,
            validation_errors=batch.validation_errors,
            created_at=batch.created_at,
        )


class SalesRecordRead(BaseModel):
    id: str
    batch_id: str
    month: str
    statistical_object: str
    statistical_caliber: str
    sales_volume: int
    original_value: str
    original_unit: str
    source_url: str
    published_at: str

    @classmethod
    def from_entity(cls, record: SalesRecord) -> "SalesRecordRead":
        return cls.model_validate(record, from_attributes=True)


class SalesMetricRead(BaseModel):
    id: str
    batch_id: str
    metric_type: str
    period: str
    value: float | None
    unit: str
    base_period: str | None
    base_value: float | None
    status: str
    reason: str

    @classmethod
    def from_entity(cls, metric: SalesMetric) -> "SalesMetricRead":
        return cls.model_validate(metric, from_attributes=True)


class SalesCollectionRead(BaseModel):
    topic_metrics: list[dict[str, Any]] = []
    mode: str
    collected_records: int
    warnings: list[str]
    sources: list[str]
    evidence_sources: list[dict[str, str]] = []


class SalesDatasetRead(BaseModel):
    batch: SalesDataBatchRead | None
    records: list[SalesRecordRead]
    metrics: list[SalesMetricRead]
    collection: SalesCollectionRead | None = None
