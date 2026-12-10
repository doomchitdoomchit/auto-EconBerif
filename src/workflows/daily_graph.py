from langgraph.graph import END, START, StateGraph

from src.nodes.planner_nodes import daily_planner_node, fan_out_daily_queries
from src.nodes.research_nodes import researcher_worker_node
from src.nodes.writer_nodes import (
    critic_node,
    decide_after_critic,
    draft_writer_node,
    publish_and_notify_node,
)
from src.schemas.state import DailyReportState


def build_daily_graph():
    """Plan-and-Execute + Self-RAG + Critic 루프 기반 일일 보고서 그래프."""
    builder = StateGraph(DailyReportState)

    builder.add_node("planner", daily_planner_node)
    builder.add_node("researcher", researcher_worker_node)
    builder.add_node("writer", draft_writer_node)
    builder.add_node("critic", critic_node)
    builder.add_node("publisher", publish_and_notify_node)

    builder.add_edge(START, "planner")
    builder.add_conditional_edges("planner", fan_out_daily_queries, ["researcher"])
    builder.add_edge("researcher", "writer")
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


daily_app = build_daily_graph()
