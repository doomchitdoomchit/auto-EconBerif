import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

import httpx

from src.config.settings import settings

logger = logging.getLogger("auto_econbrief.notion")

NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"

DBKey = Literal["news", "report", "daily_report", "weekly_report", "log"]


def _rich_text(text: str) -> List[Dict[str, Any]]:
    """Notion API의 2000자 제한을 고려해 rich_text 배열 생성."""
    chunks = [text[i : i + 1900] for i in range(0, len(text), 1900)] or [""]
    return [{"type": "text", "text": {"content": chunk}} for chunk in chunks]


def _sanitize_option(name: str) -> str:
    """Notion select/multi_select 옵션 제약(쉼표 금지, 100자 이하) 정규화."""
    return name.replace(",", " ").strip()[:100]


def _prop_title(value: str) -> Dict[str, Any]:
    return {"title": _rich_text(value or "Untitled")}


def _prop_rich_text(value: str) -> Dict[str, Any]:
    return {"rich_text": _rich_text(value)}


def _prop_date(start: str, end: Optional[str] = None) -> Dict[str, Any]:
    date_obj: Dict[str, Any] = {"start": start}
    if end:
        date_obj["end"] = end
    return {"date": date_obj}


def _prop_select(name: str) -> Optional[Dict[str, Any]]:
    cleaned = _sanitize_option(name)
    return {"select": {"name": cleaned}} if cleaned else None


def _prop_multi_select(names: List[str]) -> Dict[str, Any]:
    options = []
    seen = set()
    for raw in names:
        cleaned = _sanitize_option(str(raw))
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            options.append({"name": cleaned})
    return {"multi_select": options}


def _prop_url(url: Optional[str]) -> Optional[Dict[str, Any]]:
    cleaned = (url or "").strip()
    if cleaned.startswith(("http://", "https://")):
        return {"url": cleaned}
    return None


def _prop_checkbox(checked: bool) -> Dict[str, Any]:
    return {"checkbox": bool(checked)}


def _prop_status(name: str) -> Dict[str, Any]:
    return {"status": {"name": name}}


def _prop_relation(page_ids: List[str]) -> Dict[str, Any]:
    valid_ids = [
        {"id": pid}
        for pid in dict.fromkeys(page_ids)
        if pid and not pid.startswith("dryrun-")
    ]
    return {"relation": valid_ids}


def markdown_to_notion_blocks(markdown_text: str) -> List[Dict[str, Any]]:
    """마크다운 텍스트를 Notion 전용 블록(Heading, Bullet, Callout, Table, Paragraph)으로 변환."""
    blocks: List[Dict[str, Any]] = []
    lines = markdown_text.splitlines()
    i = 0

    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue

        if stripped.startswith("|") and "|" in stripped[1:]:
            table_lines: List[str] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                row_str = lines[i].strip()
                cells = [c.strip() for c in row_str.strip("|").split("|")]
                if not all(set(c) <= {"-", ":", " "} for c in cells):
                    table_lines.append(row_str)
                i += 1

            if table_lines:
                parsed_rows = [
                    [c.strip() for c in r.strip("|").split("|")] for r in table_lines
                ]
                width = max(len(r) for r in parsed_rows)
                row_blocks = []
                for row in parsed_rows:
                    padded = row + [""] * (width - len(row))
                    row_blocks.append(
                        {
                            "type": "table_row",
                            "table_row": {
                                "cells": [_rich_text(cell) for cell in padded[:width]]
                            },
                        }
                    )
                blocks.append(
                    {
                        "object": "block",
                        "type": "table",
                        "table": {
                            "table_width": width,
                            "has_column_header": True,
                            "has_row_header": False,
                            "children": row_blocks,
                        },
                    }
                )
            continue

        if stripped.startswith("### "):
            blocks.append(
                {
                    "object": "block",
                    "type": "heading_3",
                    "heading_3": {"rich_text": _rich_text(stripped[4:].strip())},
                }
            )
        elif stripped.startswith("## "):
            blocks.append(
                {
                    "object": "block",
                    "type": "heading_2",
                    "heading_2": {"rich_text": _rich_text(stripped[3:].strip())},
                }
            )
        elif stripped.startswith("# "):
            blocks.append(
                {
                    "object": "block",
                    "type": "heading_1",
                    "heading_1": {"rich_text": _rich_text(stripped[2:].strip())},
                }
            )
        elif stripped.startswith("> "):
            blocks.append(
                {
                    "object": "block",
                    "type": "callout",
                    "callout": {
                        "rich_text": _rich_text(stripped[2:].strip()),
                        "icon": {"type": "emoji", "emoji": "📌"},
                    },
                }
            )
        elif stripped.startswith("- ") or stripped.startswith("* "):
            blocks.append(
                {
                    "object": "block",
                    "type": "bulleted_list_item",
                    "bulleted_list_item": {"rich_text": _rich_text(stripped[2:].strip())},
                }
            )
        else:
            blocks.append(
                {
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {"rich_text": _rich_text(stripped)},
                }
            )
        i += 1

    return blocks


