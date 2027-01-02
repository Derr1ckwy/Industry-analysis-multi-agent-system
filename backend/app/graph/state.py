from typing import Any, TypedDict


class ResearchState(TypedDict, total=False):
    task_id: str
    topic: str
    requirements: dict[str, Any]
    source_ids: list[str]
    report_month: str | None
    statistical_object: str
    statistical_caliber: str
    sales_batch_id: str | None
    sales_metrics: list[dict[str, Any]]
    sales_trend: list[dict[str, Any]]
    topic_metrics: list[dict[str, Any]]
    outline: list[dict[str, Any]]
    evidence_items: list[dict[str, Any]]
    draft_markdown: str
    citation_review: dict[str, Any]
    ai_review: dict[str, Any]
    human_review: dict[str, Any]
    revision_feedback: str
    revision_count: int
    max_revisions: int
    final_report: str
    status: str
    errors: list[dict[str, Any]]
    metrics: dict[str, Any]


def create_initial_state(
    *,
    task_id: str,
    topic: str,
    requirements: dict[str, Any] | None = None,
    source_ids: list[str] | None = None,
    report_month: str | None = None,
    statistical_object: str = "中国新能源汽车",
    statistical_caliber: str = "批发销量（含出口）",
    sales_batch_id: str | None = None,
    max_revisions: int = 2,
) -> ResearchState:
    return ResearchState(
        task_id=task_id,
        topic=topic,
        requirements=requirements or {},
        source_ids=source_ids or [],
        report_month=report_month,
        statistical_object=statistical_object,
        statistical_caliber=statistical_caliber,
        sales_batch_id=sales_batch_id,
        sales_metrics=[],
        sales_trend=[],
        topic_metrics=[],
        outline=[],
        evidence_items=[],
        draft_markdown="",
        citation_review={},
        ai_review={},
        human_review={},
        revision_feedback="",
        revision_count=0,
        max_revisions=max_revisions,
        final_report="",
        status="created",
        errors=[],
        metrics={},
    )
