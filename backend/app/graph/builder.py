from collections.abc import Callable
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graph.agents import ResearchAgentSuite
from app.graph.state import ResearchState
from app.services.report_quality import report_quality_metrics


def build_research_workflow(
    agents: ResearchAgentSuite,
    *,
    before_node: Callable[[str, str], None] | None = None,
) -> StateGraph:
    workflow = StateGraph(ResearchState)

    def planner_node(state: ResearchState) -> dict[str, Any]:
        return {"outline": agents.plan(state), "status": "planning"}

    def researcher_node(state: ResearchState) -> dict[str, Any]:
        result = agents.research(state)
        if isinstance(result, dict):
            return {**result, "status": "collecting"}
        return {"evidence_items": result, "status": "collecting"}

    def analyst_node(state: ResearchState) -> dict[str, Any]:
        result = agents.write(state)
        if isinstance(result, str):
            return {"draft_markdown": result, "status": "writing"}
        content = str(result.get("content", "")).strip()

        if not content:
            raise ValueError("Analyst returned empty report content")
        metrics = dict(state.get("metrics", {}))
        usages = result.get("usages")
        model_usages = list(metrics.get("model_usages", []))
        usage = result.get("usage")
        if isinstance(usages, list):
            model_usages.extend(item for item in usages if isinstance(item, dict))
        if isinstance(usage, dict):
            model_usages.append(usage)
        metrics["report_quality"] = report_quality_metrics(content)
        metrics["model_usages"] = model_usages
        return {
            "draft_markdown": content,
            "metrics": metrics,
            "status": "writing",
        }

    def verifier_node(state: ResearchState) -> dict[str, Any]:
        return {"citation_review": agents.verify(state), "status": "verifying"}

    def reviewer_node(state: ResearchState) -> dict[str, Any]:
        result = dict(agents.review(state))
        content = state.get("draft_markdown", "")
        usage = result.pop("_model_usage", None)
        decision = str(result.get("decision", "reject")).lower()
        if decision not in {"pass", "reject"}:
            raise ValueError("Reviewer decision must be 'pass' or 'reject'")

        metrics = dict(state.get("metrics", {}))
        usages = result.get("usages")
        model_usages = list(metrics.get("model_usages", []))
        if isinstance(usages, list):
            model_usages.extend(item for item in usages if isinstance(item, dict))
        if isinstance(usage, dict):
            model_usages.append(usage)
        metrics["report_quality"] = report_quality_metrics(content)
        metrics["model_usages"] = model_usages
        updates: dict[str, Any] = {
            "ai_review": result,
            "metrics": metrics,
            "status": "ai_review",
        }
        if decision == "reject":
            can_revise = state.get("revision_count", 0) < state.get("max_revisions", 0)
            updates["ai_review"] = {**result, "should_revise": can_revise}
            if can_revise:
                updates["revision_count"] = state.get("revision_count", 0) + 1
            updates["revision_feedback"] = str(result.get("comments", "")).strip()
        return updates

    def human_review_node(state: ResearchState) -> dict[str, Any]:
        response = interrupt(
            {
                "task_id": state["task_id"],
                "draft_markdown": state.get("draft_markdown", ""),
                "ai_review": state.get("ai_review", {}),
                "revision_count": state.get("revision_count", 0),
            }
        )
        if isinstance(response, str):
            response = {"action": response}
        if not isinstance(response, dict):
            raise ValueError("Human review response must be a mapping")

        action = str(response.get("action", "")).lower()
        if action not in {"approve", "reject"}:
            raise ValueError("Human review action must be 'approve' or 'reject'")

        updates: dict[str, Any] = {
            "human_review": response,
            "status": "publishing" if action == "approve" else "writing",
        }
        edited_content = str(response.get("edited_content", "")).strip()
        if action == "approve" and edited_content:
            updates["draft_markdown"] = edited_content
        if action == "reject":
            updates["revision_count"] = state.get("revision_count", 0) + 1
            updates["revision_feedback"] = str(response.get("feedback", "")).strip()
        return updates

    def publisher_node(state: ResearchState) -> dict[str, Any]:
        return {
            "final_report": agents.publish(state),
            "status": "completed",
        }

    def route_after_ai_review(state: ResearchState) -> str:
        decision = str(state.get("ai_review", {}).get("decision", "reject")).lower()
        should_revise = bool(state.get("ai_review", {}).get("should_revise", False))
        if decision == "reject" and should_revise:
            return "analyst"
        return "human_review"

    def route_after_human_review(state: ResearchState) -> str:
        action = str(state.get("human_review", {}).get("action", "reject")).lower()
        return "publisher" if action == "approve" else "analyst"

    def add_node(name: str, handler) -> None:
        def guarded_node(state: ResearchState) -> dict[str, Any]:
            if before_node is not None:
                before_node(state["task_id"], name)
            return handler(state)

        workflow.add_node(name, guarded_node)

    add_node("planner", planner_node)
    add_node("researcher", researcher_node)
    add_node("analyst", analyst_node)
    add_node("verifier", verifier_node)
    add_node("reviewer", reviewer_node)
    add_node("human_review", human_review_node)
    add_node("publisher", publisher_node)

    workflow.add_edge(START, "planner")
    workflow.add_edge("planner", "researcher")
    workflow.add_edge("researcher", "analyst")
    workflow.add_edge("analyst", "verifier")
    workflow.add_edge("verifier", "reviewer")
    workflow.add_conditional_edges(
        "reviewer",
        route_after_ai_review,
        {"analyst": "analyst", "human_review": "human_review"},
    )
    workflow.add_conditional_edges(
        "human_review",
        route_after_human_review,
        {"analyst": "analyst", "publisher": "publisher"},
    )
    workflow.add_edge("publisher", END)
    return workflow


def compile_research_graph(agents: ResearchAgentSuite, *, checkpointer=None, before_node=None):
    """Return an executable graph; callers never invoke an uncompiled StateGraph."""

    workflow = build_research_workflow(agents, before_node=before_node)
    return workflow.compile(checkpointer=checkpointer)
