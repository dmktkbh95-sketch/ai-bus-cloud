# 결정 기록 — 개인 AI 에이전트 앱 (하루)

두 사람(강병휘 님 + 버디)과 다른 AI(닷·제미나이·클로드 역할 대체 모델)가 같은 전제로 일하기 위한 문서.
바뀌면 이 파일을 고치고, 무엇이 바뀌었는지 아래에 날짜로 남긴다.

## 2026-12-05에 정한 것

1. **제품 목표**: 폰 홈 화면에 설치되어, 대화·기억·작업 대행을 하는 개인 에이전트 앱. 최종 목표는 모델을 갈아끼워도 기억과 인격이 이어지는 것.
2. **v0.1의 뜻**: "웹 화면에서 입력하면 답이 오는 것" + 서버·DB가 실제로 도는 것. 폰 설치(APK)는 v0.2에서 확인한다.
   - 근거: 로컬 환경에 Android SDK·JDK가 없어 여기서 APK를 구울 수 없다. 빌드는 사용자 GitHub Actions에서 한다.
3. **두뇌 우선순위**: ① Ollama 로컬 모델(기본, 키 불필요) → ② 무료 API(Gemini·Groq·OpenRouter :free) 대체 경로.
   - 유료 호출(OpenAI, Claude)은 이 앱의 기본 경로에 넣지 않는다. 사용자가 Claude 월 1만 원 상한을 걸어 두었다.
4. **미루는 것** (다중 AI 검토 합의):
   - 맥북 24시간 상시 서버 → 지금 구조로는 유지 비용이 크다. 필요해질 때 다시 본다.
   - 브라우저 조작·전화 대행 → v0.5 이후.
   - 3D 캐릭터 → v0.1~0.3에서는 스트리밍 텍스트 + 대기 상태 표시로 대체.
   - 벡터 DB 기반 장기기억 → 처음엔 최근 대화 이어붙이기로 시작하고, 대화가 쌓이면 그때 넣는다.
5. **저장소·배포**: 사용자의 **개인** GitHub(private)에 올리고, Actions가 APK를 만든다. 회사 계정(`koreacolumbia-dotcom`)은 쓰지 않는다.
6. **하지 않는 것**: Pickle 앱의 내부 설계·프롬프트·기억 구조를 복제하지 않는다. 우리 구조는 우리가 새로 설계한다.

## 지금 상태 (2026-12-05 16:55 KST)

- 코드: `output/app/personal-agent/` (웹 4화면, 파이썬 stdlib 서버, SQLite 3테이블, Capacitor 설정, Actions 워크플로)
- 검증된 것: `tests/smoke_test.py` 32개, `tests/verify_frontend.py` 25개 통과. 실제로 서버를 띄워 `/api/health` 200, `/` 200, 뇌가 없을 때 `/api/chat` 503 + 안내 문구 확인. 워크플로 YAML 파싱 확인.
- 검증 못 한 것: 실제 Ollama 추론, WebView 렌더, Gradle APK 빌드, 실제 Gemini/Groq 호출, 폰 설치.
- 열린 결정: ① 저장소 이름·공개범위 ② 사용자 맥 RAM에 맞는 기본 모델 ③ 웹뷰(Capacitor) 유지 vs React Native로 합치기 — 닷의 답을 기다리는 중.

## 2026-12-05 v0.2.0에서 정한 것 (닷 감사 HARU-CANONICAL-56EE461-AUDIT 반영)

7. **승인 만료 검사는 fail-closed** — `approval_expires_at`이 NULL·빈 문자열·해석 불가면 "아직 유효함을 증명할 수 없다"로 보고 `/run`은 실행하지 않는다(409 `approval_expired`, 토큰·만료 시각 정리, state는 `pending_approval`). 승인 기록이 아예 없는 작업은 미승인 409에서 끝나므로 영향이 없다.
   - 예외: `running` 행의 워커 안전망은 **값이 있을 때만** 만료로 판정한다. `/run`이 running으로 올릴 때 만료 시각을 지우므로 정상 running 행은 NULL이고, 여기서 NULL을 만료로 보면 승인을 마친 모든 작업이 막힌다.
   - 근거: 만료 시각을 읽을 수 없는데 실행을 여는 쪽(fail-open)이 승인 화면과 실행 내용을 갈라 놓을 위험이 더 크다.
