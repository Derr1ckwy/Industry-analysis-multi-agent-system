from typing import Any
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graph.agents import DeterministicAgentSuite
from app.graph.builder import compile_research_graph
from app.graph.state import ResearchState, create_initial_state


class ScriptedAgentSuite(DeterministicAgentSuite):
    def __init__(self, review_decisions: list[str]) -> None:
        self.review_decisions = review_decisions
        self.review_calls = 0
        self.write_calls = 0

    def write(self, state: ResearchState) -> str:
        self.write_calls += 1
        return super().write(state)

    def review(self, state: ResearchState) -> dict[str, Any]:
        index = min(self.review_calls, len(self.review_decisions) - 1)
        decision = self.review_decisions[index]
        self.review_calls += 1
        return {
            "decision": decision,
            "comments": "请补充证据" if decision == "reject" else "审查通过",
            "scores": {"structure": 0.8},
        }


def graph_config() -> dict:
    return {"configurable": {"thread_id": str(uuid4())}}


def initial_state(*, max_revisions: int = 2) -> ResearchState:
    return create_initial_state(
        task_id=str(uuid4()),
        topic="新能源汽车产业趋势",
        source_ids=["source-1"],
        max_revisions=max_revisions,
    )


def test_graph_pauses_for_human_review_and_approve_completes() -> None:
    agents = ScriptedAgentSuite(["pass"])
    graph = compile_research_graph(agents, checkpointer=InMemorySaver())
    config = graph_config()

    graph.invoke(initial_state(), config)
    paused = graph.get_state(config)

    assert paused.next == ("human_review",)
    assert paused.values["status"] == "ai_review"
    assert paused.values["draft_markdown"]

    final_state = graph.invoke(Command(resume={"action": "approve"}), config)

    assert final_state["status"] == "completed"
    assert final_state["final_report"] == final_state["draft_markdown"]
    assert graph.get_state(config).next == ()


def test_human_reject_routes_back_to_analyst_before_next_review() -> None:
    agents = ScriptedAgentSuite(["pass"])
    graph = compile_research_graph(agents, checkpointer=InMemorySaver())
    config = graph_config()

    graph.invoke(initial_state(), config)
    graph.invoke(
        Command(resume={"action": "reject", "feedback": "增加竞争格局分析"}),
        config,
    )
    paused_again = graph.get_state(config)

    assert paused_again.next == ("human_review",)
    assert paused_again.values["revision_count"] == 1
    assert "增加竞争格局分析" in paused_again.values["draft_markdown"]
    assert agents.write_calls == 2

    final_state = graph.invoke(Command(resume={"action": "approve"}), config)
    assert final_state["status"] == "completed"


def test_ai_reject_rewrites_then_passes_to_human_review() -> None:
    agents = ScriptedAgentSuite(["reject", "pass"])
    graph = compile_research_graph(agents, checkpointer=InMemorySaver())
    config = graph_config()

    graph.invoke(initial_state(max_revisions=2), config)
    paused = graph.get_state(config)

    assert paused.next == ("human_review",)
    assert paused.values["revision_count"] == 1
    assert "请补充证据" in paused.values["draft_markdown"]
    assert agents.review_calls == 2
    assert agents.write_calls == 2


def test_ai_reject_stops_loop_after_revision_limit() -> None:
    agents = ScriptedAgentSuite(["reject"])
    graph = compile_research_graph(agents, checkpointer=InMemorySaver())
    config = graph_config()

    graph.invoke(initial_state(max_revisions=1), config)
    paused = graph.get_state(config)

    assert paused.next == ("human_review",)
    assert paused.values["revision_count"] == 1
    assert agents.review_calls == 2
    assert agents.write_calls == 2
