from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_app_settings, get_sales_collector, get_session
from app.core.config import Settings
from app.core.errors import DomainError
from app.schemas.sales import SalesDataBatchRead, SalesDatasetRead, SalesMetricRead, SalesRecordRead
from app.services.public_sales import CollectionError
from app.services.sales_analysis import SalesAnalysisService

router = APIRouter(prefix="/tasks/{task_id}/sales-data", tags=["sales-data"])


def response(service: SalesAnalysisService, task_id: str) -> SalesDatasetRead:
    batch, records, metrics = service.get_dataset(task_id)
    return SalesDatasetRead(
        batch=SalesDataBatchRead.from_entity(batch) if batch else None,
        records=[SalesRecordRead.from_entity(record) for record in records],
        metrics=[SalesMetricRead.from_entity(metric) for metric in metrics],
        collection=(batch.collection_metadata or None) if batch else None,
    )


@router.post(
    "/collect",
    response_model=SalesDatasetRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
def collect_public_sales_data(
    task_id: str,
    collector=Depends(get_sales_collector),
) -> SalesDatasetRead:
    try:
        result = collector.collect(task_id)
    except CollectionError as exc:
        raise DomainError(
            "auto_sales_collection_failed", "Public sales collection failed", 502
        ) from exc
    return SalesDatasetRead(
        batch=SalesDataBatchRead.from_entity(result["batch"]),
        records=[SalesRecordRead.from_entity(record) for record in result["records"]],
        metrics=[SalesMetricRead.from_entity(metric) for metric in result["metrics"]],
        collection=result["collection"],
    )


@router.post(
    "",
    response_model=SalesDatasetRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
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


@router.get("", response_model=SalesDatasetRead, response_model_exclude_none=True)
def get_sales_data(
    task_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> SalesDatasetRead:
    return response(SalesAnalysisService(session, settings), task_id)
