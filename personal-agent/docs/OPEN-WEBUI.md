# 하루 × Open WebUI — 절충안 설계

2026-12-05 결정: **화면은 오픈소스(Open WebUI), 기억·인격·승인은 우리 것.**

## 왜 이 조합인가

Open WebUI는 이미 있는 것을 그대로 쓴다: 채팅 UI, 대화 목록, 음성 입력, 지식(RAG), PWA 설치(폰 홈 화면),
모델 전환, 응답 스트리밍. 우리가 직접 만들면 며칠 걸리는 것들이다.

반대로 남의 앱에는 없는 것이 우리에게는 있다. 그래서 그 셋만 우리가 쥔다:

| 층 | 누가 | 내용 |
|---|---|---|
| 화면 | Open WebUI | 채팅·목록·설정·PWA |
| 대화 규격 | 하루 서버 (`/v1/chat/completions`) | OpenAI 호환이라 Open WebUI가 그냥 붙는다 |
| 기억 | 하루 서버 | 승인(consent=1)된 기억만 프롬프트에 들어간다 |
| 인격 | 하루 서버 | persona 버전. 모델을 바꿔도 같은 하루 |
| 실행 | 하루 서버 | 모델은 일감만 만들고, 실행은 사용자 승인(1회용 토큰) |

핵심 문장: **모델을 갈아끼워도 기억과 인격은 모델 밖에 있다.** 이건 어느 오픈소스도 대신 해주지 않는다.

## 붙는 방식

```
폰(Open WebUI, PWA)  ──HTTP──▶  맥의 Open WebUI(3000)  ──▶  하루 서버(8000)  ──▶  Ollama(11434)
                                        │                        │
                                   대화 목록·음성            persona·memories·jobs
```

Open WebUI의 `Settings > Connections > Manage OpenAI API Connections`에
`http://host.docker.internal:8000/v1` (맥에서 직접 띄운 경우 `http://127.0.0.1:8000/v1`)과
`HARU_TOKEN`을 넣으면, 모델 목록에 `haru`가 뜬다.

## 서버가 제공할 것 (OpenAI 호환 최소 집합)

- `GET /v1/models` → `{"data":[{"id":"haru", ...}]}` (모델 id는 `haru` 하나)
- `POST /v1/chat/completions`
  - `messages`는 이력으로만 받는다. 실제 프롬프트 조립은 `context.build_context()` 한 곳에서만: 인격 + 승인 기억 + 이력.
  - `model`이 `haru`면 서버 기본 제공자(`HARU_PROVIDER`/auto). 올라와 있는 로컬 모델 이름이면 그 모델로 바꿔 쓸 수 있다
    (그래도 인격·기억은 그대로라 같은 하루). 외부 API로 자동 폴백하지는 않는다.
  - 응답은 `choices[0].message.content` 형식. `stream: true`면 SSE(`delta.content` 조각 → `data: [DONE]`).
    ollama는 토큰이 생기는 대로 흘린다.
  - `X-Haru-Conversation` 헤더(또는 `user` 필드)가 있으면 그 방으로 이력 저장. 없으면 첫 발화 해시로 방을 정해
    같은 대화가 이어진다.
  - 모델이 실행을 제안하면(예: JSON `{"action": "run_job"}`) **대화로만 남기고 실행하지 않는다.**
    이 엔드포인트는 job을 만들지도 않는다.
    실행은 `POST /api/jobs` → `/api/jobs/{id}/approve` → `/run` 세 단계를 사용자가 밟아야 한다(닷 앱 몫).

## 설치 (사용자 맥, 오늘)

도커가 있으면:

```bash
docker run -d -p 3000:8080 --add-host=host.docker.internal:host-gateway \
  -v open-webui:/app/backend/data --name open-webui --restart always \
  ghcr.io/open-webui/open-webui:main
```

도커가 없으면:

```bash
pip install open-webui
open-webui serve          # 기본 8080 포트
```

그다음 폰에서 `http://<맥 IP>:3000` → 브라우저 메뉴 → "홈 화면에 추가" → 앱처럼 실행.

## 지금 상태와 남은 일 (2026-12-05 저녁 갱신)

- 있음: persona, 승인 기억, jobs 승인 게이트(1회용 토큰·actionHash 결속), 워커, 인증 토큰,
  **`GET /v1/models` · `POST /v1/chat/completions`(비스트림 + SSE 스트리밍)**,
  CORS 허용목록·프리플라이트(`/v1` 포함), OpenAI 모양 오류.
  테스트: smoke **295** · e2e **64** · verify_frontend **31** 전부 통과.
- 남은 일(사용자 맥에서만 가능): Open WebUI 설치·연결, 실제 Ollama 모델로 대화 1회,
  폰 PWA 설치, 기억 1건 승인·주입 확인.
- 이번에 하지 않은 것: Open WebUI 화면에서의 실행 승인(승인 UI는 닷 앱 몫), 모델 출력에 따른 자동 job 생성,
  모델별 라우팅·음성·알림(v1.1 이후).

## 맥에서 연결 확인하는 순서

1. **Ollama 준비** — `ollama list`에 모델이 보여야 한다(없으면 `ollama pull qwen3:4b` 등).
2. **하루 서버** — `./serve.sh` → 토큰이 `.haru-token`에 생기고 `이 맥에서/폰에서` 주소가 출력된다.
   ① 계약만 먼저 확인:
   ```bash
   curl -s -H "X-Haru-Token: $(cat .haru-token)" http://127.0.0.1:8000/v1/models
   ```
   `{"object":"list","data":[{"id":"haru",...}]}`가 나오면 `/v1`은 살아 있는 것이다.
3. **Open WebUI** — 도커 명령은 위와 같다. 연결 설정(`Settings > Connections > OpenAI API`)에
   - URL: `http://host.docker.internal:8000/v1` (도커) · `http://127.0.0.1:8000/v1` (맥에서 직접 띄운 경우)
   - Key: `.haru-token` 값
   - 모델 목록 새로고침 → `haru`가 뜨면 붙은 것이다.
4. **CORS 주의** — 도커의 Open WebUI는 **서버가 브라우저 대신** 하루 서버를 부르므로 Origin 헤더가 없다.
   CORS(`HARU_ORIGINS`)는 브라우저가 하루 서버를 **직접** 부를 때만 필요하다(예: 정적 페이지에서 fetch).
5. **대화 1회** — `haru`에게 말을 걸어 답이 오는지, 두 번째 턴에 앞 말을 기억하는지 확인.
6. **기억 1건** — 닷 앱이나 `POST /api/memories`로 기억을 넣고, Open WebUI에서 그 사실을 묻는다.
   답에 반영되면 인격·기억이 모델 밖에서 붙은 것이다.

검증 못 한 것: 실제 Open WebUI 화면이 `haru`를 받아들이는지, 폰 PWA 설치, 실제 Ollama 추론 품질·속도.
이 환경에는 Open WebUI·Ollama·브라우저가 없어 가짜 Ollama와 HTTP 계약으로만 확인했다.
