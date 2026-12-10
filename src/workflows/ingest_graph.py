from langgraph.graph import END, START, StateGraph

from src.nodes.ingest_nodes import (
    embed_chroma_node,
    extract_metadata_node,
    save_notion_node,
)
from src.schemas.state import IngestState


def build_ingest_graph():
    """수집 → 구조화 추출 → Notion 저장 → Chroma 임베딩 그래프 빌드."""
    builder = StateGraph(IngestState)
    builder.add_node("extract_metadata", extract_metadata_node)
    builder.add_node("save_notion", save_notion_node)
    builder.add_node("embed_chroma", embed_chroma_node)

    builder.add_edge(START, "extract_metadata")
    builder.add_edge("extract_metadata", "save_notion")
    builder.add_edge("save_notion", "embed_chroma")
    builder.add_edge("embed_chroma", END)
    return builder.compile()


ingest_app = build_ingest_graph()
