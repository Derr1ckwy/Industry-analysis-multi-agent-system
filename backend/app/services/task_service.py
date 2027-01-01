from sqlalchemy.orm import Session

from app.core.errors import InvalidTransitionError, ResourceNotFoundError
from app.domain.enums import TERMINAL_TASK_STATUSES, TaskStatus
from app.domain.models import ResearchTask, TaskEvent
from app.repositories.task_repository import TaskRepository
from app.schemas.tasks import TaskCreate


class TaskService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repository = TaskRepository(session)

    def create_task(self, request: TaskCreate) -> ResearchTask:
        topic = request.topic
        if request.report_month and not topic:
            topic = f"{request.report_month} {request.statistical_object}销量分析"
        task = ResearchTask(
            topic=topic,
            report_month=request.report_month,
            statistical_object=request.statistical_object,
            statistical_caliber=request.statistical_caliber,
            research_goal=request.research_goal,
            audience=request.audience,
            language=request.language,
            report_length=request.report_length,
            time_range=request.time_range,
            custom_outline=request.custom_outline,
            max_revisions=request.max_revisions,
        )
        self.repository.add(task)
        self.session.flush()
        self.repository.add_event(
            task_id=task.id,
            event_type="task.created",
            message="Research task created",
            payload={"status": TaskStatus.CREATED.value},
        )
        self.session.commit()
        self.session.refresh(task)
        return task

    def get_task(self, task_id: str) -> ResearchTask:
        task = self.repository.get(task_id)
        if task is None:
            raise ResourceNotFoundError("task", task_id)
        return task

    def list_tasks(
        self,
        *,
        status: TaskStatus | None,
        limit: int,
        offset: int,
    ) -> tuple[list[ResearchTask], int]:
        status_value = status.value if status else None
        return (
            self.repository.list_tasks(status=status_value, limit=limit, offset=offset),
            self.repository.count(status=status_value),
        )

    def cancel_task(self, task_id: str) -> ResearchTask:
        task = self.get_task(task_id)
        if task.status in TERMINAL_TASK_STATUSES:
            raise InvalidTransitionError(task.status, TaskStatus.CANCELLED.value)

        previous_status = task.status
        task.status = TaskStatus.CANCELLED.value
        task.current_node = None
        self.repository.add_event(
            task_id=task.id,
            event_type="task.cancelled",
            message="Research task cancelled",
            payload={"from_status": previous_status},
        )
        self.session.commit()
        self.session.refresh(task)
        return task

    def list_events(self, task_id: str) -> list[TaskEvent]:
        self.get_task(task_id)
        return self.repository.list_events(task_id)
