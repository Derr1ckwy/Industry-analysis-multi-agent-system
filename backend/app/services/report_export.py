from contextlib import suppress
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import DomainError, ResourceNotFoundError
from app.domain.models import Artifact, ReportEvidenceSnapshot, ReportVersion, utc_now
from app.schemas.reports import ReportExportRead
from app.services.report_document import ReportDocument, render_docx, render_markdown
from app.services.task_service import TaskService

MEDIA_TYPES = {
    "md": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class ReportExportService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.root = (settings.storage_dir / "exports").resolve()

    def get_report(self, task_id: str, report_id: str) -> ReportVersion:
        TaskService(self.session).get_task(task_id)
        report = self.session.scalar(
            select(ReportVersion).where(
                ReportVersion.id == report_id, ReportVersion.task_id == task_id
            )
        )
        if report is None:
            raise ResourceNotFoundError("report", report_id)
        return report

    def trend_chart_path(self, report: ReportVersion) -> Path:
        if not report.trend_chart_path:
            raise ResourceNotFoundError("trend_chart", report.id)
        root = (self.settings.storage_dir / "charts" / report.task_id).resolve()
        candidate = (self.settings.storage_dir / report.trend_chart_path).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            raise ResourceNotFoundError("trend_chart", report.id)
        return candidate

    def create(self, task_id: str, report_id: str, export_format: str) -> ReportExportRead:
        report = self.get_report(task_id, report_id)
        task = TaskService(self.session).get_task(task_id)
        snapshot = self.session.get(ReportEvidenceSnapshot, report_id)
        exported_at = utc_now()
        metadata = ReportDocument(
            topic=task.topic,
            version=report.version,
            status=report.status,
            report_id=report.id,
            created_at=report.created_at,
            exported_at=exported_at,
            content_md=report.content_md,
            evidence=snapshot.items if snapshot else None,
            sales_metrics=snapshot.sales_metrics if snapshot else None,
            sales_trend=snapshot.sales_trend if snapshot else None,
            trend_chart_path=self.trend_chart_path(report) if report.trend_chart_path else None,
            trend_chart_url=(
                f"/api/tasks/{task_id}/reports/{report_id}/trend-chart"
                if report.trend_chart_path
                else None
            ),
        )
        content = render_markdown(metadata) if export_format == "md" else render_docx(metadata)
        artifact_id = str(uuid4())
        # Every export captures the current publication label. Never reuse a cached
        # draft artifact after the same report version has become published.
        filename = f"report_v{report.version}_{report.status}_{artifact_id}.{export_format}"
        # A single task directory keeps paths usable on Windows with MAX_PATH.
        path = self.root / task.id / filename
        if not path.resolve().is_relative_to(self.root):
            raise DomainError("export_unavailable", "Export storage is unavailable", 409)
        temporary = path.with_suffix(path.suffix + ".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with temporary.open("xb") as handle:
                handle.write(content)
            temporary.replace(path)
            artifact = Artifact(
                id=artifact_id,
                task_id=task.id,
                report_version_id=report.id,
                format=export_format,
                path=str(path),
                sha256=sha256(content).hexdigest(),
                created_at=exported_at,
            )
            self.session.add(artifact)
            self.session.commit()
        except (OSError, SQLAlchemyError) as exc:
            self.session.rollback()
            for target in (temporary, path):
                with suppress(OSError):
                    target.unlink(missing_ok=True)
            raise DomainError("export_failed", "Could not save report export", 503) from exc
        return ReportExportRead(
            id=artifact_id,
            report_version_id=report_id,
            version=metadata.version,
            report_status=metadata.status,
            format=export_format,
            filename=filename,
            sha256=artifact.sha256,
            size_bytes=len(content),
            created_at=exported_at,
            download_url=(
                f"{self.settings.api_prefix}/tasks/{task_id}/reports/{report_id}"
                f"/exports/{artifact_id}/download"
            ),
        )

    def download(self, task_id: str, report_id: str, artifact_id: str) -> tuple[bytes, str, str]:
        self.get_report(task_id, report_id)
        artifact = self.session.scalar(
            select(Artifact).where(
                Artifact.id == artifact_id,
                Artifact.task_id == task_id,
                Artifact.report_version_id == report_id,
            )
        )
        if artifact is None:
            raise ResourceNotFoundError("export", artifact_id)
        try:
            path = Path(artifact.path).resolve()
            expected_root = (self.root / task_id).resolve()
            if (
                not expected_root.is_relative_to(self.root)
                or not path.is_relative_to(expected_root)
                or artifact.format not in MEDIA_TYPES
            ):
                raise OSError("Invalid artifact path")
            content = path.read_bytes()
            if sha256(content).hexdigest() != artifact.sha256:
                raise OSError("Artifact checksum mismatch")
        except OSError as exc:
            raise DomainError(
                "export_unavailable", "Export file is missing or invalid; generate it again", 409
            ) from exc
        # Filename is generated by the service; sanitize headers even for legacy records.
        filename = quote(path.name, safe="")
        disposition = f"attachment; filename=report.{artifact.format}; filename*=UTF-8''{filename}"
        return content, MEDIA_TYPES[artifact.format], disposition
