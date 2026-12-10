# 📈 Auto Econ Brief (자동 경제 리서치 & 브리핑 에이전트)

`main.py`를 프로젝트 루트(최상위)로 분리하여 실행 진입점을 명확히 구성하고, 수집·정제·벡터 검색·보고서 생성·외부 연동을 모듈화한 경제 리서치 AI 에이전트 프로젝트입니다.  
**Google Cloud Run** 기반의 서버리스 컨테이너로 배포되며, **Cloud Scheduler**를 통해 평일 지정된 시간마다 자동으로 실행됩니다.

---

## 🔔 실행 결과 예시

Cloud Scheduler 트리거 후 에이전트가 일일·주간 보고서 생성을 완료하면 **Notion 데이터베이스**에 원문 페이지가 자동 생성되며, 지정된 **Slack 채널**로 핵심 요약과 링크가 전송됩니다.

### 1. Slack 일일 브리핑 알림
![Slack 일일 경제 브리핑 알림](./docs/images/slack_alert.png)

### 2. Notion 자동 생성 보고서
![Notion 자동 생성 보고서](./docs/images/notion_report.png)
---

## 📄 파일별 상세 역할 및 내부 구성

### 1. 루트 실행 파일
- **`main.py`**
  - **역할:** FastAPI 애플리케이션 인스턴스를 생성하고 Uvicorn 서버를 구동하는 최상위 진입점입니다.
  - **주요 구성:**
    - `lifespan` 컨텍스트 매니저를 통한 앱 시작/종료 시 ChromaDB 연결 및 LangSmith 트레이싱 초기화
    - `/webhook/daily`, `/webhook/weekly` 등 외부 스케줄러(Cloud Scheduler, Cron, n8n 등)가 호출할 비동기 `POST` 엔드포인트
    - 긴 에이전트 작업이 HTTP 타임아웃에 걸리지 않도록 처리하는 `BackgroundTasks` 및 상태 조회(`/status/{job_id}`) 라우터

### 2. `src/config/` (설정 및 관측성)
- **`settings.py`**
  - **역할:** `.env` 파일의 값을 타입 안전하게 로드하고 전역 설정 객체(`settings`)로 제공합니다.
  - **주요 구성:** `pydantic-settings`의 `BaseSettings` 클래스를 상속받아 `NOTION_API_KEY`, 5개 `NOTION_DB_ID`, `SLACK_WEBHOOK_URL`, `GOOGLE_API_KEY`(또는 `OPENAI_API_KEY`), `LANGCHAIN_API_KEY`, LLM 모델명(경량/고성능 분리) 등을 정의합니다.
- **`logging.py`**
  - **역할:** 애플리케이션 로그 포맷과 LangSmith 관측 환경변수를 일관되게 설정합니다.
  - **주요 구성:** 표준 `logging` 또는 `loguru` 설정, `LANGCHAIN_TRACING_V2=true` 활성화 함수, 파이프라인 실패 시 Notion 실행 로그 DB에 에러 트레이스를 기록하는 헬퍼 함수

### 3. `src/schemas/` (데이터 규격 및 그래프 상태)
- **`extraction.py`**
  - **역할:** LLM의 Structured Output을 강제하기 위한 입출력 데이터 모델을 정의합니다.
  - **주요 구성:** `CleanedNewsSchema`(제목, 3줄 요약, 섹터 리스트, 감성 점수, 핵심 키워드), `CleanedReportSchema`(증권사, 섹터, 목표가, 핵심 논리, 주요 수치 요약), `ResearchPlanSchema`(일일/주간 보고서 목차 및 검색 쿼리 목록)
- **`state.py`**
  - **역할:** LangGraph의 각 노드가 데이터를 주고받는 공유 메모리(`State`) 구조를 정의합니다.
  - **주요 구성:** `TypedDict`와 `Annotated`(병렬 결과 병합용 `operator.add`, `operator.or_` 등)를 활용한 `DailyReportState`, `WeeklyReportState`, 그리고 주간 보고서 병렬 실행 시 각 섹터 에이전트가 독립적으로 사용하는 `SectorSubState`

