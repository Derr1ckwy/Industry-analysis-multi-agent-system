import asyncio
import json
from time import monotonic

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_app_settings,
    get_session,
    get_workflow_graph,
    get_workflow_runner,
)
from app.core.config import Settings
from app.domain.enums import TaskStatus
from app.schemas.tasks import (
    HumanReviewCreate,
    TaskCreate,
    TaskEventRead,
    TaskList,
    TaskRead,
    WorkflowStateRead,
)
from app.services.task_service import TaskService
from app.services.workflow_runner import WorkflowRunner
from app.services.workflow_service import WorkflowService

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
def create_task(request: TaskCreate, session: Session = Depends(get_session)) -> TaskRead:
    task = TaskService(session).create_task(request)
    return TaskRead.from_entity(task)


@router.get("", response_model=TaskList)
def list_tasks(
    task_status: TaskStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> TaskList:
    tasks, total = TaskService(session).list_tasks(
        status=task_status,
        limit=limit,
        offset=offset,
    )
    return TaskList(
        items=[TaskRead.from_entity(task) for task in tasks],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{task_id}", response_model=TaskRead)
def get_task(task_id: str, session: Session = Depends(get_session)) -> TaskRead:
    task = TaskService(session).get_task(task_id)
    return TaskRead.from_entity(task)


@router.post("/{task_id}/cancel", response_model=TaskRead)
def cancel_task(
    task_id: str, runner: WorkflowRunner = Depends(get_workflow_runner)
) -> TaskRead:
    return runner.cancel(task_id)


@router.post(
    "/{task_id}/start", response_model=WorkflowStateRead, status_code=status.HTTP_202_ACCEPTED
)
def start_task(
    task_id: str,
    runner: WorkflowRunner = Depends(get_workflow_runner),
) -> WorkflowStateRead:
    return runner.submit(task_id, "start")


@router.post(
    "/{task_id}/retry", response_model=WorkflowStateRead, status_code=status.HTTP_202_ACCEPTED
)
def retry_task(
    task_id: str,
    runner: WorkflowRunner = Depends(get_workflow_runner),
) -> WorkflowStateRead:
    return runner.submit(task_id, "retry")


@router.get("/{task_id}/workflow", response_model=WorkflowStateRead)
def get_workflow_state(
    task_id: str,
    session: Session = Depends(get_session),
    graph=Depends(get_workflow_graph),
    settings: Settings = Depends(get_app_settings),
) -> WorkflowStateRead:
    return WorkflowService(session, graph, settings.storage_dir).get_state(task_id)


@router.post(
    "/{task_id}/reviews", response_model=WorkflowStateRead, status_code=status.HTTP_202_ACCEPTED
)
def submit_human_review(
    task_id: str,
    request: HumanReviewCreate,
    runner: WorkflowRunner = Depends(get_workflow_runner),
) -> WorkflowStateRead:
    return runner.submit(task_id, "review", request)


@router.get("/{task_id}/events", response_model=list[TaskEventRead])
def list_task_events(
    task_id: str,
    session: Session = Depends(get_session),
) -> list[TaskEventRead]:
    events = TaskService(session).list_events(task_id)
    return [TaskEventRead.from_entity(event) for event in events]


@router.get("/{task_id}/events/stream", response_class=StreamingResponse)
def stream_task_events(
    task_id: str,
    request: Request,
    after: int = Query(default=0, ge=0),
    follow: bool = Query(default=True),
    last_event_id: int | None = Header(default=None, alias="Last-Event-ID", ge=0),
    session: Session = Depends(get_session),
) -> StreamingResponse:
    TaskService(session).get_task(task_id)
    database = request.app.state.database
    settings: Settings = request.app.state.settings

    async def event_stream():
        last_sequence = max(after, last_event_id or 0)
        last_emit = monotonic()
        while True:
            with database.session() as event_session:
                repository = TaskService(event_session).repository
                events = repository.list_events(
                    task_id, after_sequence=last_sequence
                )
                task = repository.get(task_id)

            for event in events:
                last_sequence = event.sequence
                payload = TaskEventRead.from_entity(event).model_dump(mode="json")
                yield (
                    f"id: {event.sequence}\n"
                    "event: task\n"
                    f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                )
                last_emit = monotonic()

            terminal = task is None or task.status in {
                TaskStatus.COMPLETED.value,
                TaskStatus.CANCELLED.value,
                TaskStatus.FAILED.value,
            }
            if not follow or terminal or await request.is_disconnected():
                break
            if monotonic() - last_emit >= settings.sse_heartbeat_seconds:
                yield ": heartbeat\n\n"
                last_emit = monotonic()
            await asyncio.sleep(settings.sse_poll_interval_seconds)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
