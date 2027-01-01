from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_app_settings, get_session
from app.core.config import Settings
from app.schemas.sales import SalesDataBatchRead, SalesDatasetRead, SalesMetricRead, SalesRecordRead
from app.services.sales_analysis import SalesAnalysisService

router = APIRouter(prefix="/tasks/{task_id}/sales-data", tags=["sales-data"])


def response(service: SalesAnalysisService, task_id: str) -> SalesDatasetRead:
    batch, records, metrics = service.get_dataset(task_id)
    return SalesDatasetRead(
        batch=SalesDataBatchRead.from_entity(batch) if batch else None,
        records=[SalesRecordRead.from_entity(record) for record in records],
        metrics=[SalesMetricRead.from_entity(metric) for metric in metrics],
    )


@router.post("", response_model=SalesDatasetRead, status_code=status.HTTP_201_CREATED)
def import_sales_data(
    task_id: str,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> SalesDatasetRead:
    service = SalesAnalysisService(session, settings)
    service.import_csv(
        task_id=task_id,
        filename=file.filename or "sales.csv",
        content_type=file.content_type,
        stream=file.file,
    )
    return response(service, task_id)


@router.get("", response_model=SalesDatasetRead)
def get_sales_data(
    task_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> SalesDatasetRead:
    return response(SalesAnalysisService(session, settings), task_id)