### 4. `src/database/` (저장소 및 알림 연동)
- **`notion_client.py`**
  - **역할:** Notion API를 래핑하여 5개 데이터베이스의 조회·생성·업데이트를 처리합니다.
  - **주요 구성:** 중복 URL/파일명 체크 함수, 마크다운 텍스트를 Notion 전용 블록(`Heading`, `Bullet`, `Callout`, `Table`) JSON으로 변환하는 파서, 일일/주간 보고서 DB에 원천 기사/리포트 DB 페이지를 연결하는 Relation 매핑 로직
- **`chroma_client.py`**
  - **역할:** 벡터 임베딩 적재 및 메타데이터 기반 하이브리드 검색을 담당합니다.
  - **주요 구성:** `daily_news` 및 `sector_reports` 컬렉션 초기화, 날짜(`timestamp`)·섹터(`sector`)·문서유형(`doc_type`) 필터링 검색 함수, 검색 결과의 유사도 점수를 함께 반환하는 래퍼 메서드

### 5. `src/crawlers/` (데이터 수집 및 전처리)
- **`news_crawler.py`**
  - **역할:** 매일 아침 지정된 경제 매체 RSS 및 뉴스 페이지에서 당일 기사를 수집합니다.
  - **주요 구성:** 비동기 HTTP 클라이언트(`httpx`) 기반 수집기, 본문 HTML 노이즈 제거 및 마크다운 변환 로직, 당일 수집된 원시 기사 리스트 반환 함수
- **`report_parser.py`**
  - **역할:** 주말마다 섹터별 증권사 리포트 PDF를 다운로드하고 텍스트와 표를 추출합니다.
  - **주요 구성:** PDF 수집기 및 Docling 또는 PyMuPDF(`pypdf`) 기반 파싱 함수(복잡한 재무 표를 마크다운 테이블로 보존하여 반환)

### 6. `src/nodes/` (LangGraph 실행 단위)
- **`ingest_nodes.py`**
  - **역할:** 수집된 원시 데이터를 정제해 두 저장소에 동기화합니다.
  - **주요 구성:** 경량 LLM을 호출해 `CleanedNewsSchema`로 구조화하는 `extract_metadata_node`, Notion DB에 페이지를 생성하는 `save_notion_node`, 청킹 후 ChromaDB에 임베딩하는 `embed_chroma_node`
- **`planner_nodes.py`**
  - **역할:** 수집된 데이터를 조망하여 보고서의 뼈대와 검색 전략을 수립합니다.
  - **주요 구성:** 당일 뉴스 중 핵심 이슈 3~4개를 도출하는 `daily_planner_node`, 한 주간 누적 데이터에서 주력 섹터를 선정해 섹터별 병렬 작업(`Send` API용)을 분배하는 `weekly_orchestrator_node`
- **`research_nodes.py`**
  - **역할:** 에이전틱 RAG(Self-RAG) 패턴으로 근거 자료를 수집하고 검증합니다.
  - **주요 구성:** ChromaDB를 병렬 조회하는 `retrieve_context_node`, 검색된 문서가 질문에 답하기에 충분한지 경량 모델로 평가하고 부족하면 검색어를 재작성해 루프를 돌리는 `grade_and_rewrite_node`
- **`writer_nodes.py`**
  - **역할:** 최종 보고서 생성, 품질 검수, 외부 발행을 담당합니다.
  - **주요 구성:** 고성능 모델로 초안을 쓰는 `draft_writer_node`, 환각 여부와 논리적 연결성을 검수하는 `critic_node`, 최종본을 Notion DB에 저장하고 Slack Webhook으로 요약 알림과 링크를 발송하는 `publish_and_notify_node`

