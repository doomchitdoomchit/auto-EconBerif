import logging
from datetime import datetime, timezone
from typing import Any, Dict, List

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage

from src.config.settings import get_fast_llm
from src.database.chroma_client import chroma_client
from src.database.notion_client import notion_client
from src.schemas.extraction import CleanedNewsSchema
from src.schemas.state import IngestState

logger = logging.getLogger("auto_econbrief.nodes.ingest")


async def extract_metadata_node(state: IngestState) -> Dict[str, Any]:
    """[Ingest 1] 원시 뉴스를 경량 LLM으로 정제(CleanedNewsSchema)해 구조화."""
    raw_items = state.get("raw_items") or []
    if not raw_items:
        return {"cleaned_items": []}

    structured_llm = get_fast_llm().with_structured_output(CleanedNewsSchema)
    cleaned: List[Dict[str, Any]] = []
    errors: List[str] = []
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    for item in raw_items:
        title = item.get("title", "")
        content = item.get("content", "")
        source_url = item.get("source_url", "")
        publisher = item.get("publisher") or "미상"
        collected_date = item.get("collected_date") or today_str
        prompt = (
            f"다음 경제 뉴스를 정제하세요.\n"
            f"제목: {title}\n언론사: {publisher}\nURL: {source_url}\n본문:\n{content[:2500]}"
        )
        try:
            res: CleanedNewsSchema = await structured_llm.ainvoke(
                [HumanMessage(content=prompt)]
            )
            data = res.model_dump()
            if not data.get("source_url"):
                data["source_url"] = source_url
            if not data.get("publisher") or data["publisher"] == "미상":
                data["publisher"] = publisher
            if not data.get("collected_date"):
                data["collected_date"] = collected_date
            data["raw_content"] = content
            cleaned.append(data)
        except Exception as exc:
            logger.warning("Metadata extraction fallback for '%s': %s", title, exc)
            errors.append(f"extract_metadata({title}): {exc}")
            cleaned.append(
                {
                    "title": title or "Untitled News",
                    "collected_date": collected_date,
                    "publisher": publisher,
                    "summary_lines": [content[:200]] if content else [title],
                    "sectors": ["매크로"],
                    "sentiment": "중립",
                    "sentiment_score": 0.0,
                    "keywords": [],
                    "source_url": source_url,
                    "raw_content": content,
                }
            )

    return {"cleaned_items": cleaned, "errors": errors}


async def save_notion_node(state: IngestState) -> Dict[str, Any]:
    """[Ingest 2] 정제된 뉴스를 ① 기사 정제본 DB에 저장 (중복 원문URL 스킵)."""
    cleaned_items = state.get("cleaned_items") or []
    page_ids: List[str] = []
    errors: List[str] = []
    updated_items: List[Dict[str, Any]] = []

    for item in cleaned_items:
        item_copy = dict(item)
        try:
            res = await notion_client.save_article(item_copy)
            if res.get("id"):
                page_ids.append(res["id"])
                item_copy["notion_page_id"] = res["id"]
        except Exception as exc:
            logger.warning("Notion save failed for '%s': %s", item.get("title"), exc)
            errors.append(f"save_notion({item.get('title')}): {exc}")
        updated_items.append(item_copy)

    return {
        "cleaned_items": updated_items,
        "notion_page_ids": page_ids,
        "errors": errors,
    }


async def embed_chroma_node(state: IngestState) -> Dict[str, Any]:
    """[Ingest 3] 정제된 문서를 ChromaDB에 임베딩하고 Notion '임베딩완료' 체크박스 갱신."""
    cleaned_items = state.get("cleaned_items") or []
    docs: List[Document] = []
    embedded_page_ids: List[str] = []

    for item in cleaned_items:
        summary_text = "\n".join(item.get("summary_lines") or [])
        body = item.get("raw_content") or summary_text
        sectors = item.get("sectors") or ["매크로"]
        text = f"[{item.get('title', '')}]\n{summary_text}\n\n{body[:1500]}".strip()
        page_id = item.get("notion_page_id") or ""
        docs.append(
            Document(
                page_content=text,
                metadata={
                    "title": item.get("title", ""),
                    "sector": sectors[0],
                    "publisher": item.get("publisher", "미상"),
                    "source_url": item.get("source_url") or "",
                    "notion_page_id": page_id,
                    "doc_type": "news",
                },
            )
        )
        if page_id:
            embedded_page_ids.append(page_id)

    embedded_count = chroma_client.add_documents(
        docs, collection_name=chroma_client.DAILY_COLLECTION
    )
    if embedded_count > 0 and embedded_page_ids:
        await notion_client.mark_news_embedded(embedded_page_ids)

    return {"embedded_count": embedded_count}
