from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class CleanedNewsSchema(BaseModel):
    """① 기사 정제본 DB(NOTION_NEWS_DB_ID) 적재 및 LLM 구조화 추출용 스키마."""

    title: str = Field(description="정제된 경제 뉴스 제목 (Notion: 제목)")
    collected_date: Optional[str] = Field(
        default=None,
        description="수집일 YYYY-MM-DD 형식 (Notion: 수집일)",
    )
    publisher: str = Field(
        default="미상",
        description="언론사명 (Notion: 언론사 Select)",
    )
    sectors: List[str] = Field(
        default_factory=list,
        description="관련 산업/경제 섹터 목록 (Notion: 섹터 Multi-select)",
    )
    sentiment: Literal["긍정", "중립", "부정"] = Field(
        default="중립",
        description="시장 감성 분류: 긍정, 중립, 부정 중 택1 (Notion: 감성 Select)",
    )
    sentiment_score: float = Field(
        default=0.0,
        ge=-1.0,
        le=1.0,
        description="보조 감성 수치 (-1.0 매우 부정 ~ +1.0 매우 긍정)",
    )
    summary_lines: List[str] = Field(
        default_factory=list,
        description="핵심 내용을 3줄 이내로 요약한 문장 리스트",
    )
    keywords: List[str] = Field(default_factory=list, description="핵심 경제 키워드")
    source_url: Optional[str] = Field(
        default=None,
        description="중복 수집 방지 체크용 원문 기사 URL (Notion: 원문URL)",
    )


class CleanedReportSchema(BaseModel):
    """② 섹터별 리포트 정제본 DB(NOTION_REPORT_DB_ID) 적재 및 파싱 정제용 스키마."""

    report_title: str = Field(default="", description="리포트명 (Notion: 리포트명)")
    published_date: Optional[str] = Field(
        default=None,
        description="리포트 발간 기준일 YYYY-MM-DD (Notion: 발행일)",
    )
    brokerage: str = Field(description="리포트 발행 증권사/기관명 (Notion: 증권사 Select)")
    sector: str = Field(description="대상 산업 섹터 (Notion: 섹터 Select)")
    investment_opinion: str = Field(
        default="",
        description="목표가 및 투자의견 요약 (Notion: 투자의견 Text)",
    )
    target_price: Optional[str] = Field(default=None, description="목표주가")
    core_thesis: str = Field(description="핵심 투자 논리 및 시장 해석")
    key_metrics: List[str] = Field(
        default_factory=list,
        description="주요 재무/거시 수치 요약",
    )
    source_filename: str = Field(
        default="",
        description="중복 파싱 방지 체크용 원문 파일명 (Notion: 원문파일명 Text)",
    )


class ResearchPlanSchema(BaseModel):
    """일일/주간 보고서 목차, 키워드 및 검색 전략 스키마."""

    report_title: str = Field(description="보고서 대표 제목")
    outline: List[str] = Field(
        default_factory=list,
        description="보고서 핵심 목차 또는 주요 이슈 3~4개",
    )
    queries: List[str] = Field(
        default_factory=list,
        description="근거 자료 수집을 위한 검색 쿼리 목록",
    )
    keywords: List[str] = Field(
        default_factory=list,
        description="당일 도출된 주요 이슈 핵심 키워드 (Notion: 핵심키워드)",
    )
    target_sectors: List[str] = Field(
        default_factory=list,
        description="주간 분석 대상 핵심 섹터 목록 (Notion: 주력섹터)",
    )


class GradeDocument(BaseModel):
    """CRAG/Self-RAG 문서 연관성 검증 스키마."""

    binary_score: str = Field(description="질문과 연관성이 높으면 'yes', 부족하면 'no'")
    reason: str = Field(description="연관성 평가 사유")
    rewritten_query: Optional[str] = Field(
        default=None,
        description="관련 문서 부족 시 웹/재검색에 사용할 최적화된 단문 키워드",
    )


class QualityCheckResult(BaseModel):
    """최종 브리핑 자가 비평(Critic) 검수 스키마."""

    is_passed: bool = Field(description="품질·논리·근거 기반 검수 통과 여부")
    feedback: str = Field(description="불합격 또는 보완 시 구체적인 개선 피드백")
    hallucination_risk: bool = Field(
        default=False,
        description="근거 문서에 없는 수치·사실을 단정했을 위험이 있는지 여부",
    )