8. **`/run`은 앱이 본 해시를 명시로 받는다** — body `expectedActionHash`가 있으면 서버 현재 actionHash와 `hmac.compare_digest`로 대조하고, 다르면 409 `action_mismatch`이며 **토큰을 지우지 않는다**(앱이 새로 조회해 다시 승인). 64자 hex가 아니면 400 `invalid_action_hash`(토큰 확인 뒤에 형식 검사). 없으면 v0.1.9 동작 그대로(하위 호환).
   - 토큰을 지우지 않는 이유: 앱이 가진 승인을 서버가 대신 버리면 앱은 이유 없이 재승인을 강요당한다. 해시 불일치는 "내용이 바뀌었다"는 뜻이고, 새 해시로 다시 승인하면 실행된다.
   - run~execute 사이 payload 불변의 근거(정확히 말하면): ①API에 payload를 고치는 경로가 없다 — 작업 생성(`POST /api/jobs`)·승인·실행(`/run`)·상태(`/state`) 어느 것도 payload를 수정하지 않고, `/state`는 `pending_approval → running`을 409로 막으며, 모델 출력은 job을 건드리지 않는다 ②`/run`의 마지막 UPDATE가 `state='pending_approval' AND approval_token IS ? AND approved_hash = ? AND request_id/conversation_id/title/payload 동일 AND approval_expires_at > ?`를 WHERE에 걸어, 해시 대조와 전이 사이에 내용이 바뀌면 rowcount 0 → 409다(승인 내용 = 실행 내용). DB 파일을 직접 고치는 것은 API 계약 밖이고, 그 경우 워커 claim이 payload를 다시 대조하지 않는다는 한계는 BACKLOG 미착수 9에 남겼다.
9. **A-11 증거는 원문 없이 메타데이터만** — 모델 응답 원문을 `evidence` TEXT에 저장하지 않는다(닷 지적 수용). 남기는 것은 `callId`·`status`(started|returned|cancelled)·`provider`·`model`·`startedAt`·`returnedAt`·`cancelledAt`·`requestChars`·`responseChars`·`responseSha256`·`promptSha256`뿐이다. 원문은 `result`(사용자에게 보여 줄 답)에만 있고, evidence는 API로 내보내지 않는다.
   - 이유: 모델 응답은 외부 부작용의 영수증이 아니고, 원문을 별도로 보관하면 유출·보존 정책 문제가 생긴다. 해시·글자수·시각으로 "무엇이 언제 오갔는지"는 확인할 수 있다.
10. **외부 provider 차단을 제품 기본값으로** — 제품 런타임은 local-only다. `HARU_ALLOW_EXTERNAL`은 **개발·검수 전용**이고, ①기본에서 외부 provider 직접 선택은 `/api/chat`에서 400 `external_not_allowed` ②플래그를 켰을 때만 직접 선택 허용 ③`auto`는 플래그와 무관하게 로컬 고정(로컬이 없으면 503) ④외부 제공자 실패 시 자동 폴백 없음.
   - `/v1`(OpenAI 호환)은 기존 계약대로 같은 상황에 403 `policy_blocked`를 낸다(OpenAI 오류 모델 유지).

## 2026-12-05 v0.3.0에서 정한 것 (닷 PR #8 검토 반영)

11. **`/run`의 해시 판정을 3자 비교로** — `client_hash`(body `expectedActionHash`)·`approved_hash`(승인 시점)·`current_hash`(지금 payload)를 나눠 판정한다.
    - (i) `approved_hash ≠ current_hash` → 승인 뒤 **서버 쪽 내용이 바뀐 것**이다. 409 `payload_changed` + **승인 무효화**(토큰·approved_at·approved_hash·만료 시각 NULL, state는 `pending_approval`).
    - (ii) `approved_hash = current_hash`이고 `client_hash`만 다름 → 앱이 낡은 화면을 들고 있을 뿐이다. 409 `action_mismatch` + **토큰 보존** + 응답에 현재 `actionHash`(화면 갱신용).
    - (iii) 셋이 같으면 실행.
    - 근거: v0.2.0은 (i)도 `action_mismatch`라 하면서 토큰을 남겨서, "재승인하세요"라는 응답 뒤에 **원래 토큰으로 그대로 실행되는 모순**이 있었다(닷 지적). 승인 화면이 본 내용과 실행 내용이 갈라지는 쪽이 더 큰 위험이므로, 서버 내용이 바뀐 경우는 승인 자체를 버린다(fail-closed). 앱 해시만 낡은 경우까지 승인을 버리면 쓰지도 않은 재승인을 강요하므로 토큰을 남긴다.
    - 읽기·판정·UPDATE는 **한 트랜잭션**(`BEGIN IMMEDIATE`)이다. v0.2.0의 "SELECT 뒤 별도 UPDATE" 구조는 rowcount 0 가드로 막았지만 창 자체가 남아 있었다 — 이제 다른 연결의 쓰기는 판정 트랜잭션이 끝날 때까지 잠긴다(검사로 고정).
