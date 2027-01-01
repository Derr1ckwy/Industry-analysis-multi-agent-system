from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.models import SalesDataBatch, SalesMetric, SalesRecord


class SalesRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def latest_batch(self, task_id: str) -> SalesDataBatch | None:
        return self.session.scalar(
            select(SalesDataBatch)
            .where(SalesDataBatch.task_id == task_id)
            .order_by(SalesDataBatch.version.desc())
            .limit(1)
        )

    def get_batch(self, task_id: str, batch_id: str) -> SalesDataBatch | None:
        return self.session.scalar(
            select(SalesDataBatch).where(
                SalesDataBatch.task_id == task_id,
                SalesDataBatch.id == batch_id,
            )
        )

    def find_by_hash(self, task_id: str, content_hash: str) -> SalesDataBatch | None:
        return self.session.scalar(
            select(SalesDataBatch).where(
                SalesDataBatch.task_id == task_id,
                SalesDataBatch.content_hash == content_hash,
            )
        )

    def next_version(self, task_id: str) -> int:
        value = self.session.scalar(
            select(func.max(SalesDataBatch.version)).where(SalesDataBatch.task_id == task_id)
        )
        return int(value or 0) + 1

    def list_records(self, batch_id: str) -> list[SalesRecord]:
        return list(
            self.session.scalars(
                select(SalesRecord)
                .where(SalesRecord.batch_id == batch_id)
                .order_by(SalesRecord.month)
            )
        )

    def list_metrics(self, batch_id: str) -> list[SalesMetric]:
        order = ["monthly", "mom", "yoy", "ytd"]
        metrics = list(
            self.session.scalars(select(SalesMetric).where(SalesMetric.batch_id == batch_id))
        )
        return sorted(metrics, key=lambda metric: order.index(metric.metric_type))
