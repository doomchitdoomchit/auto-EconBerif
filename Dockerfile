# Dockerfile
FROM python:3.12-slim

# 공식 uv 바이너리 복사
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# 파이썬 출력 버퍼링 방지 및 바이트코드 생성 비활성화
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# 시스템 필수 빌드 도구 및 PDF/웹 파싱용 최소 라이브러리 설치
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 의존성 파일만 먼저 복사해 Docker 레이어 캐시 활용
COPY pyproject.toml uv.lock* ./
RUN uv sync --frozen --no-dev --no-install-project

# 소스 코드 복사
COPY main.py ./
COPY src/ ./src/

# 가상환경 PATH 등록
ENV PATH="/app/.venv/bin:$PATH"

# ChromaDB 영속 디렉터리 생성 (배포 시 GCS 버킷이 이 경로에 마운트됨)
RUN mkdir -p /app/data/chroma

# Cloud Run 기본 포트(8080) 노출 및 Uvicorn 실행
EXPOSE 8080
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}"]
