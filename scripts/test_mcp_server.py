#!/usr/bin/env python3
"""실제 Streamable HTTP 연결로 BibleFrame MCP 도구를 회귀 검사한다."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_until_ready(url: str, process: subprocess.Popen[bytes]) -> None:
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError(f"MCP 테스트 서버가 조기 종료되었습니다: {process.returncode}")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.1)
    raise RuntimeError("MCP 테스트 서버 준비 시간이 초과되었습니다.")


def payload(result: object) -> dict[str, object]:
    content = getattr(result, "content")
    assert len(content) == 1
    assert content[0].type == "text"
    decoded = json.loads(content[0].text)
    assert decoded == getattr(result, "structuredContent")
    return decoded


async def verify(endpoint: str) -> None:
    async with streamable_http_client(endpoint) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            initialized = await session.initialize()
            assert initialized.serverInfo.name == "BibleFrame Catholic Bible"

            listed = await session.list_tools()
            by_name = {tool.name: tool for tool in listed.tools}
            assert set(by_name) == {
                "search",
                "fetch",
                "get_chapter",
                "random_verse",
                "get_chapter_audio",
            }
            assert set(by_name["search"].inputSchema["properties"]) == {"query"}
            assert set(by_name["fetch"].inputSchema["properties"]) == {"id"}
            for tool in listed.tools:
                assert tool.annotations is not None
                assert tool.annotations.readOnlyHint is True
                assert tool.annotations.destructiveHint is False
                assert tool.annotations.openWorldHint is False

            search_result = await session.call_tool("search", {"query": "요 3:16"})
            assert search_result.isError is False
            search_payload = payload(search_result)
            results = search_payload["results"]
            assert len(results) == 5
            assert results[0]["id"] == "verse:JHN:3:16"
            assert results[0]["url"].endswith("book=JHN&chapter=3&verse=16")

            fetch_result = await session.call_tool("fetch", {"id": results[0]["id"]})
            assert fetch_result.isError is False
            fetch_payload = payload(fetch_result)
            assert fetch_payload["reference"] == "요한 복음서 3장 16절"
            assert "세상을 이처럼 사랑" in fetch_payload["text"]

            chapter_result = await session.call_tool(
                "get_chapter", {"book": "요한 복음", "chapter": 3},
            )
            chapter_payload = payload(chapter_result)
            assert chapter_payload["book_code"] == "JHN"
            assert chapter_payload["verse_count"] == 36
            assert chapter_payload["text"].splitlines()[0].startswith("1 ")

            random_result = await session.call_tool("random_verse", {"testament": "old"})
            random_payload = payload(random_result)
            assert random_payload["testament"] == "old"
            assert random_payload["url"].startswith("https://bibleframe.jisong.dev/")

            audio_result = await session.call_tool(
                "get_chapter_audio",
                {"book": "요한 복음", "chapter": 3, "voice": "charon"},
            )
            audio_payload = payload(audio_result)
            assert audio_payload["verse_numbers_spoken"] is False
            assert audio_payload["audio_url"].endswith("/charon/JHN/003.mp3")

            missing_result = await session.call_tool("fetch", {"id": "missing-passage"})
            assert missing_result.isError is True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", help="이미 배포된 MCP 주소를 직접 검증")
    args = parser.parse_args()
    if args.endpoint:
        asyncio.run(verify(args.endpoint))
        print(f"운영 MCP 5개 읽기 도구 검증 완료: {args.endpoint}")
        return

    port = free_port()
    env = {
        **os.environ,
        "HAYSTACK_TELEMETRY_ENABLED": "False",
        "PUBLIC_BASE_URL": "https://bibleframe.jisong.dev",
    }
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "service.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=ROOT,
        env=env,
    )
    try:
        wait_until_ready(f"http://127.0.0.1:{port}/api/health", process)
        asyncio.run(verify(f"http://127.0.0.1:{port}/mcp"))
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    print("MCP Streamable HTTP와 5개 읽기 도구 검증 완료")


if __name__ == "__main__":
    main()
