# 하루(HARU) 로컬 API — 계약 문서

- 기준: 2026-12-05, 서버 `server/app.py` (v0.1.1)
- 전송: JSON(UTF-8). 모든 응답은 `Cache-Control: no-store`.
- 서버 DB가 유일한 원본이고, 클라이언트(localStorage)는 캐시다.
- 이 문서에 없는 경로는 404 `{"error": "없는 API 경로입니다."}`.

## 1. 인증

| 상황 | 규칙 |
|---|---|
| `HARU_HOST`가 `127.0.0.1`(기본) | 토큰 없이 동작. `HARU_TOKEN`을 넣으면 아래 규칙이 적용된다. |
| `HARU_HOST`가 `0.0.0.0` 등 외부 인터페이스 | `HARU_TOKEN`이 **필수**. 없으면 기동을 거부하고 종료코드 2로 끝난다(경고 출력). |

토큰이 설정돼 있으면 **모든 `/api/*` 요청**에 다음 중 하나가 필요하다.

```
Authorization: Bearer <token>
X-Haru-Token: <token>
```

- 없거나 틀리면 `401` + `{"error": "인증이 필요해요. ..."}` (한국어), `WWW-Authenticate: Bearer realm="haru"`.
- 정적 파일(`/`, `/js/*` 등)은 토큰 없이 제공한다(앱 껍데기).
- `OPTIONS`(프리플라이트)는 토큰 없이 204로 응답한다(브라우저가 Authorization을 못 붙이기 때문).
- 토큰은 로그에 남기지 않는다.

## 2. CORS

- 전체 허용(`*`) 없음. 다음만 허용한다.
  - `HARU_ORIGINS`(쉼표 구분, 끝 슬래시 무시)
  - 기본값 `capacitor://localhost`, `http://localhost` (Capacitor 앱 WebView)
  - 요청 자신의 출처(동일 출처: Origin의 host가 요청 Host와 같을 때)
- 허용된 오리진에만 `Access-Control-Allow-Origin: <그 오리진>`, `Vary: Origin`,
  `Access-Control-Allow-Headers: authorization, content-type, accept, x-haru-token`을 붙인다.
- 목록 밖 오리진에는 CORS 헤더를 **붙이지 않는다.** 그 오리진의 `/api/*` 프리플라이트는 `403`.

## 3. 엔드포인트

### `GET /api/health`

```json
{
  "ok": true, "app": "haru", "version": "0.1.1",
  "time": "2026-12-05T08:02:35+00:00",
  "providers": {
    "gemini": false, "groq": false, "openrouter": false,
    "ollama": {"reachable": false, "models": []},
    "openai_compatible": {"enabled": false, "url": "http://127.0.0.1:8766",
                          "model": "haru-tiny-ab-v02", "autoEligible": false}
  },
  "policy": {"externalAllowed": false, "researchEnabled": false,
             "tokenRequired": false, "origins": ["capacitor://localhost", "http://localhost"]},
  "db": {"ok": true, "messages": 0, "memories": 0, "jobs": 0, "path": ".../app.db"}
}
```

DB를 읽지 못하면 `500` + `{"error": "..."}` (성공으로 넘기지 않는다).

### 기억

| 메서드·경로 | 설명 |
|---|---|
| `GET /api/memories?limit=50&consent=1` | 기억 목록(최신순). `consent=1`이면 승인된 것만. |
| `POST /api/memories` | `{"text": "...", "source": "user"\|"model"}` |
| `DELETE /api/memories/{id}` | 삭제. 없으면 404. |
| `GET·POST /api/memory` | 예전 클라이언트용 하위호환 별칭(같은 동작). |

- `POST` 응답: `{"ok": true, "memory": {"id": 1, "body": "...", "scope": "user", "source": "user", "consent": 1, "created_at": "...", "updated_at": "..."}}`
- `text`는 300자에서 잘린다. 공백 정리 후 빈 값이면 400.
- **승인 규칙**: `source: "user"`는 `consent: 1`(바로 주입), `source: "model"`은 `consent: 0`(저장만, 주입 안 함).
  요청에 `"consent": true`를 명시하면 모델 제안 기억도 승인 상태로 저장된다.
