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
    - 부작용: `claim_conversation`이 `INSERT`로 방을 먼저 만들므로 **요청이 실패해도(400·503·모델 호출 실패) 빈 방 행이 남는다**(owner는 그 요청자로 고정). 이것은 의도된 trade-off다 — 경쟁을 닫는 대신 빈 방을 허용한다. 메시지 없는 방은 화면에 나오지 않으므로(대화 목록 API 없음) 사용자 영향이 없고, 방 목록을 만들 때 `messages`가 0인 방을 거르는 것을 전제로 한다. `INSERT`가 `rowcount==1`로 `new`를 받은 요청도 이후 예외로 롤백되면 다음 요청이 다시 `new`다(행이 없으므로 일관적이다).
26. **토큰 교체 시 기존 대화는 `HARU_TOKEN_PREVIOUS`로 이어받는다** — 소유자가 토큰 해시(`token_<sha256 앞 16자>`)라, `HARU_TOKEN`을 바꾸면 이전에 만든 방이 전부 "남의 방"이 되어 잠긴다(단일 사용자 서버인데 자기 이력을 잃는다 — 닷 P1). 교체 직후 한 번 `HARU_TOKEN_PREVIOUS`에 옛 토큰을 넣고 기동하면 `migrate_conversation_owners`가 소유자를 새 토큰 값으로 옮긴다(멱등, 기동 로그에 건수). 소유자 의미를 없애지 않는 이유: 지금 소유권 경계(다른 토큰·다른 기기의 요청이 이전 방을 이어받지 못함)를 그대로 두면서 교체만 복구하는 쪽이 작은 변경이다.
27. **`sweep_orphan_running`의 옛 행 구제는 `attempt = 0`으로 한정한다** — `running`인데 `approval_consumed_at`이 NULL인 행을 `approved_at`으로 구제하는 것은 v0.3.0 이전 행을 살리기 위한 추정이다. v0.4.0의 `/run`은 running으로 올릴 때 `attempt`(+1)와 `approval_consumed_at`을 **같이** 쓰므로, `attempt > 0`인데 consumed가 NULL이면 진짜 비정상이다. 구제 조건에 `COALESCE(attempt,0)=0`을 넣어 추정이 실제 비정상을 덮지 않게 했다.

## 2026-12-05 v0.4.1에서 정한 것 (클로드 검수 7건 + 닷 재감사 2건)

버디가 클로드(claude-sonnet-5-5)의 v0.4.0 검토 원문(`output/ai-bus/haru-claude-review/v040-response.txt`)과
닷(ChatGPT)의 원격(02d33a8b) 감사를 코드로 확인해 **사실로 판정한 것만** 고쳤다. 아래는 판단이 갈릴 수 있는 것들의 이유다.

28. **started 증거 기록은 `rowcount == 1`만 성공** — v0.4.0의 `_record_started_evidence`는 예외가 없으면 True였다. WHERE에 `state='running' AND attempt=?`를 걸었으므로 슬롯 대기 중 취소·재시작 복구·재승인으로 행이 바뀌면 **0행인데 모델을 불렀다**(증거 없는 외부 호출 = fail-closed 위반). 이제 0행이면 사유를 로그에 남기고 False → 호출자는 모델을 부르지 않는다.
    - 0행의 사유가 취소면 `evidence_write_failed`가 아니라 `cancelled`로 끝낸다(29의 같은 UPDATE 판정 덕분에 구분할 수 있다) — 취소한 사용자에게 "증거 기록 실패"라고 말하지 않는다.
