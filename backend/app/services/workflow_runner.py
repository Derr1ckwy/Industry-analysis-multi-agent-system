from concurrent.futures import Future, ThreadPoolExecutor
from threading import RLock

from langgraph.types import Command
from sqlalchemy import select

from app.core.config import Settings
from app.core.errors import InvalidTransitionError, WorkflowCapacityError
from app.db.database import Database
from app.domain.enums import ACTIVE_TASK_STATUSES, TaskStatus
from app.domain.models import ResearchTask, WorkflowRun
from app.graph.builder import compile_research_graph
from app.repositories.task_repository import TaskRepository
from app.schemas.tasks import HumanReviewCreate, TaskRead, WorkflowStateRead
from app.services.task_service import TaskService
from app.services.workflow_service import WorkflowService

NODE_STATUSES = {
    "planner": "planning",
    "researcher": "collecting",
    "analyst": "writing",
    "verifier": "verifying",
    "reviewer": "ai_review",
    "publisher": "publishing",
}


class ExecutionStopped(Exception):
    """Cooperative stop at a graph node boundary."""


class WorkflowRunner:
    """Single-process worker pool; each database operation owns a short-lived session."""

    def __init__(self, database: Database, agents, checkpointer, settings: Settings) -> None:
        self.database = database
        self.settings = settings
        self.lock = RLock()
        self.closing = False
        self.futures: dict[str, Future] = {}
        self.executor = ThreadPoolExecutor(
            max_workers=settings.workflow_max_workers, thread_name_prefix="research"
        )
        self.graph = compile_research_graph(
            agents, checkpointer=checkpointer, before_node=self.before_node
        )

    def submit(
        self,
        task_id: str,
        operation: str,
        review: HumanReviewCreate | None = None,
    ) -> WorkflowStateRead:
        with self.lock:
            active = self.futures.get(task_id)
            if active is not None and active.done():
                self.futures.pop(task_id)
            elif active is not None:
                raise InvalidTransitionError("running", operation)
            if self.closing or len(self.futures) >= self.settings.workflow_max_pending:
                raise WorkflowCapacityError()
            with self.database.session() as session:
                service = WorkflowService(session, self.graph, self.settings.storage_dir)
                if operation == "start":
                    run = service.prepare_start(task_id)
                elif operation == "review" and review is not None:
                    run = service.prepare_review(task_id, review)
                elif operation == "retry":
                    run = service.prepare_retry(task_id)
                else:
                    raise ValueError("Unknown workflow operation")
                # Capture the accepted state before the worker can change it.
                response = service.get_state(task_id)
                future = self.executor.submit(self._run, run.id)
                self.futures[task_id] = future
                future.add_done_callback(lambda completed: self._forget(task_id, completed))
                return response

    def cancel(self, task_id: str) -> TaskRead:
        with self.lock, self.database.session() as session:
            task = TaskService(session).cancel_task(task_id)
            runs = session.scalars(
                select(WorkflowRun).where(
                    WorkflowRun.task_id == task_id,
                    WorkflowRun.status.in_(["queued", "running"]),
                )
            )
            for run in runs:
                run.status = "cancelled"
            session.commit()
            future = self.futures.get(task_id)
            if future is not None:
                future.cancel()
            return TaskRead.from_entity(task)

    def before_node(self, task_id: str, node: str) -> None:
        with self.lock, self.database.session() as session:
            task = TaskService(session).get_task(task_id)
            self._ensure_running(task)
            task.current_node = node
            task.status = NODE_STATUSES.get(node, task.status)
            TaskRepository(session).add_event(
                task_id=task_id,
                event_type="node.started",
                node=node,
                message=f"Workflow node '{node}' started",
                payload={"status": task.status},
            )
            session.commit()

    def recover_interrupted(self) -> None:
        """Make previous-process work explicitly retryable, without repeating paid calls."""
        with self.lock, self.database.session() as session:
            for run in session.scalars(
                select(WorkflowRun).where(WorkflowRun.status.in_(["queued", "running"]))
            ):
                run.status = "interrupted"
            repository = TaskRepository(session)
            for task in session.scalars(
                select(ResearchTask).where(ResearchTask.status.in_(ACTIVE_TASK_STATUSES))
            ):
                task.status = TaskStatus.FAILED.value
                task.last_error = "Execution interrupted by service restart; retry from checkpoint"
                repository.add_event(
                    task_id=task.id,
                    event_type="workflow.interrupted",
                    node=task.current_node,
                    message=task.last_error,
                )
            session.commit()

    def shutdown(self) -> None:
        with self.lock:
            self.closing = True
        # Let in-flight network calls return; the next node guard stops continuation.
        # Checkpoint/database connections stay open until all workers have exited.
        self.executor.shutdown(wait=True)

    def _forget(self, task_id: str, completed: Future) -> None:
        with self.lock:
            if self.futures.get(task_id) is completed:
                self.futures.pop(task_id)

    def _ensure_running(self, task: ResearchTask) -> None:
        if self.closing or task.status == TaskStatus.CANCELLED.value:
            raise ExecutionStopped()

    def _run(self, run_id: str) -> None:
        try:
            with self.lock, self.database.session() as session:
                run = session.get(WorkflowRun, run_id)
                task = TaskService(session).get_task(run.task_id)
                self._ensure_running(task)
                run.status = "running"
                operation, payload, task_id = run.operation, dict(run.input_payload), task.id
                task.status = "planning" if operation == "start" else "writing"
                TaskRepository(session).add_event(
                    task_id=task_id,
                    event_type="workflow.started",
                    message="Background workflow execution started",
                    payload={
                        "run_id": run_id,
                        "operation": operation,
                        "source_count": len(payload.get("source_ids", [])),
                    },
                )
                session.commit()

            config = WorkflowService._config(task_id)
            snapshot = self.graph.get_state(config)
            graph_input = None
            if not snapshot.values:
                if operation != "start":
                    raise RuntimeError("Review checkpoint is missing")
                graph_input = payload
            elif operation == "review":
                already_applied = snapshot.values.get("human_review", {}).get("_review_id")
                if already_applied != payload.get("_review_id"):
                    graph_input = Command(resume=payload)

            # This graph uses last-value fields (no reducers). Track each node delta so
            # a draft and its evidence are persisted together even if a later node fails.
            evidence_items = snapshot.values.get("evidence_items", [])
            sales_batch_id = snapshot.values.get("sales_batch_id")
            sales_metrics = snapshot.values.get("sales_metrics", [])
            sales_trend = snapshot.values.get("sales_trend", [])
            topic_metrics = snapshot.values.get("topic_metrics", [])
            for update in self.graph.stream(graph_input, config, stream_mode="updates"):
                if not isinstance(update, dict):
                    continue
                for node, output in update.items():
                    if node == "__interrupt__" or not isinstance(output, dict):
                        continue
                    evidence_items = output.get("evidence_items", evidence_items)
                    sales_batch_id = output.get("sales_batch_id", sales_batch_id)
                    sales_metrics = output.get("sales_metrics", sales_metrics)
                    sales_trend = output.get("sales_trend", sales_trend)
                    topic_metrics = output.get("topic_metrics", topic_metrics)
                    with self.lock, self.database.session() as session:
                        task = TaskService(session).get_task(task_id)
                        if self.closing or task.status == TaskStatus.CANCELLED.value:
                            # A completed network call can still incur usage after cancellation.
                            WorkflowService(
                                session, self.graph, self.settings.storage_dir
                            ).persist_usages(task_id, output.get("metrics", {}))
                            session.commit()
                        self._ensure_running(task)
                        WorkflowService(session, self.graph, self.settings.storage_dir).record_node(
                            task,
                            node,
                            output,
                            evidence_items=evidence_items,
                            sales_batch_id=sales_batch_id,
                            sales_metrics=sales_metrics,
                            sales_trend=sales_trend,
                            topic_metrics=topic_metrics,
                        )

            snapshot = self.graph.get_state(config)
            with self.lock, self.database.session() as session:
                task = TaskService(session).get_task(task_id)
                self._ensure_running(task)
                run = session.get(WorkflowRun, run_id)
                run.status = "finished"
                WorkflowService(session, self.graph, self.settings.storage_dir).persist_snapshot(
                    task, snapshot.values, snapshot.next
                )
        except Exception as exc:
            self._fail_run(run_id, exc)

    def _fail_run(self, run_id: str, exc: Exception) -> None:
        with self.lock, self.database.session() as session:
            run = session.get(WorkflowRun, run_id)
            task = TaskService(session).get_task(run.task_id)
            if task.status == TaskStatus.CANCELLED.value:
                run.status = "cancelled"
            else:
                run.status = "interrupted" if isinstance(exc, ExecutionStopped) else "failed"
                task.status = TaskStatus.FAILED.value
                # Exception text may include credentials or private provider payloads.
                task.last_error = f"Execution stopped ({type(exc).__name__}); retry from checkpoint"
                repository = TaskRepository(session)
                if task.current_node and not isinstance(exc, ExecutionStopped):
                    repository.add_event(
                        task_id=task.id,
                        event_type="node.failed",
                        node=task.current_node,
                        message="Workflow node failed",
                        payload={"error_type": type(exc).__name__},
                    )
                repository.add_event(
                    task_id=task.id,
                    event_type="workflow.failed",
                    node=task.current_node,
                    message=task.last_error,
                    payload={"error_type": type(exc).__name__, "run_id": run_id},
                )
            session.commit()
