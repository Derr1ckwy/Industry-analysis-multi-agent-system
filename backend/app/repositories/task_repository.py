from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.models import ResearchTask, TaskEvent


class TaskRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, task: ResearchTask) -> ResearchTask:
        self.session.add(task)
        return task

    def get(self, task_id: str) -> ResearchTask | None:
        return self.session.get(ResearchTask, task_id)

    def list_tasks(
        self,
        *,
        status: str | None,
        limit: int,
        offset: int,
    ) -> list[ResearchTask]:
        statement = select(ResearchTask)
        if status is not None:
            statement = statement.where(ResearchTask.status == status)
        statement = statement.order_by(ResearchTask.created_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(statement))

    def count(self, *, status: str | None) -> int:
        statement = select(func.count()).select_from(ResearchTask)
        if status is not None:
            statement = statement.where(ResearchTask.status == status)
        return int(self.session.scalar(statement) or 0)

    def next_event_sequence(self, task_id: str) -> int:
        self.session.flush()
        statement = select(func.max(TaskEvent.sequence)).where(TaskEvent.task_id == task_id)
        return int(self.session.scalar(statement) or 0) + 1

    def add_event(
        self,
        *,
        task_id: str,
        event_type: str,
        message: str,
        node: str | None = None,
        payload: dict | None = None,
    ) -> TaskEvent:
        event = TaskEvent(
            task_id=task_id,
            sequence=self.next_event_sequence(task_id),
            event_type=event_type,
            node=node,
            message=message,
            payload=payload or {},
        )
        self.session.add(event)
        return event

    def list_events(self, task_id: str, *, after_sequence: int = 0) -> list[TaskEvent]:
        statement = (
            select(TaskEvent)
            .where(
                TaskEvent.task_id == task_id,
                TaskEvent.sequence > after_sequence,
            )
            .order_by(TaskEvent.sequence.asc())
        )
        return list(self.session.scalars(statement))
