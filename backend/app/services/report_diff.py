"""Read-only, bounded line comparison of persisted report versions."""

from difflib import SequenceMatcher

from sqlalchemy.orm import Session

from app.core.errors import DomainError, ResourceNotFoundError
from app.repositories.workflow_repository import WorkflowRepository
from app.schemas.reports import (
    ReportDiffHunk,
    ReportDiffLine,
    ReportDiffRead,
    ReportVersionSummary,
)
from app.services.task_service import TaskService

MAX_CHARACTERS = 500_000
MAX_LINES = 2_000
MAX_MATCH_CELLS = 1_000_000


def normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def lines_of(text: str) -> list[str]:
    if not text:
        return []
    # Keep whitespace and blank lines, but represent final newline independently.
    lines = text.split("\n")
    return lines[:-1] if text.endswith("\n") else lines


def compare_lines(old: str, new: str, context: int) -> tuple[list[ReportDiffHunk], int, int, int]:
    if len(old) + len(new) > MAX_CHARACTERS:
        raise comparison_too_large()
    before, after = lines_of(old), lines_of(new)
    if max(len(before), len(after)) > MAX_LINES:
        raise comparison_too_large()
    # Trim shared edges so small edits in long reports don't cause quadratic work.
    prefix = 0
    while prefix < min(len(before), len(after)) and before[prefix] == after[prefix]:
        prefix += 1
    suffix = 0
    while (
        suffix < min(len(before), len(after)) - prefix
        and before[len(before) - suffix - 1] == after[len(after) - suffix - 1]
    ):
        suffix += 1
    old_end, new_end = len(before) - suffix, len(after) - suffix
    if (old_end - prefix) * (new_end - prefix) > MAX_MATCH_CELLS:
        raise comparison_too_large()
    opcodes = [("equal", 0, prefix, 0, prefix)]
    matcher = SequenceMatcher(None, before[prefix:old_end], after[prefix:new_end], autojunk=False)
    opcodes.extend(
        (kind, i + prefix, end_i + prefix, j + prefix, end_j + prefix)
        for kind, i, end_i, j, end_j in matcher.get_opcodes()
    )
    opcodes.append(("equal", old_end, len(before), new_end, len(after)))
    rows: list[ReportDiffLine] = []
    for kind, i, end_i, j, end_j in opcodes:
        if kind == "equal":
            rows.extend(
                ReportDiffLine(kind="context", old_line=a + 1, new_line=b + 1, text=before[a])
                for a, b in zip(range(i, end_i), range(j, end_j), strict=True)
            )
        else:
            rows.extend(
                ReportDiffLine(kind="removed", old_line=a + 1, new_line=None, text=before[a])
                for a in range(i, end_i)
            )
            rows.extend(
                ReportDiffLine(kind="added", old_line=None, new_line=b + 1, text=after[b])
                for b in range(j, end_j)
            )
    intervals: list[list[int]] = []
    old_counts, new_counts = [0], [0]
    for index, row in enumerate(rows):
        old_counts.append(old_counts[-1] + (row.old_line is not None))
        new_counts.append(new_counts[-1] + (row.new_line is not None))
        if row.kind == "context":
            continue
        start, end = max(0, index - context), min(len(rows), index + context + 1)
        if intervals and start <= intervals[-1][1]:
            intervals[-1][1] = end
        else:
            intervals.append([start, end])
    hunks = []
    for start, end in intervals:
        old_count = old_counts[end] - old_counts[start]
        new_count = new_counts[end] - new_counts[start]
        hunks.append(
            ReportDiffHunk(
                old_start=old_counts[start] + (old_count > 0),
                old_count=old_count,
                new_start=new_counts[start] + (new_count > 0),
                new_count=new_count,
                lines=rows[start:end],
            )
        )
    added = sum(row.kind == "added" for row in rows)
    removed = sum(row.kind == "removed" for row in rows)
    return hunks, added, removed, len(before) - removed


def comparison_too_large() -> DomainError:
    return DomainError(
        "report_comparison_too_large", "Report comparison exceeds processing limits", 413
    )


class ReportDiffService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.reports = WorkflowRepository(session)

    def compare(
        self, task_id: str, report_id: str, base_report_id: str | None = None, context: int = 3
    ) -> ReportDiffRead:
        TaskService(self.session).get_task(task_id)
        target = self.reports.get_report(task_id, report_id)
        if target is None:
            raise ResourceNotFoundError("report", report_id)
        base = (
            self.reports.get_report(task_id, base_report_id)
            if base_report_id is not None
            else self.reports.previous_report(task_id, target.version)
        )
        if base_report_id is not None and base is None:
            raise ResourceNotFoundError("report", base_report_id)
        if base is not None and base.version >= target.version:
            raise DomainError(
                "invalid_report_comparison", "Base report must be older than target report", 422
            )
        old = normalize(base.content_md) if base else ""
        new = normalize(target.content_md)
        hunks, added, removed, unchanged = (
            compare_lines(old, new, context) if base else ([], 0, 0, 0)
        )
        return ReportDiffRead(
            base=ReportVersionSummary.model_validate(base) if base else None,
            target=ReportVersionSummary.model_validate(target),
            has_changes=base is not None and old != new,
            added_lines=added,
            removed_lines=removed,
            unchanged_lines=unchanged,
            base_ends_with_newline=old.endswith("\n"),
            target_ends_with_newline=new.endswith("\n"),
            hunks=hunks,
        )
