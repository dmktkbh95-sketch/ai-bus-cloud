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
   - **v0.4.0에서 해시 필드를 키드 HMAC으로 교체했다**(아래 19) — `promptSha256`·`responseSha256` 대신 `promptHmac`·`responseHmac`·`hmacVersion`을 쓴다.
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

## 2026-12-05 v0.4.0에서 정한 것 (닷 검토 + 세 AI(제미나이·딥시크·그록) 공통 지적, 버디 판정)

19. **evidence 해시를 키드 HMAC으로, 키는 DB·저장소 밖** — `promptSha256`·`responseSha256`을 `promptHmac`·`responseHmac`으로 교체한다. "안녕" 같은 저엔트로피 문장은 sha256도 대입으로 원문을 알아낼 수 있기 때문이다.
    - 키 위치: ①`HARU_HMAC_KEY` 환경변수 → ②`HARU_HMAC_KEY_PATH`(기본 `server/data/.hmac-key`). 파일이 없으면 `secrets.token_bytes(32)`로 만들고 **권한 0600**(디렉터리 0700 시도), 이미 있는데 넓으면 0600으로 좁힌다. `server/data/`는 `.gitignore`에 있다 — **키 파일을 저장소에 커밋하지 않는다**. DB에도 넣지 않는다(백업·덤프에 키가 섞이지 않게). 로그·응답에 키를 찍지 않는다.
    - 회전: 키를 바꾸면서 `HARU_HMAC_VERSION`을 올린다. evidence의 `hmacVersion`이 그 세대를 표시한다. **회전 뒤에는 과거 evidence의 HMAC을 검증할 수 없다**(그때의 키를 보관하지 않는다) — 그 사실을 문서에 명시하고, 회전이 필요하면 그 전에 보존 기간이 지나도록 둔다.
    - 보존: evidence 행을 무기한 두지 않는다. `evidence.sweep_evidence(con)`(= `jobs.sweep_evidence`)이 `state IN ('done','failed')`이고 `finished_at`(없으면 updated_at·created_at)이 **30일** 지난 행의 `evidence`만 NULL로 지운다. `result`·`error`·`state`는 사용자 화면의 기록이라 건드리지 않는다. 서버 기동(`migrate`) 때 한 번 돈다.
20. **승인 무효화는 응답보다 먼저 커밋한다 — 409는 best-effort** — (i) `payload_changed`의 무효화 UPDATE를 판정 트랜잭션 안에서 하던 v0.3.0 구조는, 응답을 만들다(직렬화·전송) 예외가 나 `with connect()`가 롤백하면 **무효가 되어야 할 토큰이 살아남는** 구멍이 있었다. v0.4.0은 판정 트랜잭션을 끝낸 뒤 **자기 트랜잭션에서 무효화 UPDATE + COMMIT**을 먼저 하고, 그 다음 409를 만든다.
    - 그 대신 무효화 COMMIT 직후 프로세스가 죽거나 응답이 유실되면 클라이언트는 409를 못 받고 토큰만 사라진다. 그래서 `invalidated_reason`·`invalidated_at`을 남기고, 토큰 없는 `/run`이 그 사유를 보면 409 `approval_invalidated`(+`reason`)로 원인을 알려 준다. **409 전달 자체는 best-effort다** — "409를 반드시 받는다"를 계약으로 쓰지 않는다(클라이언트는 "승인이 없거나 무효"라는 상태를 보고 복구한다).
    - 반대로 (iii) 정상 경로(판정·승인 소비·state 전이)는 **한 트랜잭션을 유지**한다. 쪼개면 판정과 승인 소비 사이에 다른 실행이 끼어들어 이중 실행이 생긴다. SQLite는 단일 writer라 판정 트랜잭션이 쓰기 잠금을 잡고 있으면 그 사이 다른 쓰기가 직렬화되므로, "판정도 트랜잭션 안, 커밋만 응답보다 먼저"라는 추가 분리는 필요 없다(CAS + 재판정으로 충분 — 아래 23).
