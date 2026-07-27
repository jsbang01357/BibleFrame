"""ChatGPT에서 연결하는 BibleFrame 읽기 전용 MCP 서버."""

from __future__ import annotations

import json
import os
import re
import secrets
from functools import lru_cache
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from service.audio_catalog import VOICE_SPECS, audio_url
from service.rag_service import (
    DEFAULT_BIBLE,
    HybridRagService,
    load_reference_catalog,
    normalize_reference,
)


DEFAULT_PUBLIC_BASE_URL = "https://bibleframe.jisong.dev"
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", DEFAULT_PUBLIC_BASE_URL).rstrip("/")
NOTICE = "가톨릭 정경 기반 · 비공인 기계 번역 초안"
VERSE_ID_PATTERN = re.compile(r"^(?:VERSE:)?([1-3A-Z]{3})[-:]([0-9]+)[-:]([0-9]+)$")
READ_ONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
READ_ONLY_RANDOM = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=False,
)


def reader_url(book_code: str, chapter: int, verse: int | None = None) -> str:
    suffix = f"?view=reader&book={book_code}&chapter={chapter}"
    if verse is not None:
        suffix += f"&verse={verse}"
    return f"{PUBLIC_BASE_URL}/{suffix}"


def json_result(payload: dict[str, Any]) -> CallToolResult:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structuredContent=payload,
    )


class BibleMcpCatalog:
    """공개 본문·Haystack passage·오디오 위치를 읽기 전용으로 조회한다."""

    def __init__(self) -> None:
        payload = json.loads(DEFAULT_BIBLE.read_text(encoding="utf-8"))
        self.books = {str(book["code"]): book for book in payload["books"]}
        self.verses = list(payload["verses"])
        self.verse_by_key = {
            (str(verse["code"]), int(verse["chapter"]), int(verse["verse"])): verse
            for verse in self.verses
        }
        self.chapter_by_key: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for verse in self.verses:
            key = (str(verse["code"]), int(verse["chapter"]))
            self.chapter_by_key.setdefault(key, []).append(verse)
        self.reference_aliases, _ = load_reference_catalog(DEFAULT_BIBLE)

    @staticmethod
    def _verse_payload(verse: dict[str, Any]) -> dict[str, Any]:
        code = str(verse["code"])
        chapter = int(verse["chapter"])
        number = int(verse["verse"])
        return {
            "id": f"verse:{code}:{chapter}:{number}",
            "reference": f'{verse["book"]} {chapter}장 {number}절',
            "book": verse["book"],
            "book_code": code,
            "testament": verse["testament"],
            "chapter": chapter,
            "verse": number,
            "text": verse["text"],
            "url": reader_url(code, chapter, number),
            "notice": NOTICE,
        }

    def resolve_book(self, value: str) -> str:
        normalized = normalize_reference(value)
        for alias, code in self.reference_aliases:
            if normalized == alias:
                return code
        raise ValueError(f"알 수 없는 성경 책입니다: {value}")

    def verse(self, code: str, chapter: int, number: int) -> dict[str, Any]:
        verse = self.verse_by_key.get((code.upper(), int(chapter), int(number)))
        if verse is None:
            raise ValueError(f"해당 구절을 찾을 수 없습니다: {code} {chapter}:{number}")
        return self._verse_payload(verse)

    def chapter(self, book: str, chapter: int) -> dict[str, Any]:
        code = self.resolve_book(book)
        verses = self.chapter_by_key.get((code, int(chapter)))
        if not verses:
            raise ValueError(f"해당 장을 찾을 수 없습니다: {book} {chapter}장")
        book_meta = self.books[code]
        return {
            "id": f"chapter:{code}:{int(chapter)}",
            "reference": f'{book_meta["name"]} {int(chapter)}장',
            "book": book_meta["name"],
            "book_code": code,
            "chapter": int(chapter),
            "text": "\n".join(f'{verse["verse"]} {verse["text"]}' for verse in verses),
            "verse_count": len(verses),
            "url": reader_url(code, int(chapter)),
            "notice": NOTICE,
        }

    def random_verse(self, testament: str, book: str | None) -> dict[str, Any]:
        candidates = self.verses
        if book:
            code = self.resolve_book(book)
            candidates = [verse for verse in candidates if verse["code"] == code]
            if testament != "all" and self.books[code]["testament"] != testament:
                raise ValueError("선택한 책과 구약·신약 범위가 서로 맞지 않습니다.")
        elif testament != "all":
            candidates = [verse for verse in candidates if verse["testament"] == testament]
        if not candidates:
            raise ValueError("조건에 맞는 구절을 찾을 수 없습니다.")
        return self._verse_payload(secrets.choice(candidates))

    def fetch(self, identifier: str) -> dict[str, Any]:
        match = VERSE_ID_PATTERN.fullmatch(identifier.strip().upper())
        if match:
            return self.verse(match.group(1), int(match.group(2)), int(match.group(3)))

        document = passage_service().documents_by_id.get(identifier)
        if document is None:
            raise ValueError(f"해당 본문 ID를 찾을 수 없습니다: {identifier}")
        source = HybridRagService.source_for(document, 1)
        return {
            "id": str(document.id),
            "title": source["reference"],
            "text": source["content"],
            "url": f'{PUBLIC_BASE_URL}{source["reader_url"]}',
            "metadata": {
                "book": source["book"],
                "book_code": source["book_code"],
                "chapter": source["chapter"],
                "verse_start": source["verse_start"],
                "verse_end": source["verse_end"],
                "notice": NOTICE,
            },
        }


