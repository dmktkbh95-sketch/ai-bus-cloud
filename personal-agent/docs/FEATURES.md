# 하루 기능 목록 — 서버 기준 (v0.4.3)

이 문서는 **서버(`server/**`)가 실제로 하는 일**을 기준으로 적는다. 앱 화면은 별도 작업이며,
화면이 아직 붙지 않은 기능은 "서버 구현 / 화면 미착수"로 구분한다.

상태 표기
- **구현** — 서버 API가 있고 테스트로 확인한다.
- **스텁** — 스펙(이름·인자)만 있고 실제 동작은 하지 않는다.
- **미착수** — 아직 없거나, 이 환경에서 검증할 수 없다.

## 1. 이번 배치(v0.4.3) — 개인비서의 보편 기능 중 서버 쪽

| 기능 | 상태 | API·근거 | 비고 |
|---|---|---|---|
| 첨부 파일 저장 | 구현 | `POST /api/attachments` | base64 JSON·multipart, 파일당 10MB, `data/attachments/<id>/` |
| 첨부 글자 추출(텍스트) | 구현 | `.txt .md .csv .json .log .py .js .html` | UTF-8 → cp949, 20,000자 상한 |
| 첨부 글자 추출(PDF) | 구현(근사) | zlib + `BT`~`ET` 문자열 | 암호화·객체 스트림·CID 한글은 `pdf_extract_unsupported` |
| 첨부 메타(이미지) | 구현 | 크기·포맷만 | 이미지 내용 이해는 미착수 |
| 첨부 조회·삭제 | 구현 | `GET`·`DELETE /api/attachments/{id}` | 소유권은 대화방과 같은 규칙 |
| 첨부를 대화 문맥에 넣기 | 구현 | `POST /api/chat` `attachments: [id...]` | 합계 20,000자, `contextTruncated` |
| 도구 스펙·파싱 | 구현 | `GET /api/health` `tools`, `server/tools.py` | `create_task`·`create_reminder`·`list_tasks`·`web_search` |
| 도구 실행(상태 변경) | 구현(승인 경로) | `/api/chat` → `pending_approval` 작업 | 승인·실행은 기존 `jobs` 게이트 그대로. 도구가 직접 실행하지 않는다 |
| 도구 실행(읽기) | 구현 | `list_tasks` | 그 자리에서 작업 목록만 읽는다 |
| 웹 검색 | 스텁 | `web_search` → `not_configured` | 외부 API 호출 없음 |
| 대화 목록 | 구현 | `GET /api/conversations` | 제목=첫 사용자 메시지 40자 |
| 대화 본문 검색 | 구현 | `GET /api/conversations/search?q=` | LIKE, 최대 50건 |
| 대화 삭제 | 구현 | `DELETE /api/conversations/{id}` | 메시지까지 삭제 |
| 내보내기/백업 | 구현 | `GET /api/export?format=json` | 승인 토큰·증거·키 제외, 첨부는 메타만 |
| PWA 매니페스트·서비스 워커 | 구현(서버) | `/manifest.webmanifest`·`/sw.js`·`/icon.svg` | network-first, 마지막 화면 1개. 실제 설치·오프라인은 미검증 |
| 테마 | 구현 | `/api/persona` `theme` | `light`·`dark`·`system`, 기본 `system` |

테스트: `tests/smoke_test.py` 36~41절(38개 확인). 실모델·실기기 검증은 이 환경에 Ollama·node가 없어 **미검증**이다.

## 2. 이미 있는 기능(이번 배치 이전)

| 기능 | 상태 | API |
|---|---|---|
| 대화(로컬 모델 우선, 외부는 명시 허용 시) | 구현 | `POST /api/chat`, `POST /v1/chat/completions` |
| 인격(시스템 프롬프트 본문) | 구현 | `GET`·`PUT /api/persona` |
| 기억 저장·승인·삭제 | 구현 | `GET`·`POST /api/memories`, `DELETE /api/memories/{id}` |
| 작업 큐와 승인 게이트 | 구현 | `POST /api/jobs`, `/{id}/approve`·`/run`·`/cancel`·`/state` |
| 작업 실행 워커 | 구현 | `HARU_WORKER=1`, `server/worker.py` |
| 대화 이어가기·소유권 | 구현 | `GET /api/conversations/{id}/messages`, `X-Haru-Conversation` |
| 스트리밍 응답 | 구현 | `/v1/chat/completions` `stream: true` |
| 실행 증거(내부 관측) | 구현 | `jobs.evidence` — API 미노출 |

## 3. 아직 없는 것(미착수)

| 기능 | 상태 | 왜 |
|---|---|---|
| 첨부 화면(올리기·목록·미리보기) | 미착수 | 앱 화면은 별도 작업. 서버 API만 준비됨 |
| 도구 호출 화면(승인 카드) | 미착수 | 승인 UI는 기존 "하는 일" 화면 작업에 붙는다 |
| 알림 실제 발송(리마인더) | 미착수 | `create_reminder`는 시각을 작업 payload에 남길 뿐, 발송 스케줄러가 없다 |
| 웹 검색 실제 호출 | 스텁 | 외부 API·유료 서비스 금지(이 배치의 제약). 검색 제공자 선택은 다음 결정 |
| 이미지 내용 이해(OCR·비전) | 미착수 | 메타데이터만 저장 |
| DOCX·XLSX·PPTX 글자 추출 | 미착수 | 이번 허용 목록 밖(표준 라이브러리만으로는 범위가 커진다) |
| 다중 사용자·세션 분리 | 미착수 | 서버는 단일 토큰(`HARU_TOKEN`) 하나만 지원한다 |
| PWA 실제 설치·오프라인 동작 검증 | 미검증 | 이 환경에 브라우저가 없다(응답 내용만 테스트) |
| 테마 화면 적용 | 미착수 | 서버는 값을 저장·조회만 한다(`app/**` 수정 금지) |
| 대화 내보내기 형식(markdown·txt) | 미착수 | `format=json`만 지원 |