- 프롬프트에는 `consent = 1`인 기억만 들어간다. 건수 20건·각 300자 상한.

### 대화

#### `POST /api/chat`

요청:

```json
{
  "message": "안녕",
  "conversationId": "(선택)",
  "history": [{"role": "user", "content": "..."}],
  "memory": ["사용자가 방금 넣은 기억"],
  "provider": "", "model": ""
}
```

- `message` 필수(최대 4000자).
- `conversationId`를 안 보내면 서버가 `conv_<16hex>`를 만들어 응답에 돌려준다.
- `history`를 안 보내면 서버가 그 `conversationId`의 최근 메시지 20건을 DB에서 읽어 쓴다.
- `memory`는 사용자가 직접 넣은 기억으로 보고 승인된 것으로 취급한다.
- `provider`: `""`(자동=로컬), `ollama`, `openai_compatible`(명시적 로컬 연구용). 외부 제공자 지정은 거부한다.

응답 `200`:

```json
{
  "ok": true,
  "conversationId": "conv_3f9c...",
  "conversationIdGenerated": true,
  "reply": "...",
  "provider": "ollama",
  "model": "qwen2.5:7b-instruct",
  "usage": {"input": 5, "output": 3},
  "memoryUsed": 2,
  "persona": {"id": "default", "version": 1}
}
```

- `provider`/`model`은 **실제로 호출한 제공자**다(화면의 "지금 두뇌" 표시용).
- 대화 저장이 실패하면 `500`(응답만 보내고 저장을 삼키지 않는다).

`context` 조립은 `server/context.py`의 `build_context()` 한 곳에서만 한다:
`persona + 최근 대화 + 승인된 기억`. 제공자별 요청 본문은 `providers.build_payload()`가
그 context를 옮기기만 하므로, 모델을 바꿔도 대화 내용·프롬프트는 같다.

#### `GET /api/conversations/{id}/messages?limit=200`

```json
{
  "ok": true, "conversationId": "conv-iso-a", "exists": true,
  "conversation": {"id": "conv-iso-a", "title": "A 대화", "created_at": "...", "updated_at": "..."},
  "messages": [
    {"id": 12, "role": "user", "content": "A 대화", "provider": null, "model": null, "created_at": "..."},
    {"id": 13, "role": "assistant", "content": "...", "provider": "ollama", "model": "qwen2.5:7b-instruct", "created_at": "..."}
  ]
}
```

- 그 `conversationId`의 메시지만 돌려준다(다른 대화와 섞이지 않는다).
- 아직 없는 대화는 `200` + `exists: false`, `messages: []`.

### 작업 큐(jobs)

| 메서드·경로 | 설명 |
|---|---|
| `GET /api/jobs?state=&conversationId=&limit=50` | 목록(최신순). 비어 있으면 빈 배열. 서버가 더미를 만들지 않는다. |
| `POST /api/jobs` | 생성(아래 본문) |
| `GET /api/jobs/{id}` | 단건. 없으면 404. |
| `POST /api/jobs/{id}/state` | `{"state": "running", "error": "..."}` |

`POST /api/jobs` 본문(1안, 클라이언트 정본):

```json
{"requestId": "req-1", "conversationId": "conv-1", "message": "아침 브리핑 정리"}
```

- `requestId`가 같으면 **새로 만들지 않고** 기존 작업을 돌려준다(멱등). 첫 생성 `201` + `created: true`, 재전송 `200` + `created: false`.
- `title`만 보내는 예전 형식도 받는다(`{"title": "..."}`). `message`와 `title`이 모두 없으면 400.
- 응답은 `{"ok": true, "created": true, "job": {...}, "id": 1, "state": "queued"}` — 화면이 바로 쓰도록 `id`·`state`를 위에도 둔다.

작업 객체:

```json
{
  "id": 1, "requestId": "req-1", "conversationId": "conv-1",
  "title": "아침 브리핑 정리", "state": "queued",
  "payload": {"message": "아침 브리핑 정리", "requestId": "req-1", "conversationId": "conv-1"},
  "error": null,
  "created_at": "2026-12-05T08:02:35.120+00:00",
  "updated_at": "2026-12-05T08:02:35.120+00:00"
}
```

상태 전이(그 외는 `409`):

```
queued ──▶ running ──▶ done
   │           │
   └──────────▶└──────▶ failed
```

- `done`/`failed`는 끝난 상태라 더 바꿀 수 없다. 같은 상태로 바꾸는 것도 `409`.
- 목록 밖 `state` 문자열은 `400`.
- `failed`로 바꿀 때 `error`를 같이 보내면 저장한다(500자).
- 작업은 파일 DB(SQLite)에 있으므로 서버를 다시 켜도 남는다.
- 화면 상태 매핑 제안: 클라이언트 `waiting` ↔ 서버 `queued`, `running` ↔ `running`, `done` ↔ `done`
  (`failed`는 화면에 새 상태로 추가 필요).

### 작업 큐 상태 저장 위치

`server/schema.sql`의 `jobs` 테이블. 예전 DB에는 `migrate()`가 `request_id`·`conversation_id`·`error`
컬럼과 `request_id` 유니크 인덱스를 붙인다(시작할 때 자동, 여러 번 실행해도 안전).

## 4. 제공자 정책

| 제공자 | 조건 | 비고 |
|---|---|---|
| `ollama`(로컬) | 기본. 자동 선택의 첫 후보 | 키 불필요 |
| `gemini`/`groq`/`openrouter` | 런타임에서 차단 | 예전 환경변수와 키가 있어도 선택·자동 폴백 불가 (`403`) |
| `openai_compatible`(연구용) | `HARU_ENABLE_RESEARCH=1` + 명시 선택 | **자동 후보에 절대 없음** |

유료 제공자(OpenAI·Anthropic·Azure)는 호출 경로 자체가 없다(400).

## 5. 연구용 로컬 모델(openai_compatible) 붙이는 법

`vendor/research-adapter/`의 자체 학습 모델(v0.2)을 OpenAI 호환 서버로 띄워 붙인다.

```bash
cd vendor/research-adapter
python serve.py --checkpoint continued.pt          # 127.0.0.1:8766, 루프백 전용
# 다른 터미널
HARU_ENABLE_RESEARCH=1 python3 server/app.py       # 그리고 앱 설정에서 이 모델을 직접 선택
```

| 환경변수 | 기본값 | 설명 |
|---|---|---|
| `HARU_ENABLE_RESEARCH` | (꺼짐) | `1`이어야 이 제공자를 쓸 수 있다 |
| `HARU_RESEARCH_URL` | `http://127.0.0.1:8766` | serve.py 주소 |
| `HARU_RESEARCH_MODEL` | `haru-tiny-ab-v02` | 체크포인트의 모델 id |

호출 형태: `POST {base}/v1/chat/completions`에
`{"model": "...", "messages": [{"role": "user", "content": "<사용자 메시지>"}], "stream": false, "temperature": 0, "max_tokens": 4}`.
응답은 `choices[0].message.content`.

**제약(중요)**
- 이 모델은 `큰 수 선택: A=n, B=m` / `작은 수 선택` / `짝수 선택` 형식만 처리한다.
  일반 대화·페르소나·기억·도구·스트리밍은 지원하지 않고, 지원 밖 요청은 `400`이다.
  그래서 이 제공자에는 system 프롬프트·대화 이력·기억을 보내지 않는다(보내면 serve.py가 400으로 거절).
- 응답의 `provider`는 `openai_compatible`, `model`은 `haru-tiny-ab-v02`로 실제 사용처를 그대로 표기한다.
- serve.py가 꺼져 있으면 `503` + "연구용 로컬 모델이 꺼져 있습니다. `python serve.py --checkpoint continued.pt`로 켜 주세요" —
  **다른 제공자로 폴백하지 않는다.**
