from langgraph.graph import END, START, StateGraph

from src.nodes.planner_nodes import fan_out_weekly_sectors, weekly_orchestrator_node
from src.nodes.research_nodes import sector_specialist_node
from src.nodes.writer_nodes import (
    critic_node,
    decide_after_critic,
    draft_writer_node,
    publish_and_notify_node,
)
from src.schemas.state import WeeklyReportState


def build_weekly_graph():
    """Orchestrator → 섹터별 Specialist 병렬 실행 → Macro 통합 → Critic 루프 주간 그래프."""
    builder = StateGraph(WeeklyReportState)

    builder.add_node("orchestrator", weekly_orchestrator_node)
    builder.add_node("sector_specialist", sector_specialist_node)
    builder.add_node("writer", draft_writer_node)
    builder.add_node("critic", critic_node)
    builder.add_node("publisher", publish_and_notify_node)

    builder.add_edge(START, "orchestrator")
    builder.add_conditional_edges(
        "orchestrator", fan_out_weekly_sectors, ["sector_specialist"]
    )
    builder.add_edge("sector_specialist", "writer")
    builder.add_edge("writer", "critic")
    builder.add_conditional_edges(
        "critic",
        decide_after_critic,
        {
            "rewrite": "writer",
            "publish": "publisher",
        },
    )
    builder.add_edge("publisher", END)

    return builder.compile()


weekly_app = build_weekly_graph()
