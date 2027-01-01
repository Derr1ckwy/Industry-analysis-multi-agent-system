from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_app_settings, get_session
from app.core.config import Settings
from app.repositories.workflow_repository import WorkflowRepository
from app.schemas.reports import (
    ReportDiffRead,
    ReportExportCreate,
    ReportExportRead,
    ReportVersionRead,
)
from app.services.report_diff import ReportDiffService
from app.services.report_export import ReportExportService
from app.services.task_service import TaskService

router = APIRouter(prefix="/tasks/{task_id}/reports", tags=["reports"])


@router.get("", response_model=list[ReportVersionRead])
def list_report_versions(
    task_id: str,
    session: Session = Depends(get_session),
) -> list[ReportVersionRead]:
    TaskService(session).get_task(task_id)
    reports = WorkflowRepository(session).list_reports(task_id)
    return [ReportVersionRead.from_entity(report) for report in reports]


@router.get("/{report_id}/trend-chart")
def get_trend_chart(
    task_id: str,
    report_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
):
    report = ReportExportService(session, settings).get_report(task_id, report_id)
    path = ReportExportService(session, settings).trend_chart_path(report)
    return FileResponse(
        path,
        media_type="image/png",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/{report_id}/diff", response_model=ReportDiffRead)
def compare_report_versions(
    task_id: str,
    report_id: str,
    response: Response,
    base_report_id: str | None = Query(default=None, min_length=1, max_length=36),
    context: int = Query(default=3, ge=0, le=10),
    session: Session = Depends(get_session),
) -> ReportDiffRead:
    response.headers["Cache-Control"] = "no-store"
    return ReportDiffService(session).compare(task_id, report_id, base_report_id, context)


@router.post("/{report_id}/exports", response_model=ReportExportRead, status_code=201)
def create_report_export(
    task_id: str,
    report_id: str,
    request: ReportExportCreate,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ReportExportRead:
    return ReportExportService(session, settings).create(task_id, report_id, request.format)


@router.get("/{report_id}/exports/{artifact_id}/download")
def download_report_export(
    task_id: str,
    report_id: str,
    artifact_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    content, media_type, disposition = ReportExportService(session, settings).download(
        task_id, report_id, artifact_id
    )
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": disposition,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
