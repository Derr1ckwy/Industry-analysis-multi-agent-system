from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.enums import TaskStatus
from app.domain.models import ResearchTask, TaskEvent


class TaskCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    topic: str = Field(default="", max_length=200)
    report_month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    statistical_object: str = Field(default="中国新能源汽车", min_length=2, max_length=100)
    statistical_caliber: str = Field(default="批发销量（含出口）", min_length=2, max_length=100)
    research_goal: str = Field(default="", max_length=2000)
    audience: str = Field(default="general", min_length=1, max_length=100)
    language: Literal["zh-CN", "en-US"] = "zh-CN"
    report_length: int = Field(default=5000, ge=1000, le=30000)
    time_range: str | None = Field(default=None, max_length=100)
    custom_outline: list[str] = Field(default_factory=list, max_length=20)
    max_revisions: int = Field(default=2, ge=0, le=10)

    @model_validator(mode="after")
    def legacy_topic_or_sales_month_required(self) -> "TaskCreate":
        if not self.topic and not self.report_month:
            raise ValueError("A report month is required for a sales analysis task")
        if self.report_month and self.language != "zh-CN":
            raise ValueError("Sales analysis reports currently support zh-CN only")
        return self

    @field_validator("custom_outline")
    @classmethod
    def normalize_outline(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value if item.strip()]
        if any(len(item) > 200 for item in normalized):
            raise ValueError("Each outline item must contain at most 200 characters")
        return normalized


class TaskRead(BaseModel):
    id: str
    topic: str
    report_month: str | None
    statistical_object: str
    statistical_caliber: str
    research_goal: str
    audience: str
    language: str
    report_length: int
    time_range: str | None
    custom_outline: list[str]
    status: TaskStatus
    current_node: str | None
    revision_count: int
    max_revisions: int
    last_error: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_entity(cls, task: ResearchTask) -> "TaskRead":
        return cls(
            id=task.id,
            topic=task.topic,
            report_month=task.report_month,
            statistical_object=task.statistical_object,
            statistical_caliber=task.statistical_caliber,
            research_goal=task.research_goal,
            audience=task.audience,
            language=task.language,
            report_length=task.report_length,
            time_range=task.time_range,
            custom_outline=task.custom_outline,
            status=TaskStatus(task.status),
            current_node=task.current_node,
            revision_count=task.revision_count,
            max_revisions=task.max_revisions,
            last_error=task.last_error,
            created_at=task.created_at,
            updated_at=task.updated_at,
        )


class TaskList(BaseModel):
    items: list[TaskRead]
    total: int
    limit: int
    offset: int


class TaskEventRead(BaseModel):
    sequence: int
    event_type: str
    node: str | None
    message: str
    payload: dict
    created_at: datetime

    @classmethod
    def from_entity(cls, event: TaskEvent) -> "TaskEventRead":
        return cls(
            sequence=event.sequence,
            event_type=event.event_type,
            node=event.node,
            message=event.message,
            payload=event.payload,
            created_at=event.created_at,
        )


class HumanReviewCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    expected_report_id: str = Field(min_length=1, max_length=36)
    action: Literal["approve", "reject"]
    feedback: str = Field(default="", max_length=5000)
    edited_content: str | None = Field(default=None, max_length=200_000)

    @model_validator(mode="after")
    def rejection_requires_feedback(self) -> "HumanReviewCreate":
        if self.action == "reject" and not self.feedback:
            raise ValueError("Feedback is required when rejecting a report")
        return self


class WorkflowStateRead(BaseModel):
    task_id: str
    status: TaskStatus
    current_node: str | None
    revision_count: int
    max_revisions: int
    next_steps: list[str]
    outline: list[dict[str, Any]]
    report_month: str | None
    statistical_object: str
    statistical_caliber: str
    sales_batch_id: str | None
    sales_metrics: list[dict[str, Any]]
    sales_trend: list[dict[str, Any]]
    topic_metrics: list[dict[str, Any]]
    evidence_items: list[dict[str, Any]]
    draft_markdown: str
    citation_review: dict[str, Any]
    final_report: str
    ai_review: dict[str, Any]
    human_review: dict[str, Any]
    metrics: dict[str, Any]