21. **동시 호출 슬롯은 실제 호출이 끝날 때까지 유지한다 + 교착 방지는 두 겹** — v0.3.0은 타임아웃으로 join이 끝나면 세마포어를 놓아, 실제로는 돌고 있는 호출 위에 다음 호출이 올라갔다. v0.4.0은 슬롯을 호출 스레드가 끝날 때(finally) 반납한다.
    - 그대신 슬롯이 영구히 잡히면 이후 작업이 조용히 큐에만 쌓인다. ①모든 provider 호출에 유한한 소켓 타임아웃을 건다(`urlopen(timeout=…)`, `HARU_PROVIDER_TIMEOUT`으로 덮기) ②슬롯 대기에도 상한(`HARU_SLOT_WAIT`, 기본 300초)을 두고 넘기면 `failed` + `slot_timeout`(모델 미호출)으로 끝낸다. 기다리는 작업 수는 `/api/health`의 `worker.jobsWaitingSlot`, 진행 중 호출은 `callsInFlight`·`slotsHeld`로 관측한다.
    - 늦게 도착한 결과는 `evidence`에만 남긴다(`lateResultAt`·`lateResponseChars`·`lateResponseHmac`). `result`에 넣거나 자동 재실행·자동 반영하지 않는다 — 타임아웃 뒤에 결과를 반영하면 사용자가 본 실패와 실제 효과가 어긋난다.
22. **늦은 결과의 귀속은 `attempt`(실행 회차)로 가른다** — 타임아웃으로 failed된 작업이 재승인되어 running이 된 뒤, 1회차 스레드가 늦게 깨어 evidence를 UPDATE하면 2회차 행을 덮어썼다(제미나이·딥시크 P1). `jobs.attempt`를 `/run`이 running으로 올릴 때 +1 하고, 워커의 모든 evidence 갱신·종료 UPDATE에 `WHERE id=? AND COALESCE(attempt,0)=?`를 건다. 회차가 다르면 아무것도 쓰지 않고 로그만 남긴다(별도 late_results 테이블은 두지 않는다 — 한 테이블로 충분).
    - **브리프와 다르게 판단한 것**: 브리프는 늦은 응답 해시 필드를 `lateResponseSha256`으로 적었지만 `lateResponseHmac`으로 만들었다. 19의 이유(저엔트로피 응답의 sha256은 대입으로 원문이 드러난다)가 새 필드에도 그대로 적용되기 때문이다. 이름만 바꿔 같은 약점을 다시 넣지 않는다.
23. **무효화 UPDATE는 CAS로, 0행이면 재판정** — 무효화 조건은 `WHERE id=? AND COALESCE(approved_hash,'')=? AND state='pending_approval'`이다. 판정 뒤 다른 요청이 다시 승인했으면(승인 해시가 다름) 0행으로 끝나 새 승인을 건드리지 않고, 최신 행으로 다시 판정해 응답한다(여전히 내용이 다르면 다시 CAS, 새 내용으로 승인되어 있으면 `action_mismatch`). 무효화가 새 승인을 지워 버리는 쪽이 더 위험하다.
24. **타임아웃 작업은 `sideEffectUnknown: true`로 표시한다** — `provider_timeout`은 "모델 호출이 중단됐다"고 보장할 수 없다. 외부 부작용을 내는 작업이었다면 이미 일어났을 수 있으므로, 작업 객체에 `sideEffectUnknown`(bool)을 실어 자동 재시도 금지 규칙과 함께 보여 준다.
25. **대화방 소유권 등록 경쟁은 INSERT로 닫는다** — v0.3.0은 "행이 없으면 새 방"이라고 판단만 하고 저장은 모델 응답 뒤(save_exchange)에 했다. 같은 새 id로 두 소유자가 동시에 첫 요청하면 둘 다 통과해 진 쪽의 메시지가 이긴 쪽 방에 석이는 창이 있다(닷 P1). `claim_conversation`이 `INSERT … ON CONFLICT(id) DO NOTHING`으로 먼저 방을 만들고(소유자 포함), 짠 쪽은 기존 행과 소유자를 비교해 400 `conversation_owner_mismatch`를 받는다. SQLite 쓰기 직렬화로 정확히 하나만 INSERT에 성공한다.
    - 부작용: 모델 호출이 실패해도 빈 방 행이 남는다. 대화 목록 API가 없어 사용자 화면에는 영향이 없지만, 나중에 방 목록을 만들 때 메시지 없는 방은 거를 것.
