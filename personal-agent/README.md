# 하루 — 개인 AI 에이전트 v0.1

폰 홈 화면에 설치해서 쓰는 개인 에이전트의 **첫 골격**입니다.
두뇌는 기본적으로 **내 컴퓨터에서 도는 로컬 모델(Ollama)** 이고, API 키가 없어도 대화가 됩니다.
무료 API(Gemini/Groq/OpenRouter)는 로컬이 없을 때 쓰는 대체 경로입니다.

- 구성: 웹 화면(순수 HTML/CSS/JS) + 로컬 Python 서버 + Capacitor 안드로이드 래핑 + GitHub Actions APK 빌드
- 앱 이름 `하루`, 패키지 `com.kangbyeonghwi.haru` — 둘 다 바꿔도 되는 임시 이름입니다([이름 바꾸기](#이름-바꾸기))
- v0.1이 하는 일: 화면 4개, 대화 저장, 기억 메모, 로컬·무료 모델 호출, 오프라인 데모
- v0.1이 하지 않는 일: 결제·예약·메시지 발송 같은 외부 행동, 자율 실행

## 두뇌 구성

| 소스 | 키 | 설명 |
| --- | --- | --- |
| **로컬 (Ollama)** | 필요 없음 | 내 PC/맥에서 모델이 돌고, 서버가 `127.0.0.1:11434`로 부릅니다. 기본값 |
| 무료 API | 필요 | Gemini / Groq / OpenRouter 무료 티어. 로컬이 없을 때 |
| 오프라인 데모 | 필요 없음 | 서버에도 닿지 않을 때 준비된 응답 |

`자동`은 **로컬이 살아 있고 모델이 하나라도 있으면 로컬 → 무료 API 키 → 오프라인 데모** 순서로 고릅니다.
지금 무엇이 답하는지는 홈 화면의 `지금 두뇌:` 한 줄에 표시됩니다.

## API 키 없이 로컬에서 돌리는 법

1. **Ollama 설치** — <https://ollama.com/download> 에서 맥/윈도우용을 받아 실행합니다.
2. **모델 받기** — 터미널에서:
   ```bash
   ollama pull qwen2.5:7b-instruct
   ollama list                      # 받아진 모델 확인
   ```
3. **서버 실행** — 이 폴더에서:
   ```bash
   python3 server/app.py
   ```
   `model: 로컬(ollama) 1개 모델` 이라고 나오면 연결된 것입니다.
4. **앱에서 선택** — `http://127.0.0.1:8000/` 를 열고 **설정 → 모델 소스: 로컬 (Ollama)** → 모델명 `qwen2.5:7b-instruct` → **연결 확인**.
   홈에 `지금 두뇌: 로컬 qwen2.5:7b-instruct` 가 뜨면 끝입니다.

기본값은 `OLLAMA_HOST=http://127.0.0.1:11434`, `OLLAMA_MODEL=qwen2.5:7b-instruct` 입니다. Ollama를 다른 포트나 다른 PC에 띄웠으면 `OLLAMA_HOST`로 바꿔 주세요.

### 맥 메모리별로 어느 크기가 현실적인가

**아래 수치는 이 환경에서 측정하지 못했습니다. 전부 `미확인`입니다.** 실제로는 `ollama run <모델>`로 직접 확인하는 게 빠릅니다.

| 맥 메모리 | 현실적인 후보 | 참고 |
| --- | --- | --- |
| 8GB | `qwen2.5:3b-instruct` | 7B는 다른 앱을 닫아야 할 수 있음 — 미확인 |
| 16GB | `qwen2.5:7b-instruct` (기본값) | 무난한 출발점 — 미확인 |
| 32GB | `qwen2.5:14b-instruct`, 32B는 가능하지만 느릴 것 | 품질↑ 속도↓ — 미확인 |

- 모델 파일 크기는 대략 3B 2GB / 7B 5GB / 14B 9GB 선으로 알려져 있으나 **미확인**입니다. 디스크 여유를 확인하세요.
- 응답 속도(토큰/초)도 **미확인**. 7B 기준 첫 답이 몇 초 걸리는지 직접 재 보는 게 정확합니다.
- 폰에서 모델을 직접 돌리는 것은 v0.1 범위가 아닙니다. 폰은 화면이고, 모델은 PC/맥에서 돕니다.

## 구조

```
personal-agent/
├── app/                     # 프론트엔드 (빌드 도구 없음, ES modules)
│   ├── index.html           # 화면 4개: 홈 / 대화 / 하는 일 / 설정
│   ├── styles.css           # 모바일 세로 기준, 다크 모드 포함
│   └── js/
│       ├── main.js          # 렌더링·이벤트·화면 전환·두뇌 표시
│       ├── store.js         # localStorage 상태 (대화·할 일·기억·설정)
│       ├── api.js           # /api/health, /api/chat 클라이언트 + 모델 목록
│       └── agent.js         # 오프라인 데모 응답, 홈 상태 문구
├── server/
│   ├── app.py               # 표준 라이브러리 HTTP 서버 (정적 서빙 + API)
│   ├── providers.py         # Ollama(기본) + Gemini/Groq/OpenRouter(무료)
│   ├── schema.sql           # SQLite 스키마 (conversations, messages, memories)
│   └── data/                # app.db 생성 위치 (git 제외)
├── tests/
│   ├── smoke_test.py        # 서버·API·DB·로컬 모델·/v1 경로 점검 (295개)
│   ├── e2e_demo.py          # 실제 서버 + 가짜 Ollama로 대화·기억·승인·/v1 확인 (64개)
│   └── verify_frontend.py   # id/import/CSS 참조 + JS 문법 점검 (31개)
├── capacitor.config.json
├── package.json
├── .env.example
└── .github/workflows/android-apk.yml
```

## 로컬에서 보기

서버가 정적 파일까지 같이 서빙합니다. `index.html`을 파일로 직접 열면 ES 모듈이 막히니 서버로 열어 주세요.

```bash
python3 server/app.py
# 브라우저에서 http://127.0.0.1:8000/
```

로컬 모델도, API 키도 없으면 대화 화면에 **오프라인 데모** 배지가 뜨고 준비된 응답만 나옵니다. 화면·저장·탭 이동은 그대로 동작합니다.

자체 점검:

```bash
python3 tests/smoke_test.py      # 295개 확인
python3 tests/e2e_demo.py        # 64개 확인 (실제 서버 + 가짜 Ollama)
python3 tests/verify_frontend.py # 31개 확인
```

## 무료 API를 대체 경로로 쓰기

`.env.example`을 참고해 키 하나만 있으면 됩니다.

```bash
export GEMINI_API_KEY=...        # 또는 GROQ_API_KEY, OPENROUTER_API_KEY
python3 server/app.py
```

- 서버가 키를 읽어 대신 호출합니다. 키는 앱(폰)에 들어가지 않습니다.
- **OpenAI·Anthropic 호출 경로는 아예 없습니다.** `provider: "openai"`가 와도 400으로 거절합니다.
- OpenRouter는 모델 이름이 `:free`로 끝나야만 호출합니다.
- API 모델 목록은 `server/providers.py`의 `FREE_MODELS`가 유일한 기준이고, 앱 설정 목록도 같은 이름을 씁니다. 목록 밖 모델은 400입니다.
- 로컬(Ollama) 모델은 이 목록과 무관하게 `ollama list`에 있는 이름을 그대로 씁니다.

| 환경변수 | 설명 |
| --- | --- |
| `OLLAMA_HOST` | 로컬 모델 주소. 기본 `http://127.0.0.1:11434` |
| `OLLAMA_MODEL` | 로컬 기본 모델. 기본 `qwen2.5:7b-instruct` |
| `GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY` | 무료 API 키(선택). 있는 것 중 앞선 순서로 사용 |
| `GEMINI_MODEL` / `GROQ_MODEL` / `OPENROUTER_MODEL` | 선택. 무료 목록 안에서만 기본 모델 덮어쓰기 |
| `HARU_HOST` (예전 `HOST`) | 기본 `127.0.0.1`. 폰에서 붙을 때는 `0.0.0.0` — 이때 `HARU_TOKEN` 필수 |
| `HARU_PORT` (예전 `PORT`) | 기본 `8000` |
| `HARU_TOKEN` | 있으면 모든 `/api/*`에 `Authorization: Bearer <토큰>`(또는 `X-Haru-Token`) 필요 |
| `HARU_ORIGINS` | 추가 CORS 허용 오리진(쉼표 구분). 기본은 Capacitor 오리진 + 동일 출처만. `/v1`도 같음 |
| `HARU_PROVIDER` | `/v1`의 `model: "haru"`일 때 쓸 제공자(기본 비움 = auto, 로컬 우선) |
| `HARU_ALLOW_EXTERNAL` | `1`이면 무료 외부 API 후보에 포함(기본 꺼짐 — 로컬만) |
| `HARU_ENABLE_RESEARCH` | `1`이면 연구용 자체 학습 모델(`openai_compatible`)을 직접 골라 쓸 수 있음 |
| `HARU_RESEARCH_URL` / `HARU_RESEARCH_MODEL` | 연구용 서버 주소·모델 id. 기본 `http://127.0.0.1:8766` / `haru-tiny-ab-v02` |
| `HARU_DB` | 기본 `server/data/app.db` |

## 폰에서 APK 얻기 — 3단계

이 환경에는 Android SDK가 없어서 APK를 여기서 굽지 못합니다. GitHub Actions가 대신 굽습니다.

1. **저장소에 올리기** — GitHub에서 빈 저장소(Private 권장)를 만들고 이 폴더를 그대로 푸시합니다.
   ```bash
   cd personal-agent
   git init && git add . && git commit -m "v0.1 skeleton"
   git branch -M main
   git remote add origin https://github.com/<계정>/<저장소>.git
   git push -u origin main
   ```
2. **워크플로 실행** — 저장소 → **Actions** 탭 → 왼쪽 **Android APK** → **Run workflow** → 브랜치 `main` → 실행. (푸시할 때도 자동으로 한 번 돕니다.)
3. **APK 내려받아 설치** — 실행이 초록불이 되면 그 실행 화면 아래 **Artifacts**에서 `haru-debug-apk`를 받고, 압축을 풀어 `app-debug.apk`를 폰으로 옮겨 설치합니다. 처음엔 "알 수 없는 앱 설치"를 허용해야 합니다.

빌드는 debug 서명이라 개인 설치용입니다. 스토어 배포용이 아닙니다.

### 앱에서 서버에 붙이기

APK 안의 화면은 폰 안에서 돌고, 모델 호출은 PC/맥의 서버가 합니다. 같은 와이파이에서:

1. `HARU_HOST=0.0.0.0 HARU_TOKEN=<아무 긴 문자열> python3 server/app.py`
   (외부 인터페이스에 열 때는 토큰이 필수입니다. 토큰 없이 `HARU_HOST=0.0.0.0`으로 띄우면 서버가 기동을 거부합니다.)
2. PC의 LAN 주소 확인: `ipconfig getifaddr en0` (맥) / `ipconfig` (윈도우)
3. 앱 → **설정 → 서버 주소**에 `http://192.168.0.10:8000`, **토큰**에 위 `HARU_TOKEN` 값 → **연결 확인** → "연결됨" 확인

`capacitor.config.json`에 `cleartext: true`, `allowMixedContent: true`가 켜져 있어서 평문 HTTP LAN 서버에 붙습니다. 서버를 HTTPS로 올리면 이 두 옵션은 꺼 두세요.

### 빌드가 실패하면

- Gradle/JDK 단계에서 실패하면: Capacitor 6 템플릿의 Gradle 래퍼가 JDK 21보다 낮은 버전이라, 워크플로의 "Gradle 버전 맞추기" 단계가 래퍼를 8.7로 올립니다. 그래도 실패하면 `java-version: '17'`로 바꾸고 그 단계를 지우면 가장 안전한 조합(JDK 17 + 템플릿 Gradle)이 됩니다.
- `npm ci` 대신 `npm install`을 씁니다. 아직 `package-lock.json`이 없기 때문입니다. 한 번 로컬에서 `npm install`을 돌려 락파일을 커밋하면 `npm ci`로 바꾸는 게 좋습니다.
- 첫 실행은 Gradle·SDK 내려받느라 10분 안팎 걸립니다(캐시가 없을 때).

## API

전체 계약(요청·응답 예시, 오류 코드)은 **`docs/API.md`**에 있습니다.

| 경로 | 설명 |
| --- | --- |
| `GET /api/health` | 상태, 제공자별 가능 여부, 보안 정책, DB 요약 |
| `GET /api/memories` · `POST /api/memories` · `DELETE /api/memories/{id}` | 기억 목록·추가·삭제(`consent=1`만 프롬프트 주입) |
| `POST /api/chat` | `{message, history[], memory[], provider, model, conversationId}` → `{conversationId, reply, provider, model, usage}` |
| `GET /api/conversations/{id}/messages` | 그 대화의 메시지(다른 대화와 분리) |
| `GET /api/jobs` · `POST /api/jobs` · `GET /api/jobs/{id}` · `POST /api/jobs/{id}/approve` · `POST /api/jobs/{id}/run` · `POST /api/jobs/{id}/state` | 작업 큐(같은 `requestId`는 한 번만, 상태 `pending_approval` → `running` → `done`/`failed`, 승인은 `actionHash`로 결속) |
| `GET /v1/models` · `POST /v1/chat/completions` | **OpenAI 호환** — Open WebUI 같은 화면이 붙는 입구(비스트림 + SSE 스트리밍, 인격·기억·이력은 서버가 조립) |
| `GET /` | 앱 화면 (그 외 경로는 `app/` 정적 파일) |

- `/api/*`에 토큰이 걸려 있으면 `Authorization: Bearer <토큰>` 또는 `X-Haru-Token: <토큰>`이 필요합니다(없으면 401).
- `/api/chat` 응답에는 항상 `conversationId`가 들어갑니다(클라이언트가 안 보내면 서버가 생성).
- 단수 `/api/memory`는 예전 클라이언트용 하위호환 별칭입니다.
- `/v1/*`는 OpenAI 호환입니다(인증 규칙은 `/api`와 같고 오류는 `{"error": {...}}` 모양).
  Open WebUI 연결 방법과 `/v1` 계약은 `docs/OPEN-WEBUI.md`·`docs/API.md` §7에 있습니다.
  화면은 Open WebUI가 맡고, 인격·기억·승인은 이 서버가 그대로 쥡니다.

`/api/health`의 `providers` 예시 — 키 값은 절대 나가지 않고 존재 여부만 나갑니다.

```json
{
  "gemini": false,
  "groq": false,
  "openrouter": false,
  "ollama": { "reachable": true, "models": ["qwen2.5:7b-instruct"] },
  "openai_compatible": { "enabled": false, "url": "http://127.0.0.1:8766",
                         "model": "haru-tiny-ab-v02", "autoEligible": false }
}
```

- 요청 본문 1MB, 메시지 4000자, 이전 대화 20개까지.
- 로컬 호출은 `POST {OLLAMA_HOST}/api/chat`에 `stream: false`로 보냅니다. 모델이 없으면 503과 `ollama pull` 안내를 돌려주고, 서버와 앱은 그대로 살아 있습니다.
- CORS는 전체 허용이 아니라 허용목록입니다: `HARU_ORIGINS` + Capacitor 오리진(`capacitor://localhost`, `http://localhost`) + 동일 출처만. 목록 밖 오리진에는 CORS 헤더를 붙이지 않습니다.
- 접근 로그는 `메서드 경로 상태 바이트 시간`만 남기고 본문·헤더는 남기지 않습니다. 키는 로그·파일·응답 어디에도 쓰지 않습니다.

## 이 환경에서 검증한 것 / 못 한 것

| 항목 | 결과 |
| --- | --- |
| `schema.sql` 실행 → 5개 테이블(persona·대화·메시지·기억·jobs) 생성, 메시지·기억 저장, 예전 DB 마이그레이션 | **확인** (`tests/smoke_test.py`) |
| 서버 기동, `GET /api/health` 200 JSON (providers 5종) | **확인** |
| 정적 파일 5개 200, 없는 파일 404, `..` 경로 차단 | **확인** |
| `POST /api/chat`: 키 없음 503, 형식 오류 400, 유료 제공자 400, 정상 200 + DB 2건 저장 | **확인** (API 모델 호출만 가짜로 바꿔 끼움) |
| **Ollama 꺼짐 → `/api/chat` 503 + 안내, 이후에도 서버 정상** | **확인** |
| **가짜 Ollama 서버로 `/api/tags`·`/api/chat` 왕복, 자동 선택이 로컬을 먼저 고름, 없는 모델 503** | **확인** (진짜 HTTP 왕복, 실제 Ollama 아님) |
| 토큰 없이 외부 바인딩 기동 거부, 토큰 없음 401 / 맞음 200, 허용목록 밖 오리진 CORS 헤더 없음 | **확인** |
| 기억 주입(승인된 것만, `<memory>` 구획), `conversationId` 생성·이어붙이기·대화 분리, jobs 멱등·전이·재시작 유지 | **확인** |
| DB 오류 → 5xx(200으로 감싸지 않음) | **확인** (DB 예외를 주입해 검사) |
| 연구용 로컬 모델(`openai_compatible`) 200/400 전달/503·폴백 없음/자동 후보 제외 | **확인** (가짜 serve.py로 API 형태만) · 실제 추론은 **미검증**(이 환경에 torch 없음) |
| **`/v1/models`·`/v1/chat/completions`**(비스트림 형식·DB 이력 저장·이력 이어짐·방 분리·승인 기억만·미승인 제외·503·401·SSE `[DONE]`·모델 출력이 실행을 못 염) | **확인** (실제 HTTP + 가짜 Ollama) |
| 실제 Open WebUI가 `haru`를 받아 대화하는지, 실제 Ollama 추론 | **미검증** — 이 환경에 Open WebUI·Ollama 없음(사용자 맥에서만 가능) |
| 프론트 참조: id 34개, import 3개, CSS 클래스, JS 문법(esprima 파서), 앱↔서버 모델 목록 일치 | **확인** (`tests/verify_frontend.py`, 25개) |
| GitHub Actions YAML 문법 | **확인** (PyYAML 파싱) · 동작은 미검증 |
| 브라우저/WebView에서 JS 실제 실행·화면 렌더 | **미검증** — 이 환경에 브라우저 없음 |
| 실제 Ollama 설치·모델 추론(`qwen2.5`) | **미검증** — 이 환경에 Ollama 없음 |
| `npx cap add android && cap sync`, Gradle APK 빌드 | **미검증** — Android SDK·JDK 없음 |
| Gemini / Groq / OpenRouter 실제 호출 | **미검증** — 키 없음 |
| 폰 설치·실행 | **미검증** |

## 다음 버전 계획

| 버전 | 목표 |
| --- | --- |
| v0.2 | 로컬 모델 응답 스트리밍, 대화 서버 동기화(기기 바꿔도 이어짐), 모델 자동 감지 |
| v0.3 | 읽기 전용 도구 — 날씨, 캘린더, 메일 요약 (조회만) |
| v0.4 | 로컬 알림·리마인더, 아침 브리핑 |
| v0.5 | 승인 큐 실제화 — 승인 전엔 아무것도 실행하지 않고, 실행 기록 남김 |
| v0.6 | 자율 행동 — 정해 둔 범위·예산 안에서 스스로 실행 |
| v1.0 | 온보딩, 백업·복원, 안정화, 배포 방식 결정 |

## 이름 바꾸기

- 화면 이름: `app/index.html`의 `<title>`과 `.brand-name`
- 앱 이름·패키지: `capacitor.config.json`의 `appName`, `appId`
- npm 이름: `package.json`의 `name`
- 저장 키: `app/js/store.js`의 `KEY` (바꾸면 기존 저장 데이터와 끊깁니다)

## 알아 둘 것

- 대화·기억은 폰의 `localStorage`에, 그리고 서버를 거친 대화는 `server/data/app.db`에도 남습니다. 개인 메모를 넣기 전에 어디에 남는지 알고 쓰는 게 좋습니다.
- 로컬 모델은 내 PC에서 돌기 때문에 대화 내용이 외부 API로 나가지 않습니다. 반대로 무료 API를 고르면 그 제공자에게 대화가 전송됩니다.
- 이 폴더는 로컬 파일입니다. 저장소 생성과 푸시는 직접 하셔야 합니다.