def _build_properties(raw_props: Dict[str, Optional[Dict[str, Any]]]) -> Dict[str, Any]:
    """None 값(예: 빈 URL/Select)을 제거해 Notion 400 Bad Request를 예방."""
    return {k: v for k, v in raw_props.items() if v is not None}


class NotionClient:
    """2단계 체크리스트 규격(5개 Notion DB)과 100% 일치하는 비동기 Notion API 래퍼.

    NOTION_API_KEY 또는 대상 DB ID가 비어 있을 경우 로컬 메모리 드라이런 모드로 동작합니다.
    """

    def __init__(self) -> None:
        self._memory_store: Dict[str, List[Dict[str, Any]]] = {
            "news": [],
            "report": [],
            "daily_report": [],
            "weekly_report": [],
            "log": [],
        }

    def _get_db_id(self, db_key: DBKey) -> str:
        mapping = {
            "news": settings.NOTION_NEWS_DB_ID,
            "report": settings.NOTION_REPORT_DB_ID,
            "daily_report": settings.NOTION_DAILY_REPORT_DB_ID,
            "weekly_report": settings.NOTION_WEEKLY_REPORT_DB_ID,
            "log": settings.NOTION_LOG_DB_ID,
        }
        return mapping[db_key]

    def _is_live(self, db_key: DBKey) -> bool:
        return bool(settings.NOTION_API_KEY and self._get_db_id(db_key))

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {settings.NOTION_API_KEY}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        }

    async def exists_by_property(
        self,
        db_key: DBKey,
        prop_name: str,
        value: str,
        filter_type: Literal["url", "rich_text"] = "rich_text",
    ) -> bool:
        """중복 원문URL(url) 또는 원문파일명(rich_text) 존재 여부 확인."""
        if not value:
            return False

        if not self._is_live(db_key):
            for item in self._memory_store.get(db_key, []):
                prop = item.get("properties", {}).get(prop_name, {})
                if filter_type == "url" and prop.get("url") == value:
                    return True
                if filter_type == "rich_text":
                    text_val = "".join(
                        rt.get("text", {}).get("content", "")
                        for rt in prop.get("rich_text", [])
                    )
                    if text_val == value:
                        return True
            return False

        db_id = self._get_db_id(db_key)
        payload = {
            "filter": {
                "property": prop_name,
                filter_type: {"equals": value},
            },
            "page_size": 1,
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{NOTION_API_BASE}/databases/{db_id}/query",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            return len(resp.json().get("results", [])) > 0

    async def _create_page_raw(
        self,
        db_key: DBKey,
        title: str,
        notion_properties: Dict[str, Any],
        markdown_body: str = "",
    ) -> Dict[str, str]:
    
        blocks = markdown_to_notion_blocks(markdown_body) if markdown_body else []

        if not self._is_live(db_key):
            page_id = f"dryrun-{db_key}-{uuid.uuid4().hex[:8]}"
            record = {
                "id": page_id,
                "url": f"dryrun://notion/{db_key}/{page_id}",
                "title": title,
                "properties": notion_properties,
                "markdown": markdown_body,
                "blocks_count": len(blocks),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._memory_store[db_key].append(record)
            logger.info("[Notion Dry-Run] Saved '%s' to %s (%d blocks)", title, db_key, len(blocks))
            return {"id": page_id, "url": record["url"]}

        payload = {
            "parent": {"database_id": self._get_db_id(db_key)},
            "properties": notion_properties,
            "children": blocks[:100],
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{NOTION_API_BASE}/pages",
                headers=self._headers(),
                json=payload,
            )
            if resp.status_code >= 400:
                print(f"[Notion API Error {resp.status_code}] {resp.text}")
            resp.raise_for_status()
            data = resp.json()
            page_id = data["id"]

            # 100블록 초과 본문은 순차 Append
            for start in range(100, len(blocks), 100):
                append_resp = await client.patch(
                    f"{NOTION_API_BASE}/blocks/{page_id}/children",
                    headers=self._headers(),
                    json={"children": blocks[start : start + 100]},
                )
                append_resp.raise_for_status()

            return {"id": page_id, "url": data.get("url", "")}

    async def update_page_properties(
        self,
        db_key: DBKey,
        page_id: str,
        notion_properties: Dict[str, Any],
    ) -> None:
        """기존 Notion 페이지 속성 업데이트 (예: 임베딩완료 체크박스 True 전환)."""
        if not page_id:
            return

        if not self._is_live(db_key) or page_id.startswith("dryrun-"):
            for item in self._memory_store.get(db_key, []):
                if item["id"] == page_id:
                    item["properties"].update(notion_properties)
            return

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.patch(
                f"{NOTION_API_BASE}/pages/{page_id}",
                headers=self._headers(),
                json={"properties": notion_properties},
            )
            resp.raise_for_status()

    async def save_article(self, article: Dict[str, Any]) -> Dict[str, str]:
        """① 기사 정제본 DB(NOTION_NEWS_DB_ID) 적재 및 원문URL 중복 방지."""
        url = (article.get("source_url") or "").strip()
        if url and await self.exists_by_property("news", "원문URL", url, filter_type="url"):
            logger.info("Skipping duplicate article URL: %s", url)
            return {"id": "", "url": url, "skipped": "true"}

        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        collected_date = article.get("collected_date") or today_str
        sentiment = article.get("sentiment") or "중립"
        if sentiment not in {"긍정", "중립", "부정"}:
            sentiment = "중립"

        title = article.get("title") or "Untitled News"
        props = _build_properties(
            {
                "제목": _prop_title(title),
                "수집일": _prop_date(collected_date),
                "언론사": _prop_select(article.get("publisher") or "미상"),
                "섹터": _prop_multi_select(article.get("sectors") or ["매크로"]),
                "감성": _prop_select(sentiment),
                "원문URL": _prop_url(url),
                "임베딩완료": _prop_checkbox(bool(article.get("embedded", False))),
            }
        )
        body = "\n".join(f"- {line}" for line in article.get("summary_lines", []))
        return await self._create_page_raw("news", title, props, body)

    async def mark_news_embedded(self, page_ids: List[str]) -> None:
        """ChromaDB 적재 성공 후 ① 기사 정제본 DB의 '임베딩완료' 체크박스를 True로 갱신."""
        for pid in page_ids:
            if pid:
                await self.update_page_properties(
                    "news", pid, {"임베딩완료": _prop_checkbox(True)}
                )

    async def save_report(self, report: Dict[str, Any]) -> Dict[str, str]:
        """② 섹터별 리포트 정제본 DB(NOTION_REPORT_DB_ID) 적재 및 원문파일명 중복 방지."""
        filename = (report.get("source_filename") or "").strip()
        if filename and await self.exists_by_property(
            "report", "원문파일명", filename, filter_type="rich_text"
        ):
            logger.info("Skipping duplicate report filename: %s", filename)
            return {"id": "", "url": "", "skipped": "true"}

        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        title = report.get("report_title") or filename or "Untitled Sector Report"
        opinion = (
            report.get("investment_opinion")
            or report.get("target_price")
            or "의견 없음"
        )
        props = _build_properties(
            {
                "리포트명": _prop_title(title),
                "발행일": _prop_date(report.get("published_date") or today_str),
                "증권사": _prop_select(report.get("brokerage") or "기타"),
                "섹터": _prop_select(report.get("sector") or "매크로"),
                "투자의견": _prop_rich_text(opinion),
                "원문파일명": _prop_rich_text(filename or title),
            }
        )
        metrics = "\n".join(f"- {m}" for m in report.get("key_metrics", []))
        body = f"## 핵심 논리\n{report.get('core_thesis', '')}\n\n## 주요 수치\n{metrics}".strip()
        return await self._create_page_raw("report", title, props, body)

    async def save_daily_report(
        self,
        title: str,
        markdown_body: str,
        target_date: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        related_article_ids: Optional[List[str]] = None,
        status: Literal["시작 전", "진행 중", "완료"] = "완료",
    ) -> Dict[str, str]:
        """③ 일일 보고서 DB(NOTION_DAILY_REPORT_DB_ID) 저장 및 참조기사 Relation 연결."""
        date_str = target_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        props = _build_properties(
            {
                "보고서명": _prop_title(title),
                "기준일": _prop_date(date_str),
                "핵심키워드": _prop_multi_select(keywords or []),
                "참조기사": _prop_relation(related_article_ids or []),
                "발행상태": _prop_status(status),
            }
        )
        return await self._create_page_raw("daily_report", title, props, markdown_body)

    async def save_weekly_report(
        self,
        title: str,
        markdown_body: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        target_sectors: Optional[List[str]] = None,
        related_report_ids: Optional[List[str]] = None,
        status: Literal["시작 전", "진행 중", "완료"] = "완료",
    ) -> Dict[str, str]:
        """④ 주간 보고서 DB(NOTION_WEEKLY_REPORT_DB_ID) 저장 및 분석기간 범위/참조리포트 연결."""
        now = datetime.now(timezone.utc)
        end_str = end_date or now.strftime("%Y-%m-%d")
        start_str = start_date or (now - timedelta(days=6)).strftime("%Y-%m-%d")
        props = _build_properties(
            {
                "주차명": _prop_title(title),
                "분석기간": _prop_date(start_str, end_str),
                "주력섹터": _prop_multi_select(target_sectors or []),
                "참조리포트": _prop_relation(related_report_ids or []),
                "발행상태": _prop_status(status),
            }
        )
        return await self._create_page_raw("weekly_report", title, props, markdown_body)

    async def save_brief(
        self,
        report_type: str,
        title: str,
        markdown_body: str,
        quality_approved: bool,
        keywords: Optional[List[str]] = None,
        target_sectors: Optional[List[str]] = None,
        related_ids: Optional[List[str]] = None,
        target_date: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> Dict[str, str]:
        """일일/주간 브리핑 저장 통합 헬퍼."""
        status: Literal["시작 전", "진행 중", "완료"] = (
            "완료" if quality_approved else "진행 중"
        )
        if report_type == "weekly":
            return await self.save_weekly_report(
                title=title,
                markdown_body=markdown_body,
                start_date=start_date,
                end_date=end_date,
                target_sectors=target_sectors,
                related_report_ids=related_ids,
                status=status,
            )
        return await self.save_daily_report(
            title=title,
            markdown_body=markdown_body,
            target_date=target_date,
            keywords=keywords,
            related_article_ids=related_ids,
            status=status,
        )

    async def log_run(
        self,
        job_name: str,
        pipeline: Literal["일간수집", "일간보고서", "주간수집", "주간보고서"],
        result: Literal["성공", "부분실패", "에러"],
        summary: str = "",
        langsmith_url: Optional[str] = None,
    ) -> Dict[str, str]:
        """⑤ 파이프라인 실행 로그 DB(NOTION_LOG_DB_ID)에 실행 이력 및 LangSmith 링크 기록."""
        props = _build_properties(
            {
                "작업명": _prop_title(job_name),
                "실행일시": _prop_date(datetime.now(timezone.utc).isoformat()),
                "파이프라인": _prop_select(pipeline),
                "결과": _prop_select(result),
                "LangSmith링크": _prop_url(langsmith_url),
            }
        )
        return await self._create_page_raw("log", job_name, props, summary)

    async def get_latest_report(self, report_type: str = "daily") -> Optional[Dict[str, Any]]:
        """최신 일일/주간 보고서 조회 (MCP 서버 get_latest_report 도구용)."""
        db_key: DBKey = "weekly_report" if report_type == "weekly" else "daily_report"

        if not self._is_live(db_key):
            items = self._memory_store.get(db_key, [])
            return items[-1] if items else None

        db_id = self._get_db_id(db_key)
        payload = {
            "sorts": [{"timestamp": "created_time", "direction": "descending"}],
            "page_size": 1,
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{NOTION_API_BASE}/databases/{db_id}/query",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            results = resp.json().get("results", [])
            return results[0] if results else None


notion_client = NotionClient()
