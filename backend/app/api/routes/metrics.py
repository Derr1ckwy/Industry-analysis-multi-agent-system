from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.repositories.workflow_repository import WorkflowRepository
from app.schemas.metrics import ModelUsageRead
from app.services.task_service import TaskService

router = APIRouter(prefix="/tasks/{task_id}/model-usages", tags=["metrics"])


@router.get("", response_model=list[ModelUsageRead])
def list_model_usages(
    task_id: str,
    session: Session = Depends(get_session),
) -> list[ModelUsageRead]:
    TaskService(session).get_task(task_id)
    usages = WorkflowRepository(session).list_model_usages(task_id)
    return [ModelUsageRead.from_entity(usage) for usage in usages]
