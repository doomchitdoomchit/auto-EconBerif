from functools import lru_cache
from typing import Any, Optional

from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """전역 애플리케이션 환경설정 (.env 로드 및 타입 검증)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Google Gemini (무료 티어 기본 모델 라우팅)
    GOOGLE_API_KEY: str = ""
    FAST_LLM_MODEL: str = "gemini-3.5-flash-lite"
    FAST_LLM_THINKING_LEVEL: str = "minimal"
    HEAVY_LLM_MODEL: str = "gemini-3.5-flash-lite"
    HEAVY_LLM_THINKING_LEVEL: str = "medium"
    EMBEDDING_MODEL: str = "models/gemini-embedding-2"

    # LangSmith 관측성 (무료 플랜)
    LANGSMITH_TRACING: bool = True
    LANGSMITH_API_KEY: str = ""
    LANGSMITH_PROJECT: str = "Auto-EconBrief"
    LANGCHAIN_TRACING_V2: Optional[bool] = None
    LANGCHAIN_API_KEY: str = ""

    # Notion API 및 5개 데이터베이스 ID (3단계 체크리스트 규격 일치)
    NOTION_API_KEY: str = ""
    NOTION_NEWS_DB_ID: str = ""
    NOTION_REPORT_DB_ID: str = ""
    NOTION_DAILY_REPORT_DB_ID: str = ""
    NOTION_WEEKLY_REPORT_DB_ID: str = ""
    NOTION_LOG_DB_ID: str = ""

    # Slack 알림
    SLACK_WEBHOOK_URL: str = ""

    # ChromaDB & 가드레일 설정
    CHROMA_PERSIST_DIR: str = ".chroma"
    MAX_CRITIC_RETRIES: int = 2
    MAX_SEARCH_RETRIES: int = 2
    GRAPH_RECURSION_LIMIT: int = 25
    LOG_LEVEL: str = "INFO"


settings = Settings()


@lru_cache(maxsize=1)
def get_fast_llm() -> ChatGoogleGenerativeAI:
    """분류·평가·쿼리 재작성용 경량 LLM 인스턴스 반환."""
    kwargs: dict[str, Any] = {
        "model": settings.FAST_LLM_MODEL,
        "thinking_level": settings.FAST_LLM_THINKING_LEVEL,
    }
    if settings.GOOGLE_API_KEY:
        kwargs["google_api_key"] = settings.GOOGLE_API_KEY
    return ChatGoogleGenerativeAI(**kwargs)


@lru_cache(maxsize=1)
def get_heavy_llm() -> ChatGoogleGenerativeAI:
    """심층 경제 브리핑 집필 및 통합 분석용 LLM 인스턴스 반환."""
    kwargs: dict[str, Any] = {
        "model": settings.HEAVY_LLM_MODEL,
        "thinking_level": settings.HEAVY_LLM_THINKING_LEVEL,
    }
    if settings.GOOGLE_API_KEY:
        kwargs["google_api_key"] = settings.GOOGLE_API_KEY
    return ChatGoogleGenerativeAI(**kwargs)


@lru_cache(maxsize=1)
def get_embedding_model() -> GoogleGenerativeAIEmbeddings:
    """API 기반 경량 임베딩 모델 반환 (서버리스 메모리 절감)."""
    kwargs: dict[str, Any] = {"model": settings.EMBEDDING_MODEL}
    if settings.GOOGLE_API_KEY:
        kwargs["google_api_key"] = settings.GOOGLE_API_KEY
    return GoogleGenerativeAIEmbeddings(**kwargs)


def extract_text(content: Any) -> str:
    """Gemini 응답(str 또는 list[dict])에서 순수 텍스트만 안전하게 추출."""
    if isinstance(content, list):
        return "\n".join(
            b["text"] for b in content if isinstance(b, dict) and b.get("type") == "text"
        ).strip()
    return str(content).strip()