29. **슬롯 대기 중 취소를 반영한다 — 두 겹으로** — `acquire_slot()`은 최대 `HARU_SLOT_WAIT`(기본 300초) 블록하는데, v0.4.0은 그 전에만 취소를 봐서 대기 중 취소된 작업이 슬롯이 비는 순간 모델을 불렀다. ①슬롯을 잡은 **직후** `cancel_requested_at`을 다시 보고 취소면 슬롯을 반납하고 미호출로 끝낸다 ②started 기록 UPDATE에 `cancel_requested_at IS NULL`을 **같은 문장에** 넣어 취소와 기록을 원자적으로 판정한다. 둘은 서로를 대체하지 않는다 — ①은 슬롯 대기 구간, ②는 ①과 UPDATE 사이의 틈을 막는다.
30. **포기(gave_up) 판정과 호출 스레드 종료를 같은 락에서** — v0.4.0은 `join` 만료 → `is_alive()` → `gave_up.set()` 사이에 스레드가 끝나면 결과가 어디에도 남지 않았다(호출자는 타임아웃 실패, 스레드는 `gave_up`을 못 보고 결과를 버린다). 이제 호출 스레드가 락 안에서 `done`을 남기고, 호출자도 같은 락에서 포기 여부를 정한다. **둘 중 하나는 반드시 일어나므로** "결과는 있는데 어느 쪽에도 없는" 상태가 없다. 포기가 먼저면 스레드가 늦은 결과를 `lateResultAt`·`lateResponseChars`·`lateResponseHmac`으로 evidence에 남긴다(원문은 여전히 저장하지 않는다).
31. **HMAC 키 파일은 임시 파일 + `os.link`로 원자 생성** — v0.4.0은 `O_EXCL`로 최종 경로를 만든 뒤 썼다. 그 사이 다른 프로세스가 빈 파일을 읽어 `EvidenceKeyError('비어 있어요')`로 **정상 동시 기동이 실행 거절**이 됐다. 이제 같은 디렉터리의 임시 파일(`.tmp-<pid>-<rand>`, 0600)에 전부 쓰고 fsync한 뒤 `os.link`로 확정한다 — 최종 경로는 완성된 키로만 보이고, EEXIST면 이긴 쪽의 키를 읽는다. 임시 파일은 실패·성공 모두 지운다. 하드링크를 지원하지 않는 파일시스템에서는 `os.replace`로 확정한다(빈 파일 노출은 없고, 그 경우에만 동시 생성 시 마지막 키가 이긴다 — 예외 파일시스템 한정).
32. **보존 정리의 시각 비교는 `datetime()`으로 정규화 — 형식이 섞여도 된다** — migrate가 `datetime('now')`(`YYYY-MM-DD HH:MM:SS`)로 채운 `created_at`과 ISO cutoff(`…T…+00:00`)를 문자열로 비교하면 공백(0x20) < 'T'(0x54)이라 **경계 당일이 최대 하루 일찍** 지워졌다. `datetime()`은 두 형식과 시간대 표기를 모두 UTC로 정규화하고, 해석할 수 없는 값은 NULL이 되어 지우지 않는다(fail-safe: 모르는 시각을 "오래됐다"로 단정하지 않는다).
    - `finished_at IS NOT NULL`인 행만 대상으로 하는 대안은 쓰지 않았다 — `finished_at`이 비어 있는 옛 종료 행은 보존 기간이 없어 **무기한 남는다**(정리되지 않은 evidence는 삭제 정책 자체를 무의미하게 만든다). 정규화 비교가 더 정확하면서 대상도 넓다.
33. **무효화 CAS가 3회 연속 0행이면 `payload_changed`가 아니라 `approval_race`** — v0.4.0은 재시도 소진 시 `payload_changed`(승인이 무효가 됐다는 뜻)를 던졌다. 그 시점에는 무효화가 **일어나지 않았고 토큰은 살아 있다** — 클라이언트를 거짓 상태로 이끈다. 같은 `approval_race` 코드를 쓰되 문구는 "승인 상태가 계속 바뀌고 있어요. 잠시 뒤 다시 확인해 주세요."로 두고 토큰·`invalidated_*`를 건드리지 않는다(무효화 여부를 단정하지 않는다).
34. **health 확인용 GET도 로컬 주소에만** — `providers._get_json`은 로컬이 아닌 URL이어도 프록시를 읽는 `urlopen`으로 나갔다(`OLLAMA_HOST`를 원격으로 바꾸면 health가 밖으로 GET). 이제 `local_endpoint_problem(url)`이 있으면 요청을 만들지 않고 400 `local_endpoint_not_loopback`을 내며, 허용 주소는 프록시·리다이렉트를 막은 `local_opener()`로만 연다. 정책 위반은 "연결 실패"가 아니라 설정 오류로 드러난다.
35. **옛 running 행 구제는 기본 OFF (`HARU_LEGACY_RESCUE=1`)** — 문서에 적힌 "출처가 확인된 DB에만"이 코드에서는 워커 경로가 항상 구제를 돌렸다(닷 지적). 구제는 `approved_at → approval_consumed_at`이라는 **추정**이고, 추정으로 `running` 행을 살려 두면 그 행이 모델 호출까지 갈 수 있다. 실제 사용 DB가 비어 있는 지금은 안전한 쪽이 기본이어야 하므로, 기본(미설정)은 구제 없이 `running AND approval_consumed_at IS NULL`을 전부 `failed` + `orphan_running_no_approval`로 내린다(모델 미호출). 켰을 때도 `attempt = 0` 행으로 한정한다(27의 이유).
36. **키 파일 권한 조정 실패를 조용히 넘기지 않는다** — 0600으로 좁히지 못한 키를 그대로 읽어 쓰면 권한 정책이 말뿐이 된다(닷 지적). ①이미 있던 키: 경고를 남기고 계속(기존 동작) — 기동이 권한 하나 때문에 죽으면 그 자체가 운영 실패다 ②`HARU_HMAC_STRICT=1`이면 `EvidenceKeyError`로 fail-closed ③새로 만드는 키: 넓은 권한으로 남는 키는 **쓰지 않는다**(조정 실패 → 항상 fail-closed). 기본과 엄격을 나눈 이유는 "이미 있는 키를 못 쓰는 것"과 "새 키를 넓은 권한으로 만드는 것"의 위험이 다르기 때문이다.

