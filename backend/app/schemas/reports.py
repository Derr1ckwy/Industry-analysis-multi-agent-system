from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.domain.models import ReportVersion


class ReportVersionRead(BaseModel):
    id: str
    task_id: str
    sales_batch_id: str | None
    version: int
    trend_chart_url: str | None
    content_md: str
    created_by: str
    status: str
    created_at: datetime

    @classmethod
    def from_entity(cls, report: ReportVersion) -> "ReportVersionRead":
        return cls(
            id=report.id,
            task_id=report.task_id,
            sales_batch_id=report.sales_batch_id,
            version=report.version,
            trend_chart_url=(
                f"/api/tasks/{report.task_id}/reports/{report.id}/trend-chart"
                if report.trend_chart_path
                else None
            ),
            content_md=report.content_md,
            created_by=report.created_by,
            status=report.status,
            created_at=report.created_at,
        )


class ReportExportCreate(BaseModel):
    format: Literal["md", "docx"]


class ReportExportRead(BaseModel):
    id: str
    report_version_id: str
    version: int
    report_status: str
    format: Literal["md", "docx"]
    filename: str
    sha256: str
    size_bytes: int
    created_at: datetime
    download_url: str


class ReportVersionSummary(BaseModel):
    id: str
    version: int
    created_by: str
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ReportDiffLine(BaseModel):
    kind: Literal["context", "removed", "added"]
    old_line: int | None
    new_line: int | None
    text: str


class ReportDiffHunk(BaseModel):
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[ReportDiffLine]


class ReportDiffRead(BaseModel):
    base: ReportVersionSummary | None
    target: ReportVersionSummary
    has_changes: bool
    added_lines: int
    removed_lines: int
    unchanged_lines: int
    base_ends_with_newline: bool
    target_ends_with_newline: bool
    hunks: list[ReportDiffHunk]
