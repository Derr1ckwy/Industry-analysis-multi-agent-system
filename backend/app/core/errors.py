class DomainError(Exception):
    """Base exception for expected domain failures."""

    def __init__(self, code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ResourceNotFoundError(DomainError):
    def __init__(self, resource: str, identifier: str) -> None:
        super().__init__(
            code=f"{resource}_not_found",
            message=f"{resource} '{identifier}' does not exist",
            status_code=404,
        )


class InvalidTransitionError(DomainError):
    def __init__(self, current_status: str, target_status: str) -> None:
        super().__init__(
            code="invalid_task_transition",
            message=f"Cannot transition task from '{current_status}' to '{target_status}'",
            status_code=409,
        )


class SourceValidationError(DomainError):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(code=code, message=message, status_code=status_code)


class DuplicateSourceError(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__(code="duplicate_source", message=message, status_code=409)


class SourceOperationError(DomainError):
    def __init__(self, task_status: str) -> None:
        super().__init__(
            code="source_operation_not_allowed",
            message=f"Sources cannot be changed while task status is '{task_status}'",
            status_code=409,
        )


class SourceProcessingError(DomainError):
    def __init__(self, source_status: str) -> None:
        super().__init__(
            code="source_processing_not_allowed",
            message=f"Source cannot be processed while its status is '{source_status}'",
            status_code=409,
        )


class WorkflowStateError(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__(code="workflow_state_error", message=message, status_code=409)


class ReviewConflictError(DomainError):
    def __init__(self) -> None:
        super().__init__(
            code="review_version_conflict",
            message="The report has changed; review the latest version before submitting",
            status_code=409,
        )


class WorkflowCapacityError(DomainError):
    def __init__(self) -> None:
        super().__init__(
            code="workflow_capacity_reached",
            message="The workflow queue is full or shutting down; please try again later",
            status_code=503,
        )