### 7. `src/workflows/` (에이전트 오케스트레이션)
- **`ingest_graph.py`**
  - **역할:** `수집 → 구조화 추출 → Notion 저장 → Chroma 임베딩`으로 이어지는 선형·병렬 적재 그래프를 컴파일합니다.
- **`daily_graph.py`**
  - **역할:** `Planner → Parallel Researcher(Send API) → Writer → Critic 조건부 엣지 → Notion/Slack 발행`으로 구성된 Plan-and-Execute 일일 보고서 그래프를 정의합니다.
- **`weekly_graph.py`**
  - **역할:** `Orchestrator → 섹터별 Specialist 서브그래프 병렬 실행 → Macro Synthesizer 통합 → 검수 및 발행`으로 이어지는 멀티 에이전트 주간 그래프를 정의합니다.

### 8. `src/mcp_server/` (외부 에이전트 확장)
- **`server.py`**
  - **역할:** 구축된 경제 리서치 DB를 Claude Desktop, Cursor 등 외부 AI 클라이언트에서 직접 활용할 수 있게 노출합니다.
  - **주요 구성:** FastMCP 기반 서버 구현체로, `search_econ_knowledge(query, sector, days)`(ChromaDB 검색)와 `get_latest_report(report_type)`(Notion 최신 보고서 조회)를 `@mcp.tool()`로 등록합니다.

---

## 📂 최종 프로젝트 디렉터리 구조

```text
econ-research-agent/
├── .env                        # API 키 및 환경변수 (Git 제외)
├── .gitignore                  # Git 버전 관리 제외 목록
├── .dockerignore               # 컨테이너 빌드 제외 목록
├── Dockerfile                  # Cloud Run 배포용 이미지 빌드 설정
├── pyproject.toml              # 패키지 및 의존성 관리
├── main.py                     # [루트] FastAPI & Uvicorn 실행 진입점
├── docs/
│   └── images/
│       ├── slack_alert.png     # Slack 알림 실행 결과 캡처
│       └── notion_report.png   # Notion 보고서 생성 결과 캡처
├── src/
│   ├── __init__.py
│   ├── config/
│   │   ├── settings.py         # 환경변수 검증 및 설정 객체
│   │   └── logging.py          # 로깅 및 LangSmith 트레이싱 설정
│   ├── schemas/
│   │   ├── extraction.py       # 뉴스/리포트 정제용 Pydantic 스키마
│   │   └── state.py            # LangGraph 상태(State) 정의
│   ├── database/
│   │   ├── notion_client.py    # 5개 Notion DB 연동 및 블록 변환기
│   │   └── chroma_client.py    # ChromaDB 벡터 저장 및 하이브리드 검색
│   ├── crawlers/
│   │   ├── news_crawler.py     # 일일 경제 뉴스 수집기
│   │   └── report_parser.py    # 주간 섹터 리포트 PDF 수집 및 파서
│   ├── nodes/
│   │   ├── ingest_nodes.py     # 정제 → Notion 적재 → Chroma 임베딩 노드
│   │   ├── planner_nodes.py    # 일일/주간 보고서 목차 및 질문 생성 노드
│   │   ├── research_nodes.py   # 병렬 검색 및 Self-RAG 품질 검증 노드
│   │   └── writer_nodes.py     # 보고서 집필, 자가 비평, Slack 알림 노드
│   ├── workflows/
│   │   ├── ingest_graph.py     # 수집·적재 파이프라인 그래프
│   │   ├── daily_graph.py      # 일일 보고서 Plan-and-Execute 그래프
│   │   └── weekly_graph.py     # 주간 보고서 멀티 에이전트 그래프
│   └── mcp_server/
│       └── server.py           # 외부 에이전트 연동용 MCP 서버
└── tests/
    └── test_workflows.py       # 그래프 단위 및 통합 테스트
```
---
🚧 Work In Progress (개발 및 고도화 진행 중)
- ~~utc -> ktc~~
- 보고서에 작성된 기사 첨부 & 링크 백업
---