class PassageSearch:
    """Qwen·Vertex 호출 없이 Haystack BM25 passage만 검색한다."""

    def __init__(self) -> None:
        self.service = HybridRagService(embeddings_path=None, generation_enabled=False)
        self.documents_by_id = {str(document.id): document for document in self.service.documents}

    def search(self, query: str) -> list[dict[str, str]]:
        documents = self.service.retrieve(query.strip(), top_k=5)
        results: list[dict[str, str]] = []
        for index, document in enumerate(documents, 1):
            source = HybridRagService.source_for(document, index)
            identifier = str(source["id"])
            content_lines = str(source["content"]).splitlines()
            if source["verse_start"] == source["verse_end"] and len(content_lines) == 1:
                identifier = (
                    f'verse:{source["book_code"]}:{source["chapter"]}:{source["verse_start"]}'
                )
            results.append({
                "id": identifier,
                "title": source["reference"],
                "url": f'{PUBLIC_BASE_URL}{source["reader_url"]}',
            })
        return results


@lru_cache(maxsize=1)
def catalog() -> BibleMcpCatalog:
    return BibleMcpCatalog()


@lru_cache(maxsize=1)
def passage_service() -> PassageSearch:
    return PassageSearch()


mcp = FastMCP(
    name="BibleFrame Catholic Bible",
    instructions=(
        "Search and read BibleFrame's open Korean Catholic-canon draft. "
        "Use search before fetch when the exact passage ID is unknown. "
        "The text is an unofficial machine translation based on the public-domain "
        "World English Bible (Catholic); never present it as the CBCK official Bible, "
        "liturgical text, or doctrinal authority. All tools are read-only."
    ),
    website_url=PUBLIC_BASE_URL,
    host="0.0.0.0",
    streamable_http_path="/mcp",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[
            "bibleframe.jisong.dev",
            "bibleframe-1097794617970.asia-northeast1.run.app",
            "127.0.0.1:*",
            "localhost:*",
        ],
        allowed_origins=[
            "https://chatgpt.com",
            "https://chat.openai.com",
            "https://platform.openai.com",
            "http://127.0.0.1:*",
            "http://localhost:*",
        ],
    ),
)


@mcp.tool(
    title="성경 본문 검색",
    description=(
        "Search the BibleFrame Korean Catholic-canon draft for a reference or topic. "
        "Use Korean references such as '요 3:16' or concepts such as '두려움 위로'. "
        "Returns up to five result IDs for fetch."
    ),
    annotations=READ_ONLY,
)
def search(
    query: Annotated[str, Field(min_length=1, max_length=500, description="성경 위치 또는 검색어")],
) -> CallToolResult:
    return json_result({"results": passage_service().search(query)})


@mcp.tool(
    title="성경 본문 가져오기",
    description=(
        "Fetch one BibleFrame passage by an opaque ID returned from search. "
        "Use this after search to read the complete source text and citation metadata."
    ),
    annotations=READ_ONLY,
)
def fetch(
    id: Annotated[str, Field(min_length=1, max_length=200, description="search가 반환한 본문 ID")],
) -> CallToolResult:
    return json_result(catalog().fetch(id))


@mcp.tool(
    title="성경 한 장 읽기",
    description=(
        "Read one complete Bible chapter with verse numbers. "
        "The book accepts Korean names, abbreviations, English names, or USFM codes such as JHN."
    ),
    annotations=READ_ONLY,
)
def get_chapter(
    book: Annotated[str, Field(min_length=1, max_length=80, description="책 이름·약칭·영문명·코드")],
    chapter: Annotated[int, Field(ge=1, le=176, description="장 번호")],
) -> CallToolResult:
    return json_result(catalog().chapter(book, chapter))


@mcp.tool(
    title="무작위 말씀",
    description=(
        "Pick one random verse from all 73 books, the Old Testament, the New Testament, "
        "or an optional specific book."
    ),
    annotations=READ_ONLY_RANDOM,
)
def random_verse(
    testament: Annotated[
        Literal["all", "old", "new"],
        Field(description="전체(all), 구약(old), 신약(new)"),
    ] = "all",
    book: Annotated[
        str | None,
        Field(max_length=80, description="선택 사항: 특정 책 이름·약칭·영문명·코드"),
    ] = None,
) -> CallToolResult:
    return json_result(catalog().random_verse(testament, book))


@mcp.tool(
    title="장별 오디오 가져오기",
    description=(
        "Get the public MP3 URL for a full Bible chapter in the Kore or Charon Korean voice. "
        "The prerecorded audio omits verse numbers and is suitable for bedtime listening."
    ),
    annotations=READ_ONLY,
)
def get_chapter_audio(
    book: Annotated[str, Field(min_length=1, max_length=80, description="책 이름·약칭·영문명·코드")],
    chapter: Annotated[int, Field(ge=1, le=176, description="장 번호")],
    voice: Annotated[Literal["kore", "charon"], Field(description="kore(여성) 또는 charon(남성)")] = "kore",
) -> CallToolResult:
    chapter_result = catalog().chapter(book, chapter)
    voice_spec = next(spec for spec in VOICE_SPECS if spec["id"] == voice)
    return json_result({
        "reference": chapter_result["reference"],
        "book_code": chapter_result["book_code"],
        "chapter": chapter_result["chapter"],
        "voice": voice_spec,
        "audio_url": audio_url(voice, str(chapter_result["book_code"]), int(chapter_result["chapter"])),
        "reader_url": chapter_result["url"],
        "verse_numbers_spoken": False,
        "notice": NOTICE,
    })
