from enum import StrEnum


class TaskStatus(StrEnum):
    CREATED = "created"
    QUEUED = "queued"
    PLANNING = "planning"
    COLLECTING = "collecting"
    WRITING = "writing"
    VERIFYING = "verifying"
    AI_REVIEW = "ai_review"
    WAITING_HUMAN = "waiting_human"
    PUBLISHING = "publishing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_TASK_STATUSES = {
    TaskStatus.COMPLETED.value,
    TaskStatus.CANCELLED.value,
}

ACTIVE_TASK_STATUSES = {
    TaskStatus.QUEUED.value,
    TaskStatus.PLANNING.value,
    TaskStatus.COLLECTING.value,
    TaskStatus.WRITING.value,
    TaskStatus.VERIFYING.value,
    TaskStatus.AI_REVIEW.value,
    TaskStatus.PUBLISHING.value,
}


class SourceType(StrEnum):
    FILE = "file"
    URL = "url"


class SourceStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
