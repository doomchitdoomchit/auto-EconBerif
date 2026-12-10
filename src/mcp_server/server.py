from datetime import datetime, timedelta, timezone
from typing import Optional

from mcp.server.mcpserver import MCPServer

from src.database.chroma_client import chroma_client
from src.database.notion_client import notion_client

mcp = MCPServer("Auto-EconBrief")


@mcp.tool()
def search_econ_knowledge(
    query: str,
    sector: Optional[str] = None,
    days: int = 7,
) -> str:
    """ChromaDB에서 최근 N일간의 경제 뉴스·리포트 지식을 검색합니다."""
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=max(1, days))
    timestamp_gte = int(cutoff_date.strftime("%Y%m%d"))

    results = chroma_client.search_with_scores(
        query=query,
        collection_name=chroma_client.DAILY_COLLECTION,
        k=5,
        timestamp_gte=timestamp_gte,
        sector=sector,
    )
    if not results:
        return f"'{query}'에 대한 최근 {days}일 내 검색 결과가 없습니다."

    lines = []
    for idx, (doc, score) in enumerate(results, start=1):
        meta = doc.metadata or {}
        lines.append(
            f"[{idx}] (score={score:.2f}, sector={meta.get('sector', 'N/A')}) {doc.page_content}"
        )
    return "\n\n".join(lines)


@mcp.tool()
async def get_latest_report(report_type: str = "daily") -> str:
    """Notion에 발행된 최신 일일(daily) 또는 주간(weekly) 경제 브리핑을 조회합니다."""
    normalized_type = "weekly" if report_type.lower() == "weekly" else "daily"
    report = await notion_client.get_latest_report(report_type=normalized_type)
    if not report:
        return f"아직 저장된 {normalized_type} 보고서가 없습니다."

    title = report.get("title") or report.get("id", "Latest Report")
    body = report.get("markdown") or f"Notion Page URL: {report.get('url', '')}"
    return f"# {title}\n\n{body}"


if __name__ == "__main__":
    mcp.run()