- 운영 두뇌로 자동 전환하지 않는다. 실제 대화는 계속 Ollama를 쓴다.
- `continue.pt` 추론에는 PyTorch가 필요하다(이 작업 환경에는 torch가 없어 실제 추론은 실행하지 못했다. 가짜 서버로 API 형태만 검증).

## 6. 환경변수 요약

| 이름 | 기본 | 설명 |
|---|---|---|
| `HARU_HOST` (예전 `HOST`) | `127.0.0.1` | 바인딩 주소 |
| `HARU_PORT` (예전 `PORT`) | `8000` | 포트 |
| `HARU_TOKEN` | 없음 | 있으면 모든 `/api/*` 인증. 외부 바인딩 시 필수 |
| `HARU_ORIGINS` | 없음 | 추가 CORS 허용 오리진(쉼표 구분) |
| `HARU_ALLOW_EXTERNAL` | 무시 | 과거 호환 변수이며 런타임 외부 호출을 켤 수 없음 |
| `HARU_ENABLE_RESEARCH` | 꺼짐 | `1`이면 연구용 로컬 모델 허용 |
| `HARU_DB` | `server/data/app.db` | SQLite 파일 경로 |
| `OLLAMA_HOST` / `OLLAMA_MODEL` | `http://127.0.0.1:11434` / `qwen2.5:7b-instruct` | 로컬 모델 |

## 7. 클라이언트(닷)에게 필요한 변경

1. `app/js/api.js`의 `chatComplete`가 응답의 `conversationId`를 받아 `store`의 `conversationId`에 저장하고, 다음 요청에 실어 보낼 것(지금은 로컬에서 만든 id를 보내지 않는다).
2. 토큰 모드일 때 모든 fetch에 `X-Haru-Token`(설정 화면에서 입력) 헤더를 붙일 것.
3. "하는 일" 탭을 `GET /api/jobs`로 읽고, 상태 변경은 `POST /api/jobs/{id}/state`로. 화면의 `waiting`은 서버의 `queued`에 대응.
4. 기억 화면을 `/api/memories`(복수형)로 바꾸고 삭제는 `DELETE /api/memories/{id}`. 모델 제안 기억은 `consent: 0`으로 내려오니 "승인" UI가 필요.
5. 앱의 `MODEL_CHOICES`에 연구용 모델을 넣을 경우 `provider: 'openai_compatible'`, `model: 'haru-tiny-ab-v02'`로 하고 "연구용 · 일반 대화 불가" 라벨을 붙일 것.

## 8. 제안된 내부 일정 승인 API (별도 검토 브랜치)

이 기능은 현재 정식 `personal-agent-v1`에 합쳐지지 않았다. 모델의 JSON을
HTTP로 직접 승인 대기에 넣는 엔드포인트는 없다. 검증된 로컬 워커만
`approvals.stage_action()`을 호출하며, 필요한 근거와 보정 정보가 없으면 중단한다.

| 경로 | 조건과 반환 |
|---|---|
| `GET /api/jobs/{id}` | 승인 대기일 때 `state: pending_approval`, `summary`, `actionHash` 반환. 토큰·원문 인자는 반환하지 않음. |
| `POST /api/jobs/{id}/approve` | `HARU_TOKEN` 인증 필수, `{"expectedActionHash":"64자리 hex"}`. 5분 유효 일회용 `approvalToken`을 이 응답에서만 반환. |
| `POST /api/jobs/{id}/run` | `{"approvalToken":"..."}`. 동일 인증 사용자·작업·인자 해시·유효기간 확인 후 **HARU 내부 SQLite 일정**만 처리. 재사용·동시 실행 거부. |
| `GET /api/schedules` | HARU 내부 일정만 반환하며 `scope: haru_local_only` 명시. 휴대전화/Google 캘린더와 동기화하지 않음. |

내부 작업은 일정 등록/취소 두 가지뿐이다. 외부 발송·브라우저·셸은 승인
후에도 이 API에서 실행할 수 없다. `/api/jobs/{id}/state`는 승인 대기
작업을 `running`으로 바꿀 수 없다. 변경된 본문으로 같은 `requestId`를
다시 보내면 409이며, 정확히 같은 요청만 기존 작업을 돌려준다.
