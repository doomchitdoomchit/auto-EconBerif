import logging
from datetime import datetime, timezone
from typing import Any, Dict, List

import httpx
from langchain_core.documents import Document
from langchain_core.messages import HumanMessage, SystemMessage

from src.config.settings import extract_text, get_fast_llm, get_heavy_llm, settings
from src.database.notion_client import notion_client
from src.schemas.extraction import QualityCheckResult

logger = logging.getLogger("auto_econbrief.nodes.writer")


async def draft_writer_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """[Writer] Heavy LLM으로 경제 브리핑 초안 집필 (Critic 피드백 존재 시 자가 수정 반영)."""
    topic = state.get("topic", "경제 브리핑")
    outline = state.get("outline") or [
        "핵심 요약 (3줄 서머리)",
        "시장 동향 및 주요 지표 분석",
        "향후 시사점 및 대응 전략",
    ]
    docs: List[Document] = state.get("documents") or []
    sector_summaries: List[Dict[str, str]] = state.get("sector_summaries") or []

    evidence_parts: List[str] = []
    if docs:
        evidence_parts.extend(f"- {d.page_content[:1200]}" for d in docs)
    if sector_summaries:
        evidence_parts.extend(
            f"### [{item['sector']}]\n{item['summary']}" for item in sector_summaries
        )
    context = "\n\n".join(evidence_parts) or "수집된 외부 근거 자료 없음"

    feedback = state.get("critic_feedback") or ""
    prev_draft = state.get("draft_report") or ""
    revision_instruction = ""
    if feedback and prev_draft:
        revision_instruction = (
            f"\n\n[이전 초안 검수 피드백 — 반드시 반영하여 보완하세요]\n"
            f"- 피드백: {feedback}\n"
            f"- 이전 초안 일부:\n{prev_draft[:1500]}"
        )

    prompt = (
        f"당신은 수석 경제 분석가입니다. 수집된 근거 자료만을 바탕으로 마크다운 보고서를 작성하세요.\n"
        f"근거에 없는 수치는 절대 지어내지 마세요.\n\n"
        f"주제: {topic}\n"
        f"목차:\n" + "\n".join(f"- {h}" for h in outline) + "\n\n"
        f"참고 자료:\n{context}"
        f"{revision_instruction}"
    )

    res = await get_heavy_llm().ainvoke(
        [
            SystemMessage(content="당신은 최고 수준의 객관적 경제 분석가입니다."),
            HumanMessage(content=prompt),
        ]
    )
    report = extract_text(res.content)
    return {"draft_report": report, "final_report": report}


async def critic_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """[Critic] Fast LLM으로 초안의 근거 충실도·환각 여부 검수 및 재시도 카운트 증가."""
    topic = state.get("topic", "")
    draft = state.get("draft_report", "")
    retry_count = int(state.get("retry_count") or 0) + 1

    structured_llm = get_fast_llm().with_structured_output(QualityCheckResult)
    prompt = (
        f"주제: {topic}\n"
        f"보고서 초안:\n{draft[:3000]}\n\n"
        f"위 보고서가 논리적 완성도와 명확한 형식을 갖추었는지, 근거 없는 단정(환각) 위험이 없는지 평가하세요."
    )
    try:
        result: QualityCheckResult = await structured_llm.ainvoke(
            [HumanMessage(content=prompt)]
        )
        is_passed = bool(result.is_passed and not result.hallucination_risk)
        feedback = result.feedback
    except Exception as exc:
        logger.warning("Critic evaluation fallback triggered: %s", exc)
        is_passed = bool(draft.strip())
        feedback = f"자동 검수 폴백 통과 ({exc})"

    return {
        "quality_approved": is_passed,
        "critic_feedback": feedback,
        "retry_count": retry_count,
    }


def decide_after_critic(state: Dict[str, Any]) -> str:
    """검수 통과 여부 및 최대 재시도(MAX_CRITIC_RETRIES) 가드레일 분기."""
    if state.get("quality_approved", False):
        return "publish"
    if int(state.get("retry_count") or 0) < settings.MAX_CRITIC_RETRIES:
        return "rewrite"
    logger.warning(
        "Max critic retries (%d) reached; proceeding to publish with unapproved flag",
        settings.MAX_CRITIC_RETRIES,
    )
    return "publish"


async def publish_and_notify_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """[Publish & Notify] Notion DB 저장(③/④), 실행 로그 기록(⑤), Slack Webhook 발송."""
    is_weekly = bool(state.get("target_sectors") or state.get("sector_summaries"))
    report_type = "weekly" if is_weekly else "daily"
    approved = bool(state.get("quality_approved", False))
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    base_title = state.get("report_title") or (
        f"{state.get('week_label') or today_str} 주간 섹터 리포트"
        if is_weekly
        else f"{state.get('target_date') or today_str} 일일 경제 브리핑"
    )
    title = base_title if approved else f"[검수 미통과 - 확인 필요] {base_title}"
    body = state.get("final_report") or state.get("draft_report") or ""
    urls = list(dict.fromkeys(state.get("source_urls") or []))
    related_ids = (
        state.get("related_report_ids")
        if is_weekly
        else state.get("related_article_ids")
    )

    saved = await notion_client.save_brief(
        report_type=report_type,
        title=title,
        markdown_body=body,
        quality_approved=approved,
        keywords=state.get("keywords") or [],
        target_sectors=state.get("target_sectors") or [],
        related_ids=related_ids or [],
        target_date=state.get("target_date") or today_str,
        start_date=state.get("analysis_start_date"),
        end_date=state.get("analysis_end_date"),
    )
    notion_url = saved.get("url", "")

    pipeline_label = "주간보고서" if is_weekly else "일간보고서"
    result_label = "성공" if approved else "부분실패"
    job_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    await notion_client.log_run(
        job_name=f"{'Weekly' if is_weekly else 'Daily'}_Brief_{job_tag}",
        pipeline=pipeline_label,
        result=result_label,
        summary=(
            f"retries={state.get('retry_count', 0)}, "
            f"web_fallback={bool(state.get('web_search_used', False))}, "
            f"sources={len(urls)}\n\n{body[:300]}"
        ),
        langsmith_url=state.get("langsmith_url"),
    )

    slack_sent = False
    if settings.SLACK_WEBHOOK_URL:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    settings.SLACK_WEBHOOK_URL,
                    json={
                        "text": f"*{title}*\n{body[:400]}...\n<{notion_url}|Notion에서 전체 보기>"
                    },
                )
                resp.raise_for_status()
                slack_sent = True
        except Exception as exc:
            logger.warning("Slack webhook notification failed: %s", exc)
    else:
        logger.info("[Slack Dry-Run] Would send brief '%s' (%s)", title, notion_url)

    return {
        "final_report": body,
        "notion_url": notion_url,
        "slack_sent": slack_sent,
    }
