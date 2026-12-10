import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import uvicorn
from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import BaseModel, Field

from src.config.logging import init_langsmith, log_pipeline_error, setup_logging
from src.config.settings import settings
from src.crawlers.news_crawler import fetch_daily_news
from src.database.chroma_client import chroma_client
from src.database.notion_client import notion_client
from src.workflows.daily_graph import daily_app
from src.workflows.ingest_graph import ingest_app
from src.workflows.weekly_graph import weekly_app

logger = setup_logging()

# 인메모리 비동기 작업 상태 저장소 (/status/{job_id} 조회용)
JOB_STORE: Dict[str, Dict[str, Any]] = {}


class BriefRequest(BaseModel):
    """일일/주간 브리핑 웹훅 요청 바디."""

    topic: Optional[str] = Field(default=None, description="분석할 경제 주제")


class IngestRequest(BaseModel):
    """뉴스 수집·적재 웹훅 요청 바디."""

    limit: int = Field(default=10, ge=1, le=50, description="수집할 최대 기사 수")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """앱 시작 시 로깅·LangSmith 트레이싱·ChromaDB 컬렉션 초기화."""
    setup_logging()
    init_langsmith()
    chroma_client.init_collections()
    logger.info("Auto-EconBrief FastAPI server started")
    yield
    logger.info("Auto-EconBrief FastAPI server shutting down")


app = FastAPI(
    title="Auto-EconBrief Agent API",
    version="0.2.0",
    description="CRAG + LangGraph + Multi-MCP 기반 자율형 경제 브리핑 에이전트",
    lifespan=lifespan,
)


async def _run_graph_job(job_id: str, workflow_name: str, graph_app: Any, payload: Dict[str, Any]) -> None:
    """백그라운드에서 LangGraph 파이프라인 실행 및 상태 갱신."""
    JOB_STORE[job_id]["status"] = "RUNNING"
    JOB_STORE[job_id]["started_at"] = datetime.now(timezone.utc).isoformat()
    try:
        if workflow_name == "ingest":
            raw_items = await fetch_daily_news(limit=payload.get("limit", 10))
            payload = {"raw_items": raw_items}

        result = await graph_app.ainvoke(
            payload,
            config={"recursion_limit": settings.GRAPH_RECURSION_LIMIT},
        )
        JOB_STORE[job_id]["status"] = "COMPLETED"
        JOB_STORE[job_id]["result"] = {
            "notion_url": result.get("notion_url", ""),
            "quality_approved": result.get("quality_approved"),
            "retry_count": result.get("retry_count"),
            "embedded_count": result.get("embedded_count"),
        }
    except Exception as exc:
        JOB_STORE[job_id]["status"] = "FAILED"
        JOB_STORE[job_id]["error"] = str(exc)
        await log_pipeline_error(
            workflow_name=workflow_name,
            error=exc,
            notion_client=notion_client,
            metadata={"job_id": job_id},
        )
    finally:
        JOB_STORE[job_id]["finished_at"] = datetime.now(timezone.utc).isoformat()


def _enqueue_job(
    background_tasks: BackgroundTasks,
    workflow_name: str,
    graph_app: Any,
    payload: Dict[str, Any],
) -> Dict[str, str]:
    job_id = uuid.uuid4().hex[:12]
    JOB_STORE[job_id] = {
        "job_id": job_id,
        "workflow": workflow_name,
        "status": "QUEUED",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    background_tasks.add_task(_run_graph_job, job_id, workflow_name, graph_app, payload)
    return {"job_id": job_id, "status": "QUEUED", "workflow": workflow_name}


@app.get("/health")
async def health_check() -> Dict[str, str]:
    """서버리스 헬스 체크 엔드포인트."""
    return {"status": "ok", "service": "auto-econbrief"}


@app.post("/webhook/ingest", status_code=202)
async def trigger_ingest(
    background_tasks: BackgroundTasks,
    body: Optional[IngestRequest] = None,
) -> Dict[str, str]:
    """외부 스케줄러용 일일 뉴스 수집·적재 비동기 웹훅."""
    req = body or IngestRequest()
    return _enqueue_job(background_tasks, "ingest", ingest_app, {"limit": req.limit})


@app.post("/webhook/daily", status_code=202)
async def trigger_daily_brief(
    background_tasks: BackgroundTasks,
    body: Optional[BriefRequest] = None,
) -> Dict[str, str]:
    """외부 스케줄러용 일일 경제 브리핑 비동기 웹훅."""
    req = body or BriefRequest()
    topic = req.topic or "오늘의 주요 거시경제 및 금융시장 동향"
    return _enqueue_job(background_tasks, "daily", daily_app, {"topic": topic})


@app.post("/webhook/weekly", status_code=202)
async def trigger_weekly_brief(
    background_tasks: BackgroundTasks,
    body: Optional[BriefRequest] = None,
) -> Dict[str, str]:
    """외부 스케줄러용 주간 경제 리서치 비동기 웹훅."""
    req = body or BriefRequest()
    topic = req.topic or "주간 글로벌 및 한국 경제 섹터별 심층 동향"
    return _enqueue_job(background_tasks, "weekly", weekly_app, {"topic": topic})


@app.get("/status/{job_id}")
async def get_job_status(job_id: str) -> Dict[str, Any]:
    """백그라운드 에이전트 작업 진행 상태 및 결과 조회."""
    job = JOB_STORE.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return job


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