12. **대화방 id를 소유자와 묶는다** — `X-OpenWebUI-Chat-Id` 같은 클라이언트 임의 값을 그대로 방 id로 쓰면 남의 방 id를 아는 사람이 이력을 이어받을 수 있다(닷 지적). `conversations.owner`를 두고, 다른 소유자가 같은 id로 오면 400 `conversation_owner_mismatch`로 **방을 넘기지 않는다**. 소유자 없는 옛 방은 첫 접근에 채운다(단일 사용자 서버이므로 이력은 보존).
    - 이 서버는 **단일 사용자 토큰 하나**만 지원한다 — 다중 사용자·세션별 분리는 범위 밖이다(문서에 명시). 소유권의 목적은 다중 사용자 서비스가 아니라 "토큰이 바뀐 요청·다른 기기가 이전 방을 이어받지 못하게" 하는 경계다.
    - 헤더가 없으면 새 방이고, 응답의 `conversationSource=server_new` + `contextContinued=false`로 **문맥 손실을 성공으로 표시하지 않는다**(v0.2.0의 `generated`를 이름까지 바꿔 "서버가 새로 시작했다"를 분명히 했다).
13. **타임아웃은 중단이 아니다** — 워커의 타임아웃은 daemon 스레드 `join`만 끝내고 모델 호출은 계속될 수 있다. 그래서 `failed` + `code=provider_timeout` + `result NULL` + `evidence.status=started` + `timedOutAt`으로 남기고, 문구에 "응답 대기가 끝났을 뿐 모델 호출이 실제로 중단됐다고 보장할 수 없습니다. 자동 재실행하지 않았습니다"를 넣었다. 동시 모델 호출 상한은 `MAX_CONCURRENT_CALLS=1`로 상수화하고, 타임아웃 뒤 같은 requestId 재요청은 409 `request_after_timeout`으로 막는다(새 requestId만 허용).
14. **로컬 provider 주소는 loopback·허용 목록만** — `HARU_ALLOW_EXTERNAL`이 꺼져 있어도 `OLLAMA_HOST`를 원격 URL로 바꾸면 대화가 밖으로 나간다(닷 지적). `providers.ollama_host()`·`research_url()`이 127.0.0.1·::1·localhost 또는 `HARU_LOCAL_ENDPOINTS`만 받고, 아니면 400 `local_endpoint_not_loopback`이다. `/api/health`에 `policy.localEndpointOk`·`policy.localEndpointIssues`를 싣는다.
15. **증거 기록은 실행 게이트다** — 호출 **전** `status=started` 기록이 실패하면 모델을 부르지 않고 `failed` + `code=evidence_write_failed`(fail-closed). 호출 **뒤** 갱신 실패는 실행을 되돌릴 수 없으므로 `result`는 그대로 두고 `code=evidence_incomplete`로 표시하고 로그를 남긴다. 지금은 관측 누락이지만 앞으로 외부 부수효과를 내는 작업에서는 기록 실패가 곧 감사 불가 실행이 되기 때문이다(닷 회신).
16. **NULL의 두 얼굴을 구분한다** — 정상 running 행의 `approval_expires_at` NULL(승인을 소비해 실행 중)과 잘못 생긴 running 행의 NULL을 가릴 수 없었다. `approval_consumed_at`을 두어 `/run`이 running으로 올릴 때 반드시 남기고, `running` + `approval_consumed_at IS NULL`은 비정상으로 보아 워커가 집지 않고 `failed` + `code=orphan_running_no_approval`로 정리한다(모델 미호출). 옛 행(approved_at 있음)은 `approval_consumed_at`을 그 값으로 채워 구제한다. 기동 로그·`/api/health`의 `db.orphanRunning`에 그 수를 싣는다.
17. **외부 provider 상태 코드는 통일하지 않는다**(닷 회신 확정) — `/api/chat`은 400 `external_not_allowed`, `providers.choose()`·`/v1`은 403 `policy_blocked`를 유지한다. 장기적으로는 정책 위반을 403으로 말하는 쪽이 적절하다는 판단이지만(403 = "인증은 됐으나 정책상 금지"), 앱 계약·OpenAI 오류 모델·기존 클라이언트를 한 번에 바꾸지 않는다(제품 저장소 정리·v0.3.0 범위 밖).
18. **제품 저장소에서 연구·API 실행 파일을 뺐다** — `docs/claude-review-brief.txt`·`docs/claude-review-result.json`·`docs/claude_once.py`를 `git rm`하고 `/workspace/output/ai-bus/haru-claude-review/`로 옮겼다(파일 보존, 키·개인정보 없음 확인). 제품 경로에는 제품이 실행하는 것만 둔다.

## 변경 기록

- 2026-12-05 16:55 — 최초 작성. 16:44 "인공지능까지" 지시로 로컬 모델 우선으로 방향 변경 반영.
- 2026-12-05 v0.2.0 — 위 7~10 추가. 서버 트랙 VERSION 0.1.9 → 0.2.0(닷 감사 4건 반영).
- 2026-12-05 v0.3.0 — 위 11~18 추가. 서버 트랙 VERSION 0.2.0 → 0.3.0(닷 PR #8 검토 4건 + 회신 2건 반영). smoke 546 → 600(SECTION 23~27), e2e 64 · verify_frontend 31 유지.
