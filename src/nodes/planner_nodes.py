import logging
from typing import Any, Dict, List

from langchain_core.messages import HumanMessage
from langgraph.types import Send

from src.config.settings import get_fast_llm
from src.schemas.extraction import ResearchPlanSchema
from src.schemas.state import DailyReportState, WeeklyReportState

logger = logging.getLogger("auto_econbrief.nodes.planner")

DEFAULT_WEEKLY_SECTORS = ["반도체/AI", "금리/통화정책", "환율/거시경제"]


async def daily_planner_node(state: DailyReportState) -> Dict[str, Any]:
    """[Daily Planner] 주제 기반으로 일일 브리핑 목차와 병렬 검색 쿼리 2~4개 수립."""
    topic = state.get("topic") or "오늘의 주요 거시경제 및 금융시장 동향"
    structured_llm = get_fast_llm().with_structured_output(ResearchPlanSchema)

    prompt = (
        f"다음 경제 브리핑 주제에 대해 핵심 목차 3~4개와 근거 검색용 단문 쿼리 2~3개를 설계하세요.\n"
        f"주제: {topic}"
    )
    try:
        plan: ResearchPlanSchema = await structured_llm.ainvoke(
            [HumanMessage(content=prompt)]
        )
        queries = plan.queries or [topic]
        outline = plan.outline or [
            "핵심 요약 (3줄 서머리)",
            "시장 동향 및 주요 지표 분석",
            "향후 시사점 및 대응 전략",
        ]
        report_title = plan.report_title or f"[데일리 경제 브리핑] {topic}"
        keywords = plan.keywords or []
    except Exception as exc:
        logger.warning("Daily planner fallback triggered: %s", exc)
        report_title = f"[데일리 경제 브리핑] {topic}"
        outline = [
            "핵심 요약 (3줄 서머리)",
            "시장 동향 및 주요 지표 분석",
            "향후 시사점 및 대응 전략",
        ]
        queries = [topic]
        keywords = []

    return {
        "topic": topic,
        "report_title": report_title,
        "outline": outline,
        "queries": queries[:4],
        "keywords": keywords[:8],
        "retry_count": 0,
    }


def fan_out_daily_queries(state: DailyReportState) -> List[Send]:
    """수립된 검색 쿼리를 병렬 Researcher 노드로 분배 (LangGraph Send API)."""
    topic = state.get("topic", "")
    queries = state.get("queries") or [topic]
    return [Send("researcher", {"topic": topic, "query": q}) for q in queries]


async def weekly_orchestrator_node(state: WeeklyReportState) -> Dict[str, Any]:
    """[Weekly Orchestrator] 주간 분석 핵심 섹터를 선정해 병렬 에이전트 작업 설계."""
    topic = state.get("topic") or "주간 글로벌 및 한국 경제 섹터 동향"
    structured_llm = get_fast_llm().with_structured_output(ResearchPlanSchema)

    prompt = (
        f"주간 경제 리서치 보고서를 위해 집중 분석할 핵심 섹터 3개를 선정하세요.\n"
        f"주제: {topic}"
    )
    try:
        plan: ResearchPlanSchema = await structured_llm.ainvoke(
            [HumanMessage(content=prompt)]
        )
        sectors = plan.target_sectors or DEFAULT_WEEKLY_SECTORS
    except Exception as exc:
        logger.warning("Weekly orchestrator fallback triggered: %s", exc)
        sectors = DEFAULT_WEEKLY_SECTORS

    return {
        "topic": topic,
        "target_sectors": sectors[:4],
        "retry_count": 0,
    }


def fan_out_weekly_sectors(state: WeeklyReportState) -> List[Send]:
    """선정된 섹터별 Specialist 서브작업을 병렬 분배 (LangGraph Send API)."""
    topic = state.get("topic", "")
    sectors = state.get("target_sectors") or DEFAULT_WEEKLY_SECTORS
    return [
        Send(
            "sector_specialist",
            {"sector": sector, "topic": topic, "queries": [f"{topic} {sector}"]},
        )
        for sector in sectors
    ]
