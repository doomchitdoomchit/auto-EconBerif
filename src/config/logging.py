import logging
import os
import traceback
from datetime import datetime, timezone
from typing import Any, Optional

from src.config.settings import settings

WORKFLOW_TO_PIPELINE_LABEL = {
    "ingest": "일간수집",
    "ingest_graph": "일간수집",
    "daily": "일간보고서",
    "daily_graph": "일간보고서",
    "weekly_ingest": "주간수집",
    "weekly": "주간보고서",
    "weekly_graph": "주간보고서",
}


def setup_logging(level: Optional[str] = None) -> logging.Logger:
    """애플리케이션 표준 로거 포맷 및 레벨 초기화."""
    log_level = getattr(logging, (level or settings.LOG_LEVEL).upper(), logging.INFO)
    root_logger = logging.getLogger("auto_econbrief")
    if not root_logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        root_logger.addHandler(handler)
    root_logger.setLevel(log_level)
    return root_logger


def init_langsmith() -> bool:
    """LangSmith 무료 버전 트레이싱 환경변수 동기화 및 활성화 여부 반환."""
    logger = logging.getLogger("auto_econbrief.tracing")
    api_key = settings.LANGSMITH_API_KEY or settings.LANGCHAIN_API_KEY
    tracing_enabled = (
        settings.LANGCHAIN_TRACING_V2
        if settings.LANGCHAIN_TRACING_V2 is not None
        else settings.LANGSMITH_TRACING
    )

    if tracing_enabled and api_key:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGSMITH_API_KEY"] = api_key
        os.environ["LANGCHAIN_API_KEY"] = api_key
        os.environ["LANGSMITH_PROJECT"] = settings.LANGSMITH_PROJECT
        logger.info("LangSmith tracing enabled (project=%s)", settings.LANGSMITH_PROJECT)
        return True

    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    logger.info("LangSmith tracing disabled (missing API key or disabled in settings)")
    return False


async def log_pipeline_error(
    workflow_name: str,
    error: Exception,
    notion_client: Any = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    """파이프라인 실패 시 표준 로그 기록 및 Notion 실행 로그 DB(⑤) 에러 트레이스 적재."""
    logger = logging.getLogger("auto_econbrief.error")
    trace_text = traceback.format_exc()
    logger.error("[%s] pipeline failed: %s\n%s", workflow_name, error, trace_text)

    if notion_client is not None and hasattr(notion_client, "log_run"):
        try:
            date_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
            pipeline_label = WORKFLOW_TO_PIPELINE_LABEL.get(workflow_name, "일간보고서")
            job_name = f"{workflow_name}_{date_tag}"
            await notion_client.log_run(
                job_name=job_name,
                pipeline=pipeline_label,
                result="에러",
                summary=f"{type(error).__name__}: {error}\n\n{trace_text[:1500]}",
                langsmith_url=(metadata or {}).get("langsmith_url"),
            )
        except Exception as log_exc:  # pragma: no cover - defensive fallback
            logger.warning("Failed to write error log to Notion: %s", log_exc)
