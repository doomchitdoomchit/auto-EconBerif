import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from ddgs import DDGS

logger = logging.getLogger("auto_econbrief.news_crawler")

DEFAULT_ECON_RSS_FEEDS = [
    "https://www.hankyung.com/feed/economy",
    "https://www.mk.co.kr/rss/30100041/",
]

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

def html_to_clean_markdown(html: str) -> str:
    """HTML 본문에서 스크립트·광고 노이즈를 제거하고 깔끔한 텍스트로 정규화."""
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "aside", "noscript"]):
        tag.decompose()
    lines = [line.strip() for line in soup.get_text(separator="\n").splitlines()]
    return "\n".join(line for line in lines if line)


async def fetch_daily_news(
    feeds: Optional[List[str]] = None,
    limit: int = 10,
    fallback_query: str = "한국 미국 거시경제 금리 환율 뉴스",
) -> List[Dict[str, Any]]:
    """경제 매체 RSS에서 당일 기사를 수집하고, 실패 시 무료 DuckDuckGo 뉴스 검색으로 폴백."""
    articles: List[Dict[str, Any]] = []
    target_feeds = feeds if feeds is not None else DEFAULT_ECON_RSS_FEEDS

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    async with httpx.AsyncClient(headers=headers, timeout=10.0, follow_redirects=True) as client:
        for feed_url in target_feeds:
            if len(articles) >= limit:
                break
            publisher = urlparse(feed_url).netloc or "RSS"
            try:
                resp = await client.get(feed_url)
                resp.raise_for_status()
                root = ET.fromstring(resp.text)
                for item in root.findall(".//item"):
                    if len(articles) >= limit:
                        break
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    desc = html_to_clean_markdown(item.findtext("description") or "")
                    pub_date = (item.findtext("pubDate") or "").strip()
                    if title:
                        articles.append(
                            {
                                "title": title,
                                "publisher": publisher,
                                "collected_date": today_str,
                                "source_url": link,
                                "content": desc or title,
                                "published_at": pub_date,
                                "doc_type": "news",
                            }
                        )
            except Exception as exc:
                logger.warning("RSS fetch failed (%s): %s", feed_url, exc)

    if not articles:
        try:
            raw_results = DDGS().text(fallback_query, max_results=min(limit, 5))
            for r in raw_results or []:
                href = r.get("href", "")
                articles.append(
                    {
                        "title": r.get("title", "경제 뉴스"),
                        "publisher": urlparse(href).netloc or "웹검색",
                        "collected_date": today_str,
                        "source_url": href,
                        "content": r.get("body", ""),
                        "published_at": today_str,
                        "doc_type": "news",
                    }
                )
        except Exception as exc:
            logger.warning("DDGS news fallback failed: %s", exc)

    return articles[:limit]
