import io
import logging
from pathlib import Path
from typing import Union

import httpx
from pypdf import PdfReader

logger = logging.getLogger("auto_econbrief.report_parser")


async def download_pdf(url: str, dest_dir: Union[str, Path]) -> Path:
    """증권사 섹터 리포트 PDF를 지정 디렉터리에 비동기 다운로드."""
    target_dir = Path(dest_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = url.rstrip("/").split("/")[-1] or "report.pdf"
    if not filename.lower().endswith(".pdf"):
        filename = f"{filename}.pdf"
    dest_path = target_dir / filename

    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        dest_path.write_bytes(resp.content)

    logger.info("Downloaded PDF report to %s", dest_path)
    return dest_path


def parse_pdf_to_markdown(source: Union[str, Path, bytes]) -> str:
    """PDF 파일 또는 바이트에서 텍스트 및 표 형태의 행을 마크다운으로 추출."""
    if isinstance(source, bytes):
        reader = PdfReader(io.BytesIO(source))
    else:
        reader = PdfReader(str(source))

    sections = []
    for idx, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            sections.append(f"## Page {idx}\n{text}")

    return "\n\n".join(sections).strip()
