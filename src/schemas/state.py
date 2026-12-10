import operator
from typing import Annotated, Any, Dict, List, TypedDict

from langchain_core.documents import Document


class IngestState(TypedDict, total=False):
    """수집·정제·적재 파이프라인(ingest_graph) 공유 상태."""

    raw_items: List[Dict[str, Any]]
    cleaned_items: List[Dict[str, Any]]
    notion_page_ids: Annotated[List[str], operator.add]
    embedded_count: int
    errors: Annotated[List[str], operator.add]


class DailyReportState(TypedDict, total=False):
    """일일 경제 브리핑(daily_graph) 공유 상태."""

    topic: str
    target_date: str
    report_title: str
    outline: List[str]
    queries: List[str]
    keywords: List[str]
    documents: Annotated[List[Document], operator.add]
    source_urls: Annotated[List[str], operator.add]
    related_article_ids: Annotated[List[str], operator.add]
    web_search_used: Annotated[bool, operator.or_]
    draft_report: str
    final_report: str
    quality_approved: bool
    critic_feedback: str
    retry_count: int
    notion_url: str
    langsmith_url: str
    slack_sent: bool
    run_id: str
    errors: Annotated[List[str], operator.add]


class SectorSubState(TypedDict, total=False):
    """주간 보고서 섹터별 병렬 에이전트(Send API) 독립 상태."""

    sector: str
    topic: str
    queries: List[str]
    documents: Annotated[List[Document], operator.add]
    source_urls: Annotated[List[str], operator.add]
    related_report_ids: Annotated[List[str], operator.add]
    sector_summary: str
    search_attempts: int


class WeeklyReportState(TypedDict, total=False):
    """주간 경제 리서치(weekly_graph) 공유 상태."""

    topic: str
    week_label: str
    analysis_start_date: str
    analysis_end_date: str
    target_sectors: List[str]
    sector_summaries: Annotated[List[Dict[str, str]], operator.add]
    source_urls: Annotated[List[str], operator.add]
    related_report_ids: Annotated[List[str], operator.add]
    draft_report: str
    final_report: str
    quality_approved: bool
    critic_feedback: str
    retry_count: int
    notion_url: str
    langsmith_url: str
    slack_sent: bool
    run_id: str
    errors: Annotated[List[str], operator.add]