26. **토큰 교체 시 기존 대화는 `HARU_TOKEN_PREVIOUS`로 이어받는다** — 소유자가 토큰 해시(`token_<sha256 앞 16자>`)라, `HARU_TOKEN`을 바꾸면 이전에 만든 방이 전부 "남의 방"이 되어 잠긴다(단일 사용자 서버인데 자기 이력을 잃는다 — 닷 P1). 교체 직후 한 번 `HARU_TOKEN_PREVIOUS`에 옛 토큰을 넣고 기동하면 `migrate_conversation_owners`가 소유자를 새 토큰 값으로 옮긴다(멱등, 기동 로그에 건수). 소유자 의미를 없애지 않는 이유: 지금 소유권 경계(다른 토큰·다른 기기의 요청이 이전 방을 이어받지 못함)를 그대로 두면서 교체만 복구하는 쪽이 작은 변경이다.
27. **`sweep_orphan_running`의 옛 행 구제는 `attempt = 0`으로 한정한다** — `running`인데 `approval_consumed_at`이 NULL인 행을 `approved_at`으로 구제하는 것은 v0.3.0 이전 행을 살리기 위한 추정이다. v0.4.0의 `/run`은 running으로 올릴 때 `attempt`(+1)와 `approval_consumed_at`을 **같이** 쓰므로, `attempt > 0`인데 consumed가 NULL이면 진짜 비정상이다. 구제 조건에 `COALESCE(attempt,0)=0`을 넣어 추정이 실제 비정상을 덮지 않게 했다.

## 변경 기록

- 2026-12-05 16:55 — 최초 작성. 16:44 "인공지능까지" 지시로 로컬 모델 우선으로 방향 변경 반영.
- 2026-12-05 v0.2.0 — 위 7~10 추가. 서버 트랙 VERSION 0.1.9 → 0.2.0(닷 감사 4건 반영).
- 2026-12-05 v0.3.0 — 위 11~18 추가. 서버 트랙 VERSION 0.2.0 → 0.3.0(닷 PR #8 검토 4건 + 회신 2건 반영). smoke 546 → 600(SECTION 23~27), e2e 64 · verify_frontend 31 유지.
- 2026-12-05 v0.4.0 — 위 19~24 추가. 서버 트랙 VERSION 0.3.0 → 0.4.0. 닷 v0.3.0 검토 4건(무효화 롤백·슬롯 유지·프록시/리다이렉트·HMAC) + 세 AI 검토 공통 4건(attempt 귀속·슬롯 교착·무효화 사유·CAS) + sideEffectUnknown. smoke 601 → 661(SECTION 28~31), e2e 64 · verify_frontend 31 유지.
- 2026-12-05 v0.4.0 (2) — 위 25~27 추가(닷 P1: 대화방 소유권 등록 경쟁·토큰 교체, 그리고 구제 조건 한정). 닷은 "무효화가 예외로 롤백된다"도 지적했지만 실제 코드는 이미 무효화 뒤 `commit()`을 부르고 있어 새 구현 대신 **새 연결로 확인하는 회귀 테스트**를 넣었다(smoke 28 `test_payload_changed_invalidation_survives_new_connection`). smoke 661 → 674.
- 2026-12-05 v0.4.0 (주의) — 무효화 뒤 같은 토큰의 `/run` 응답이 "미승인 409"에서 **409 `approval_invalidated`**로 바뀌었다(20). 기존 클라이언트가 문구(`승인되지 않은`)로 판단하고 있었다면 code로 판단하도록 옮겨야 한다(이 저장소의 클라이언트는 code를 보지 않는다 — app/**는 이번 범위 밖).
