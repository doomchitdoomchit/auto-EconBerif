import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from src.config.settings import get_embedding_model, settings

logger = logging.getLogger("auto_econbrief.chroma")

DEFAULT_SAMPLE_DOCS = [
    Document(
        page_content="2026년 한국은행 금통위는 기준금리를 연 2.50%로 동결하며 가계부채와 부동산 동향을 주시하기로 했습니다.",
        metadata={"sector": "통화정책", "doc_type": "news", "timestamp": 20261130},
    ),
    Document(
        page_content="미국 연준(Fed)은 물가상승률 2% 목표 달성에 따라 2026년 상반기 추가 금리 인하 가능성을 가시화했습니다.",
        metadata={"sector": "거시경제", "doc_type": "news", "timestamp": 20261130},
    ),
]


class ChromaDBClient:
    """ChromaDB 벡터 저장 및 메타데이터(날짜·섹터·문서유형) 필터링 검색 클라이언트."""

    DAILY_COLLECTION = "daily_news"
    REPORTS_COLLECTION = "sector_reports"

    def __init__(
        self,
        persist_directory: Optional[str] = None,
        embedding_function: Optional[Embeddings] = None,
    ) -> None:
        self.persist_directory = persist_directory or settings.CHROMA_PERSIST_DIR
        self._embedding_function = embedding_function
        self._collections: Dict[str, Chroma] = {}
        self._memory_fallback: Dict[str, List[Document]] = {
            self.DAILY_COLLECTION: list(DEFAULT_SAMPLE_DOCS),
            self.REPORTS_COLLECTION: [],
        }

    def _get_embeddings(self) -> Optional[Embeddings]:
        if self._embedding_function is not None:
            return self._embedding_function
        if not settings.GOOGLE_API_KEY:
            return None
        return get_embedding_model()

    def init_collections(self) -> bool:
        """daily_news 및 sector_reports 컬렉션 초기화.

        임베딩 API 키가 없는 테스트/오프라인 환경에서는 인메모리 폴백으로 동작합니다.
        """
        embeddings = self._get_embeddings()
        if embeddings is None:
            logger.warning("GOOGLE_API_KEY missing: using in-memory fallback instead of Chroma embeddings")
            return False

        for name in (self.DAILY_COLLECTION, self.REPORTS_COLLECTION):
            if name not in self._collections:
                kwargs: Dict[str, Any] = {
                    "collection_name": name,
                    "embedding_function": embeddings,
                }
                if self.persist_directory and self.persist_directory != ":memory:":
                    kwargs["persist_directory"] = self.persist_directory
                self._collections[name] = Chroma(**kwargs)
        logger.info("Initialized ChromaDB collections (%s)", ", ".join(self._collections.keys()))
        return True

    def add_documents(
        self,
        documents: List[Document],
        collection_name: str = DAILY_COLLECTION,
    ) -> int:
        """문서 리스트를 지정 컬렉션에 저장."""
        if not documents:
            return 0

        now_int = int(datetime.now(timezone.utc).strftime("%Y%m%d"))
        normalized: List[Document] = []
        for doc in documents:
            meta = dict(doc.metadata or {})
            meta.setdefault("timestamp", now_int)
            meta.setdefault("doc_type", "news" if collection_name == self.DAILY_COLLECTION else "report")
            normalized.append(Document(page_content=doc.page_content, metadata=meta))

        self._memory_fallback.setdefault(collection_name, []).extend(normalized)

        if self.init_collections() and collection_name in self._collections:
            self._collections[collection_name].add_documents(normalized)
        return len(normalized)

    @staticmethod
    def _build_where_filter(
        timestamp_gte: Optional[int] = None,
        sector: Optional[str] = None,
        doc_type: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        clauses: List[Dict[str, Any]] = []
        if timestamp_gte is not None:
            clauses.append({"timestamp": {"$gte": timestamp_gte}})
        if sector:
            clauses.append({"sector": sector})
        if doc_type:
            clauses.append({"doc_type": doc_type})
        if not clauses:
            return None
        return clauses[0] if len(clauses) == 1 else {"$and": clauses}

    def search_with_scores(
        self,
        query: str,
        collection_name: str = DAILY_COLLECTION,
        k: int = 4,
        timestamp_gte: Optional[int] = None,
        sector: Optional[str] = None,
        doc_type: Optional[str] = None,
    ) -> List[Tuple[Document, float]]:
        """메타데이터 필터를 적용해 유사도 점수와 함께 문서를 검색."""
        where_filter = self._build_where_filter(timestamp_gte, sector, doc_type)

        if self.init_collections() and collection_name in self._collections:
            try:
                results = self._collections[collection_name].similarity_search_with_relevance_scores(
                    query, k=k, filter=where_filter
                )
                if results:
                    return results
            except Exception as exc:
                logger.warning("Chroma search fallback triggered: %s", exc)

        # Fallback keyword match on in-memory store when DB is empty or offline
        candidates = self._memory_fallback.get(collection_name, [])
        filtered: List[Tuple[Document, float]] = []
        query_terms = [t.lower() for t in query.split() if t.strip()]

        for doc in candidates:
            meta = doc.metadata or {}
            if timestamp_gte is not None and int(meta.get("timestamp", 0)) < timestamp_gte:
                continue
            if sector and meta.get("sector") != sector:
                continue
            if doc_type and meta.get("doc_type") != doc_type:
                continue

            content_lower = doc.page_content.lower()
            hits = sum(1 for term in query_terms if term in content_lower)
            if hits > 0 or not query_terms:
                score = round(min(0.95, 0.4 + 0.15 * hits), 3)
                filtered.append((doc, score))

        filtered.sort(key=lambda pair: pair[1], reverse=True)
        return filtered[:k]

    def search_documents(
        self,
        query: str,
        collection_name: str = DAILY_COLLECTION,
        k: int = 4,
        timestamp_gte: Optional[int] = None,
        sector: Optional[str] = None,
        doc_type: Optional[str] = None,
    ) -> List[Document]:
        """점수를 제외한 Document 리스트만 반환하는 편의 메서드."""
        return [
            doc
            for doc, _score in self.search_with_scores(
                query=query,
                collection_name=collection_name,
                k=k,
                timestamp_gte=timestamp_gte,
                sector=sector,
                doc_type=doc_type,
            )
        ]


chroma_client = ChromaDBClient()
