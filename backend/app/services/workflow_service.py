from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import InvalidTransitionError, ReviewConflictError, WorkflowStateError
from app.domain.enums import TaskStatus
from app.domain.models import ResearchTask, WorkflowRun, uuid_string
from app.graph.state import ResearchState, create_initial_state
from app.repositories.sales_repository import SalesRepository
from app.repositories.task_repository import TaskRepository
from app.repositories.workflow_repository import WorkflowRepository
from app.schemas.tasks import HumanReviewCreate, WorkflowStateRead
from app.services.task_service import TaskService


class WorkflowService:
    def __init__(self, session: Session, graph, storage_dir: Path | None = None) -> None:
        self.session = session
        self.graph = graph
        self.storage_dir = storage_dir
        self.tasks = TaskRepository(session)
        self.workflow = WorkflowRepository(session, storage_dir)

    def prepare_start(self, task_id: str) -> WorkflowRun:
        task = TaskService(self.session).get_task(task_id)
        if task.status != TaskStatus.CREATED.value:
            raise InvalidTransitionError(task.status, TaskStatus.PLANNING.value)

        source_ids = self.workflow.list_source_ids(task.id)
        sales_batch_id = None
        if task.report_month:
            sales_batch = SalesRepository(self.session).latest_batch(task.id)
            if sales_batch is None or sales_batch.status != "ready":
                raise WorkflowStateError("A validated sales data batch is required before starting")
            sales_batch_id = sales_batch.id
        initial_state = create_initial_state(
            task_id=task.id,
            topic=task.topic,
            requirements={
                "research_goal": task.research_goal,
                "audience": task.audience,
                "language": task.language,
                "report_length": task.report_length,
                "time_range": task.time_range,
                "custom_outline": task.custom_outline,
            },
            source_ids=source_ids,
            report_month=task.report_month,
            statistical_object=task.statistical_object,
            statistical_caliber=task.statistical_caliber,
            sales_batch_id=sales_batch_id,
            max_revisions=task.max_revisions,
        )
        return self._queue(
            task,
            operation="start",
            payload=dict(initial_state),
            event_type="workflow.queued",
        )

    def get_state(self, task_id: str) -> WorkflowStateRead:
        task = TaskService(self.session).get_task(task_id)
        snapshot = self.graph.get_state(self._config(task.id))
        if not snapshot.values:
            return self._response(task, {}, ())
        return self._response(task, snapshot.values, snapshot.next)

    def prepare_review(self, task_id: str, request: HumanReviewCreate) -> WorkflowRun:
        task = TaskService(self.session).get_task(task_id)
        if task.status != TaskStatus.WAITING_HUMAN.value:
            raise InvalidTransitionError(task.status, TaskStatus.WAITING_HUMAN.value)

        config = self._config(task.id)
        snapshot = self.graph.get_state(config)
        if not snapshot.values or "human_review" not in snapshot.next:
            raise WorkflowStateError(
                "The workflow checkpoint is missing or is not waiting for human review"
            )

        reviewed_report = self.workflow.latest_report(task.id)
        # Called under the runner lock, before any review/event/run is written.
        if reviewed_report is None or reviewed_report.id != request.expected_report_id:
            raise ReviewConflictError()
        self.workflow.add_review(
            task_id=task.id,
            report_version_id=reviewed_report.id,
            reviewer_type="human",
            decision=request.action,
            comments=request.feedback,
        )
        return self._queue(
            task,
            operation="review",
            payload=request.model_dump(exclude_none=True),
            event_type="workflow.review_queued",
        )

    def prepare_retry(self, task_id: str) -> WorkflowRun:
        task = TaskService(self.session).get_task(task_id)
        if task.status != TaskStatus.FAILED.value:
            raise InvalidTransitionError(task.status, TaskStatus.QUEUED.value)
        previous = self.workflow.latest_run(task_id)
        if previous is None:
            raise WorkflowStateError("There is no persisted execution request to retry")
        return self._queue(
            task,
            operation=previous.operation,
            payload=dict(previous.input_payload),
            event_type="workflow.retry_queued",
            review_id=previous.input_payload.get("_review_id"),
        )

    def _queue(
        self,
        task: ResearchTask,
        *,
        operation: str,
        payload: dict,
        event_type: str,
        review_id: str | None = None,
    ) -> WorkflowRun:
        run_id = uuid_string()
        if operation == "review":
            payload["_review_id"] = review_id or run_id
        run = WorkflowRun(
            id=run_id,
            task_id=task.id,
            operation=operation,
            input_payload=payload,
        )
        self.session.add(run)
        task.status = TaskStatus.QUEUED.value
        task.current_node = None
        task.last_error = None
        self.tasks.add_event(
            task_id=task.id,
            event_type=event_type,
            message="Workflow execution request queued",
            payload={"run_id": run.id, "operation": operation},
        )
        self.session.commit()
        return run

    def persist_snapshot(
        self,
        task: ResearchTask,
        state: ResearchState,
        next_steps: tuple[str, ...],
    ) -> WorkflowStateRead:
        waiting_for_human = "human_review" in next_steps
        completed = not next_steps and state.get("status") == TaskStatus.COMPLETED.value
        previous_report = self.workflow.latest_report(task.id)
        draft = state.get("draft_markdown", "")
        human_edited = bool(
            completed and str(state.get("human_review", {}).get("edited_content", "")).strip()
        )

        report = previous_report
        if draft and (previous_report is None or previous_report.content_md != draft):
            report = self.workflow.add_report(
                task_id=task.id,
                content_md=draft,
                created_by="human" if human_edited else "workflow",
                status="published" if completed else "draft",
                evidence_items=state.get("evidence_items"),
                sales_batch_id=state.get("sales_batch_id"),
                sales_metrics=state.get("sales_metrics"),
                sales_trend=state.get("sales_trend"),
                topic_metrics=state.get("topic_metrics", []),
            )
        elif report is not None and completed:
            report.status = "published"

        ai_review = state.get("ai_review", {})
        if (
            ai_review
            and report is not None
            and not human_edited
            and not self.workflow.has_review(report.id, "ai")
        ):
            self.workflow.add_review(
                task_id=task.id,
                report_version_id=report.id,
                reviewer_type="ai",
                decision=str(ai_review.get("decision", "unknown")),
                comments=str(ai_review.get("comments", "")),
                scores=ai_review.get("scores", {}),
            )

        if completed:
            task.status = TaskStatus.COMPLETED.value
            task.current_node = None
            event_type = "workflow.completed"
            message = "Research workflow completed"
        elif waiting_for_human:
            task.status = TaskStatus.WAITING_HUMAN.value
            task.current_node = "human_review"
            event_type = "workflow.paused"
            message = "Workflow is waiting for human review"
        else:
            graph_status = str(state.get("status", TaskStatus.FAILED.value))
            task.status = graph_status
            task.current_node = next_steps[0] if next_steps else None
            event_type = "workflow.updated"
            message = "Research workflow state updated"

        task.revision_count = int(state.get("revision_count", 0))
        task.last_error = None
        self.persist_usages(task.id, state.get("metrics", {}))
        self.tasks.add_event(
            task_id=task.id,
            event_type=event_type,
            node=task.current_node,
            message=message,
            payload={
                "status": task.status,
                "revision_count": task.revision_count,
                "report_version": report.version if report else None,
            },
        )
        self.session.commit()
        self.session.refresh(task)
        return self._response(task, state, next_steps)

    def record_node(
        self,
        task: ResearchTask,
        node: str,
        output: dict,
        *,
        evidence_items: list[dict] | None = None,
        sales_batch_id: str | None = None,
        sales_metrics: list[dict] | None = None,
        sales_trend: list[dict] | None = None,
        topic_metrics: list[dict] | None = None,
    ) -> None:
        # Publication becomes visible only after the whole run is finalized.
        graph_status = str(output.get("status", task.status))
        task.status = "publishing" if graph_status == "completed" else graph_status
        task.current_node = node
        task.revision_count = int(output.get("revision_count", task.revision_count))
        draft = output.get("draft_markdown")
        report = self.workflow.latest_report(task.id)
        if draft and (report is None or report.content_md != draft):
            human_edited = bool(output.get("human_review", {}).get("edited_content"))
            report = self.workflow.add_report(
                task_id=task.id,
                content_md=draft,
                created_by="human" if human_edited else "workflow",
                status="draft",
                evidence_items=evidence_items,
                sales_batch_id=sales_batch_id,
                sales_metrics=sales_metrics,
                sales_trend=sales_trend,
                topic_metrics=topic_metrics,
            )
        ai_review = output.get("ai_review")
        if ai_review and report and not self.workflow.has_review(report.id, "ai"):
            self.workflow.add_review(
                task_id=task.id,
                report_version_id=report.id,
                reviewer_type="ai",
                decision=ai_review.get("decision", "unknown"),
                comments=ai_review.get("comments", ""),
                scores=ai_review.get("scores", {}),
            )
        self.persist_usages(task.id, output.get("metrics", {}))
        self.tasks.add_event(
            task_id=task.id,
            event_type="node.completed",
            node=node,
            message=f"Workflow node '{node}' completed",
            payload={
                "status": task.status,
                "revision_count": task.revision_count,
                "updated_fields": sorted(output),
            },
        )
        self.session.commit()

    def persist_usages(self, task_id: str, metrics: dict) -> None:
        usages = metrics.get("model_usages", [])
        for usage in usages[self.workflow.model_usage_count(task_id) :]:
            self.workflow.add_model_usage(task_id=task_id, usage=usage)

    @staticmethod
    def _config(task_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": task_id}, "recursion_limit": 100}

    @staticmethod
    def _response(
        task: ResearchTask,
        state: ResearchState,
        next_steps: tuple[str, ...],
    ) -> WorkflowStateRead:
        return WorkflowStateRead(
            task_id=task.id,
            status=TaskStatus(task.status),
            current_node=task.current_node,
            revision_count=task.revision_count,
            max_revisions=task.max_revisions,
            next_steps=list(next_steps),
            outline=state.get("outline", []),
            report_month=state.get("report_month"),
            statistical_object=state.get("statistical_object", "中国新能源汽车"),
            statistical_caliber=state.get("statistical_caliber", "批发销量（含出口）"),
            sales_batch_id=state.get("sales_batch_id"),
            sales_metrics=state.get("sales_metrics", []),
            sales_trend=state.get("sales_trend", []),
            topic_metrics=state.get("topic_metrics", []),
            evidence_items=state.get("evidence_items", []),
            draft_markdown=state.get("draft_markdown", ""),
            citation_review=state.get("citation_review", {}),
            final_report=(
                state.get("final_report", "") if task.status == TaskStatus.COMPLETED.value else ""
            ),
            ai_review=state.get("ai_review", {}),
            human_review=state.get("human_review", {}),
            metrics=state.get("metrics", {}),
        )
