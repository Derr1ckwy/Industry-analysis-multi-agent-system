from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.enums import SourceStatus
from app.domain.models import (
    ModelUsage,
    ReportEvidenceSnapshot,
    ReportVersion,
    Review,
    Source,
    WorkflowRun,
)
from app.services.trend_chart import render_trend_chart


class WorkflowRepository:
    def __init__(self, session: Session, storage_dir: Path | None = None) -> None:
        self.session = session
        self.storage_dir = storage_dir

    def latest_run(self, task_id: str) -> WorkflowRun | None:
        return self.session.scalar(
            select(WorkflowRun)
            .where(WorkflowRun.task_id == task_id)
            .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
            .limit(1)
        )

    def list_source_ids(self, task_id: str) -> list[str]:
        statement = (
            select(Source.id)
            .where(
                Source.task_id == task_id,
                Source.processing_status == SourceStatus.READY.value,
            )
            .order_by(Source.created_at)
        )
        return list(self.session.scalars(statement))

    def latest_report(self, task_id: str) -> ReportVersion | None:
        statement = (
            select(ReportVersion)
            .where(ReportVersion.task_id == task_id)
            .order_by(ReportVersion.version.desc())
            .limit(1)
        )
        return self.session.scalar(statement)

    def get_report(self, task_id: str, report_id: str) -> ReportVersion | None:
        return self.session.scalar(
            select(ReportVersion).where(
                ReportVersion.task_id == task_id, ReportVersion.id == report_id
            )
        )

    def previous_report(self, task_id: str, version: int) -> ReportVersion | None:
        return self.session.scalar(
            select(ReportVersion)
            .where(ReportVersion.task_id == task_id, ReportVersion.version < version)
            .order_by(ReportVersion.version.desc())
            .limit(1)
        )

    def list_reports(self, task_id: str) -> list[ReportVersion]:
        statement = (
            select(ReportVersion)
            .where(ReportVersion.task_id == task_id)
            .order_by(ReportVersion.version.desc())
        )
        return list(self.session.scalars(statement))

    def next_report_version(self, task_id: str) -> int:
        statement = select(func.max(ReportVersion.version)).where(ReportVersion.task_id == task_id)
        return int(self.session.scalar(statement) or 0) + 1

    def add_report(
        self,
        *,
        task_id: str,
        content_md: str,
        created_by: str,
        status: str,
        evidence_items: list[dict] | None = None,
        sales_batch_id: str | None = None,
        sales_metrics: list[dict] | None = None,
        sales_trend: list[dict] | None = None,
        topic_metrics: list[dict] | None = None,
    ) -> ReportVersion:
        report = ReportVersion(
            task_id=task_id,
            sales_batch_id=sales_batch_id,
            version=self.next_report_version(task_id),
            content_md=content_md,
            created_by=created_by,
            status=status,
        )
        self.session.add(report)
        self.session.flush()
        if self.storage_dir is not None and sales_trend:
            report.trend_chart_path = render_trend_chart(
                self.storage_dir, task_id, report.id, sales_trend, topic_metrics=topic_metrics
            )
        if evidence_items is not None:
            self.session.add(
                ReportEvidenceSnapshot(
                    report_version_id=report.id,
                    items=evidence_items,
                    sales_metrics=sales_metrics or [],
                    sales_trend=sales_trend or [],
                    topic_metrics=topic_metrics or [],
                )
            )
        return report

    def add_review(
        self,
        *,
        task_id: str,
        report_version_id: str | None,
        reviewer_type: str,
        decision: str,
        comments: str,
        scores: dict | None = None,
    ) -> Review:
        review = Review(
            task_id=task_id,
            report_version_id=report_version_id,
            reviewer_type=reviewer_type,
            decision=decision,
            comments=comments,
            scores=scores or {},
        )
        self.session.add(review)
        return review

    def has_review(self, report_version_id: str, reviewer_type: str) -> bool:
        statement = select(Review.id).where(
            Review.report_version_id == report_version_id,
            Review.reviewer_type == reviewer_type,
        )
        return self.session.scalar(statement) is not None

    def model_usage_count(self, task_id: str) -> int:
        statement = (
            select(func.count()).select_from(ModelUsage).where(ModelUsage.task_id == task_id)
        )
        return int(self.session.scalar(statement) or 0)

    def add_model_usage(self, *, task_id: str, usage: dict) -> ModelUsage:
        record = ModelUsage(
            task_id=task_id,
            node=str(usage.get("node", "unknown"))[:64],
            provider=str(usage.get("provider", "unknown"))[:64],
            model=str(usage.get("model", "unknown"))[:100],
            prompt_tokens=max(0, int(usage.get("prompt_tokens", 0))),
            completion_tokens=max(0, int(usage.get("completion_tokens", 0))),
            latency_ms=max(0, int(usage.get("latency_ms", 0))),
            estimated_cost=str(usage.get("estimated_cost", "0"))[:32],
        )
        self.session.add(record)
        return record

    def list_model_usages(self, task_id: str) -> list[ModelUsage]:
        statement = (
            select(ModelUsage)
            .where(ModelUsage.task_id == task_id)
            .order_by(ModelUsage.created_at, ModelUsage.id)
        )
        return list(self.session.scalars(statement))