## 2026-12-05 v0.4.2에서 정한 것 (직전 수용 테스트 브리프 · 클로드 검수 19:47 반영)

37. **스트리밍은 완료 신호를 받았을 때만 완료다(fail-closed)** — v0.4.1까지는 ollama NDJSON을 읽다 `done: true`를 못 보고 연결이 끝나도 `done` 이벤트를 내보냈고, 그러면 잘린 답이 정상 결과로 이력에 남았다. 이제 `done: true`(ollama) 또는 `data: [DONE]`(OpenAI 호환)을 **실제로 받았을 때만** 완료를 확정하고, 그 전에 스트림이 끝나면(EOF·`IncompleteRead`·reset·소켓 타임아웃) `ProviderError(502, code=stream_ended_before_done)`으로 실패한다.
    - **부분 응답은 정상 결과로 저장하지 않는다.** 증거로는 조각 수·길이 메타만 남기고(오류 문구에도 수치만), 부분 원문은 어느 저장소에도 넣지 않는다 — 잘린 답을 완성처럼 보여 주지 않는다.
    - 완료 신호 뒤에 오는 데이터는 **무시**한다(읽기를 중단하고 닫는다). 완료 후 추가 조각을 반영하면 모델이 끝낸 답에 다른 텍스트가 붙는다.
    - `/v1` 스트림은 오류 뒤에 `finish_reason: "stop"` 청크를 보내지 않는다 — `[DONE]`은 스트림을 닫는 표시로만 남기고, "완료"를 뜻하는 청크를 따로 보내지 않는다. 오류 프레임의 `code`는 서버가 아는 구체적 이름을 쓴다(기존 "upstream_error"로 뭉개지 않는다).
    - 한계: 완료 신호를 보내지 않는 OpenAI 호환 서버(일부 프록시·중계)는 이제 **실패**한다. [DONE]은 OpenAI 스트림의 표준이므로 계약으로 삼았다 — 그런 서버를 쓰려면 비스트림으로 호출해야 한다.
38. **워커의 실패 경로도 취소를 본다 — 취소가 먼저 접수됐으면 취소 사유로 마감** — v0.4.1까지 `_finish`의 실패 UPDATE에는 취소 조건이 없어서, 마지막 취소 확인(`_cancel_signal`) 뒤·마감 전에 들어온 취소가 "시간 초과"·"제공자 오류" 문구에 덮였다(클로드 검수 19:47). 이제 실패 UPDATE도 `cancel_requested_at IS NULL`을 조건으로 걸고, 0행이면 취소 조건(`IS NOT NULL`)으로 같은 문장을 다시 실행한다.
    - 타임아웃이었으면 `error_code=timed_out_after_cancel`로 **둘 다** 보이게 한다 — 종료 사유는 취소(결과 미반영)이고, evidence에는 `timedOutAt`과 `status: cancelled`가 함께 남으며 작업 객체의 `sideEffectUnknown`은 여전히 `true`다(호출이 계속됐을 수 있다). 문구도 "취소가 접수된 뒤 응답 대기 시간이 끝나 마감했다"로 둘을 함께 말한다.
    - 실행 전 취소(`CANCEL_BEFORE_CALL_ERROR`)는 이미 취소 사유로 마감 중이므로 새 재시도 경로를 타지 않는다(그 문구가 "호출 뒤 취소" 문구로 덮이지 않게 `marking_cancel`로 구분 — 회귀 검사로 고정). 성공 경로의 기존 조건은 그대로다.
    - 같은 requestId 재전송 금지(`409 request_after_timeout`)도 `timed_out_after_cancel`에 똑같이 적용한다 — 타임아웃이 있었으니 호출이 계속됐을 수 있다.
