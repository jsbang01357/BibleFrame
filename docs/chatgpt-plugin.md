# BibleFrame ChatGPT 플러그인 연결

## 현재 범위

BibleFrame은 ChatGPT 개발자 모드에서 추가할 수 있는 공개 Streamable HTTP MCP 서버를
제공한다. 현재 단계는 개인 테스트용 원격 플러그인이며 ChatGPT 플러그인 디렉터리 공개
심사는 아직 신청하지 않는다.

- 이름: `BibleFrame Catholic Bible`
- MCP 주소: `https://bibleframe.jisong.dev/mcp`
- 인증: 없음
- 권한: 공개 본문 읽기 전용
- 사용자 데이터 저장: 없음
- 본문 성격: Public Domain WEB-C 기반 비공인 한국어 기계 번역 초안

## ChatGPT에 추가

1. ChatGPT의 `Settings → Security and login`에서 `Developer mode`를 켠다.
2. `Settings → Plugins` 또는 `https://chatgpt.com/plugins`를 연다.
3. 더하기 버튼을 누르고 이름과 설명을 입력한다.
4. MCP 주소에 `https://bibleframe.jisong.dev/mcp`를 입력한다.
5. 발견된 다섯 도구와 읽기 전용 표시를 확인한다.
6. 새 대화의 도구 메뉴에서 BibleFrame을 선택하고 평가 질의를 실행한다.

개발자 모드 메뉴는 계정이나 워크스페이스 정책에 따라 보이지 않을 수 있다.

## 제공 도구

| 도구 | 용도 | 외부 생성 모델 호출 |
| --- | --- | --- |
| `search` | 위치 표기나 주제로 최대 다섯 본문 검색 | 없음 |
| `fetch` | 검색 결과 ID로 근거 본문과 출처 URL 조회 | 없음 |
| `get_chapter` | 책 이름과 장 번호로 한 장 전체 조회 | 없음 |
| `random_verse` | 전체·구약·신약·특정 책에서 무작위 한 절 조회 | 없음 |
| `get_chapter_audio` | Kore·Charon 장별 MP3와 읽기 링크 조회 | 없음 |

`search`와 `fetch`는 ChatGPT 지식 검색 호환 형태를 사용한다. ChatGPT가 가져온 본문을
바탕으로 답하므로 Qwen을 다시 호출하지 않아 이중 모델 비용과 지연을 피한다. 웹사이트의
`/api/rag`는 기존 Haystack 하이브리드 검색과 Qwen 답변을 계속 제공한다.

## 평가 질의

- `요 3:16을 찾아서 본문과 링크를 보여줘.`
- `두려울 때 읽을 만한 성경 구절을 찾아 근거와 함께 설명해줘.`
- `토빗기 1장을 읽어줘.`
- `신약에서 랜덤 말씀 하나 골라줘.`
- `요한 복음 3장 Charon 음성 링크를 줘. 절 번호는 읽는지도 알려줘.`
- `검색 결과 첫 번째 ID를 fetch해서 전체 근거를 보여줘.`

## 직접 검증

저장소의 통합 검사는 실제 로컬 Streamable HTTP 연결로 초기화, 도구 목록, 성공·실패
호출을 확인한다.

```bash
HAYSTACK_TELEMETRY_ENABLED=False python3 scripts/test_mcp_server.py
python3 scripts/test_mcp_server.py --endpoint https://bibleframe.jisong.dev/mcp
```

운영 주소는 MCP Inspector에서도 확인한다.

```bash
npx @modelcontextprotocol/inspector@latest
```

Inspector에서 전송 방식을 `Streamable HTTP`, 주소를
`https://bibleframe.jisong.dev/mcp`로 지정한다.

## 공개 심사 전 추가 작업

ChatGPT 플러그인 디렉터리에 공개하려면 현재 개발자 모드 연결과 별도로 개인정보 처리방침,
지원 연락처, 대표 아이콘·설명, 도구별 테스트 케이스, 심사 제출 정보를 준비하고 실제
ChatGPT·Codex 지원 표면에서 평가를 다시 실행한다.
