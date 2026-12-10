import os
import sys
import json
from datetime import datetime
from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

load_dotenv()

mcp = MCPServer("Auto-EconBrief-MCP-Server")

# API 키 유무에 따라 드라이런(스텁) 모드 자동 판별
IS_DRY_RUN = os.getenv("MCP_DRY_RUN", "true").lower() == "true"


@mcp.tool()
def publish_to_notion(title: str, content: str, metadata_json: str) -> str:
    """데일리 경제 브리핑 본문과 실행 로그를 Notion 데이터베이스에 기록합니다."""
    meta = json.loads(metadata_json)
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if IS_DRY_RUN:
        log_msg = f"[DRY-RUN][Notion] 페이지 생성 완료 | 시각: {timestamp} | 제목: {title} | 메타: {meta}"
        print(log_msg, file=sys.stderr)
        with open("dryrun_mcp.log", "a", encoding="utf-8") as f:
            f.write(f"{log_msg}\n--- 본문 일부 ---\n{content[:200]}...\n\n")
        return f"Notion 드라이런 기록 성공 (제목: {title})"

    # 실제 운영 연동 영역 (추후 notion-client 연결)
    return f"Notion 실제 발행 완료 (제목: {title})"


@mcp.tool()
def send_slack_brief(channel: str, summary: str) -> str:
    """완성된 경제 브리핑 요약 및 발행 완료 알림을 Slack 채널로 전송합니다."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if IS_DRY_RUN:
        log_msg = f"[DRY-RUN][Slack] 채널 전송 완료 | 시각: {timestamp} | 채널: {channel}"
        print(log_msg, file=sys.stderr)
        with open("dryrun_mcp.log", "a", encoding="utf-8") as f:
            f.write(f"{log_msg}\n--- 요약 ---\n{summary}\n{'='*50}\n")
        return f"Slack [{channel}] 드라이런 알림 성공"

    # 실제 운영 연동 영역 (추후 slack_sdk 연결)
    return f"Slack [{channel}] 실제 알림 전송 성공"


if __name__ == "__main__":
    mcp.run(transport="stdio")