39. **로컬 모델 오류를 코드로 나눈다** — "ollama가 꺼졌다"와 "모델이 없다"는 앱이 할 일이 다르다. `/api/chat`은 각각 `503 code=local_model_unreachable`·`503 code=model_not_installed`로 알린다(문구도 다르다). v0.4.1까지는 문구만 있고 `code`가 없어 앱이 문자열을 해석해야 했다. `/v1`은 OpenAI 오류 모델을 유지하므로 같은 상황에 `503 model_unavailable`을 낸다(기존 계약).
40. **컨텍스트 한계를 문서로 못박음** — `MAX_MESSAGE=4000`(문자)과 `MAX_HISTORY=20`(메시지)은 **글자·개수 상한일 뿐 토큰 상한이 아니다.** 모델별 컨텍스트 창을 계산하지 않으므로, 긴 이력·긴 메시지는 제공자가 거절할 수 있고 그 오류는 그대로 전달된다(502 + 제공자 사유, 대화 미저장). 토큰 기반 절단은 하지 않는다 — 토크나이저가 모델마다 다르고, 추정으로 잘라 내면 사용자가 보낸 이력을 서버가 몰래 바꾸게 된다. 이 한계는 API.md §4·§7에 적었다.
41. **수용 테스트(`tests/acceptance_loopback.py`)의 범위와 시간 표기** — 실제 서버 프로세스 + 루프백 가짜 Ollama로 AT-01~AT-07을 검사한다. 스트리밍 AT-03의 소요 시간은 **가짜 모델에 넣은 인위적 지연**이고 실제 모델의 첫 토큰 시간(ttft)이 아니다 — 출력에도 그렇게 적는다. 타임아웃·취소·로컬 서버 중단은 서버 프로세스의 환경변수를 띄운 뒤에 바꿀 수 없어, 같은 프로세스에서 워커/제공자를 직접 불러 검사한다(브리프의 "루프백으로 검증 불가능한 항목"과는 다르다 — 방법만 다르다).

## 2026-12-05 v0.4.3에서 정한 것 (백로그 2번 — 타임아웃 부분 결과 보존)

42. **타임아웃으로 끊겨도 그때까지 받은 텍스트는 `result`에 남긴다 — 상태는 `failed`** — 비스트림 응답은 완료 시점에 한 번에 오므로, 응답 대기를 포기하는 순간에 쓸 텍스트가 없다. 그래서 워커의 작업 호출을 `providers.stream_chat`으로 옮겨 조각을 모으고, 타임아웃 판정과 같은 순간에 모은 텍스트를 복사해 `result`에 쓴다(`chat=`·`stream=`을 주입한 테스트는 예전 경로 그대로 — 주입한 `chat`은 조각이 없으므로 타임아웃이면 `result`가 NULL이다).
    - 표식은 응답 객체의 `partial: true`·`partialChars`·`finishReason: "timeout"`이고 실패 코드는 기존 `provider_timeout` 그대로다. **새 state를 만들지 않는다** — 클라이언트가 아는 상태 이름(`pending_approval`·`running`·`done`·`failed`)은 그대로이고, 부분 결과는 `failed` 안에서 `partial`로 구분한다.
    - evidence에는 원문 없이 `partialChars`만 남긴다(19의 원칙 — 모델 응답 원문은 `result` 한 곳에만 둔다).
    - **완료 신호 없이 끝난 스트림은 여전히 부분 결과를 저장하지 않는다**(37의 fail-closed 유지). 취소가 먼저 접수된 실행도 부분 결과를 남기지 않는다 — "결과를 반영하지 않았다"가 우선이다. 워커 쪽에서 완료 신호를 한 번 더 확인하는 이유: 스트림 함수를 갈아 끼우는 호출자(테스트·다른 경로)가 완료 신호를 빠뜨려도 잘린 답을 성공으로 승격하지 않기 위해서다.
    - 한계: gemini·연구 모델은 `stream_chat`이 응답을 한 번에 받아 한 조각으로 내보내므로 타임아웃 시점에 모을 조각이 없다(부분 보존은 ollama·groq·openrouter 경로). 실제 모델·기기로는 검증하지 못했다(이 환경에 Ollama 없음 — 가짜 스트림으로만 검사).

