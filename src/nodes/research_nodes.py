import logging
from typing import Any, Dict, List, Tuple

from ddgs import DDGS
from langchain_core.documents import Document
from langchain_core.messages import HumanMessage

from src.config.settings import extract_text, get_fast_llm
from src.database.chroma_client import chroma_client
from src.schemas.extraction import GradeDocument
from src.schemas.state import SectorSubState

logger = logging.getLogger("auto_econbrief.nodes.research")


def _free_web_search(query: str, max_results: int = 3) -> Tuple[List[Document], List[str]]:
    """무료 DuckDuckGo(ddgs) 기반 웹 검색 폴백 및 출처 URL 추출."""
    docs: List[Document] = []
    urls: List[str] = []
    try:
        raw_results = DDGS().text(query, max_results=max_results)
        lines: List[str] = []
        for r in raw_results or []:
            title = r.get("title", "")
            body = r.get("body", "")
            href = r.get("href", "")
            if href:
                urls.append(href)
            lines.append(f"- {title}: {body} ({href})")
        if lines:
            docs.append(
                Document(
                    page_content="[웹 검색 수집 정보]\n" + "\n".join(lines),
                    metadata={"doc_type": "web_fallback", "query": query},
                )
            )
    except Exception as exc:
        logger.warning("DDGS web search failed (%s): %s", query, exc)
    return docs, urls


async def retrieve_context_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """ChromaDB에서 1차 관련 문서를 조회하고 메타데이터 URL 수집."""
    query = state.get("query") or state.get("topic", "")
    sector = state.get("sector")
    scored = chroma_client.search_with_scores(
        query=query,
        collection_name=chroma_client.DAILY_COLLECTION,
        k=3,
        sector=sector,
    )
    docs = [doc for doc, _score in scored]
    urls = [
        str(doc.metadata.get("source_url"))
        for doc in docs
        if doc.metadata and doc.metadata.get("source_url")
    ]
    article_ids = [
        str(doc.metadata.get("notion_page_id"))
        for doc in docs
        if doc.metadata and doc.metadata.get("notion_page_id")
    ]
    return {"documents": docs, "source_urls": urls, "related_article_ids": article_ids}


async def grade_and_rewrite_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """[CRAG/Self-RAG] 경량 모델로 문서 품질을 평가하고 부족 시 쿼리 재작성 후 무료 웹 검색 폴백."""
    query = state.get("query") or state.get("topic", "")
    docs: List[Document] = state.get("documents") or []
    valid_docs: List[Document] = []
    rewritten_query = query

    structured_llm = get_fast_llm().with_structured_output(GradeDocument)
    for doc in docs:
        prompt = (
            f"검색 질의: {query}\n"
            f"문서 내용: {doc.page_content[:1200]}\n"
            f"이 문서가 검색 질의에 답할 근거로 충분합니까?"
        )
        try:
            grade: GradeDocument = await structured_llm.ainvoke(
                [HumanMessage(content=prompt)]
            )
            if grade.binary_score.strip().lower() == "yes":
                valid_docs.append(doc)
            elif grade.rewritten_query:
                rewritten_query = grade.rewritten_query
        except Exception as exc:
            logger.warning("Document grading skipped due to LLM error: %s", exc)
            valid_docs.append(doc)

    web_used = False
    urls: List[str] = list(state.get("source_urls") or [])
    if not valid_docs:
        web_docs, web_urls = _free_web_search(rewritten_query, max_results=3)
        if web_docs:
            valid_docs.extend(web_docs)
            urls.extend(web_urls)
            web_used = True

    return {
        "documents": valid_docs,
        "source_urls": urls,
        "related_article_ids": list(state.get("related_article_ids") or []),
        "web_search_used": web_used,
    }


async def researcher_worker_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """일일 그래프 Send API용 단일 병렬 리서치 워커 (Retrieve → Grade → Web Fallback)."""
    retrieved = await retrieve_context_node(state)
    graded = await grade_and_rewrite_node({**state, **retrieved})
    return {
        "documents": graded["documents"],
        "source_urls": graded["source_urls"],
        "related_article_ids": graded["related_article_ids"],
        "web_search_used": graded["web_search_used"],
    }


async def sector_specialist_node(state: SectorSubState) -> Dict[str, Any]:
    """주간 그래프 Send API용 섹터 전문 리서치 에이전트."""
    sector = state.get("sector", "거시경제")
    topic = state.get("topic", "")
    query = (state.get("queries") or [f"{topic} {sector}"])[0]

    report_docs = chroma_client.search_documents(
        query=query,
        collection_name=chroma_client.REPORTS_COLLECTION,
        k=3,
        sector=sector,
    )
    news_docs = chroma_client.search_documents(
        query=query,
        collection_name=chroma_client.DAILY_COLLECTION,
        k=3,
    )
    combined_docs = report_docs + news_docs
    urls: List[str] = [
        str(d.metadata.get("source_url"))
        for d in combined_docs
        if d.metadata and d.metadata.get("source_url")
    ]
    report_ids: List[str] = [
        str(d.metadata.get("notion_page_id"))
        for d in report_docs
        if d.metadata and d.metadata.get("notion_page_id")
    ]

    if not combined_docs:
        web_docs, web_urls = _free_web_search(f"{sector} 경제 리포트 동향 {topic}", max_results=3)
        combined_docs.extend(web_docs)
        urls.extend(web_urls)

    context = "\n\n".join(d.page_content[:800] for d in combined_docs) or "관련 자료 없음"
    prompt = (
        f"당신은 '{sector}' 섹터 애널리스트입니다.\n"
        f"다음 자료를 바탕으로 주간 섹터 핵심 요약(3~5문장)을 작성하세요.\n\n{context}"
    )
    try:
        res = await get_fast_llm().ainvoke([HumanMessage(content=prompt)])
        summary = extract_text(res.content)
    except Exception as exc:
        logger.warning("Sector specialist summary fallback (%s): %s", sector, exc)
        summary = context[:500]

    return {
        "sector_summaries": [{"sector": sector, "summary": summary}],
        "source_urls": urls,
        "related_report_ids": report_ids,
    }