## 변경 기록

- 2026-12-05 16:55 — 최초 작성. 16:44 "인공지능까지" 지시로 로컬 모델 우선으로 방향 변경 반영.
- 2026-12-05 v0.2.0 — 위 7~10 추가. 서버 트랙 VERSION 0.1.9 → 0.2.0(닷 감사 4건 반영).
- 2026-12-05 v0.3.0 — 위 11~18 추가. 서버 트랙 VERSION 0.2.0 → 0.3.0(닷 PR #8 검토 4건 + 회신 2건 반영). smoke 546 → 600(SECTION 23~27), e2e 64 · verify_frontend 31 유지.
- 2026-12-05 v0.4.0 — 위 19~24 추가. 서버 트랙 VERSION 0.3.0 → 0.4.0. 닷 v0.3.0 검토 4건(무효화 롤백·슬롯 유지·프록시/리다이렉트·HMAC) + 세 AI 검토 공통 4건(attempt 귀속·슬롯 교착·무효화 사유·CAS) + sideEffectUnknown. smoke 601 → 661(SECTION 28~31), e2e 64 · verify_frontend 31 유지.
- 2026-12-05 v0.4.0 (2) — 위 25~27 추가(닷 P1: 대화방 소유권 등록 경쟁·토큰 교체, 그리고 구제 조건 한정). 닷은 "무효화가 예외로 롤백된다"도 지적했지만 실제 코드는 이미 무효화 뒤 `commit()`을 부르고 있어 새 구현 대신 **새 연결로 확인하는 회귀 테스트**를 넣었다(smoke 28 `test_payload_changed_invalidation_survives_new_connection`). smoke 661 → 674.
- 2026-12-05 v0.4.0 (주의) — 무효화 뒤 같은 토큰의 `/run` 응답이 "미승인 409"에서 **409 `approval_invalidated`**로 바뀌었다(20). 기존 클라이언트가 문구(`승인되지 않은`)로 판단하고 있었다면 code로 판단하도록 옮겨야 한다(이 저장소의 클라이언트는 code를 보지 않는다 — app/**는 이번 범위 밖).
- 2026-12-05 v0.4.1 — 위 28~36 추가. 서버 트랙 VERSION 0.4.0 → 0.4.1. 클로드 검수 7건(started 0행·슬롯 대기 취소·gave_up 경합·키 원자 생성·보존 시각 형식·CAS 폴백·health GET) + 닷 재감사 2건(legacy 구제 기본 OFF·키 권한 조정 실패) + `claim_conversation` 빈 방 문서 보강(25). smoke 674 → 703(SECTION 33 + 29 기존 검사 보강), e2e 64 · verify_frontend 31 유지.
- 2026-12-05 v0.4.2 — 위 37~41 추가. 서버 트랙 VERSION 0.4.1 → 0.4.2. 스트리밍 완료 신호 fail-closed·워커 실패 경로의 취소 우선(timed_out_after_cancel)·로컬 모델 오류 코드·컨텍스트 한계 명시·수용 테스트 AT-01~07 신설. smoke 703 → 721(SECTION 34), acceptance_loopback 36(신설), e2e 64 · verify_frontend 31 유지.
- 2026-12-05 v0.4.3 — 위 42 추가. 워커 타임아웃 부분 결과 보존(스트림 조각 수집, `partial`·`partialChars`·`finishReason`, evidence `partialChars`). smoke 721 → 733(SECTION 35), e2e 64 · verify_frontend 31 유지.
