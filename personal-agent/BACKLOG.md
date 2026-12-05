# HARU 백로그 (서버 트랙 · 버디 담당)

자율 개발 사이클이 위에서부터 하나씩 가져간다. 항목을 끝내면 `완료(커밋 SHA)`로 바꾸고, 새로 발견한 것은 아래에 추가한다.
`app/**`는 닷 담당이라 여기에 올리지 않는다(넘길 것만 "닷에게" 표시).

## 미착수

1. **provider 타임아웃 단축·진행 중 스트리밍 취소** — A-11은 모델 호출이 끝난 뒤 결과를 버리는 데까지다. 호출이 도는 중에 실제로 끊는 경로(스트리밍이면 청크 단위 취소 확인, 비스트림이면 요청 취소·keepalive)와 작업 성격별 타임아웃(짧은 요약/긴 글쓰기) 조정. 지금은 `HARU_JOB_TIMEOUT` 하나(기본 120초)로 전부 묶여 있다.
2. **worker 부분 결과 보존** — 타임아웃으로 끊겨도 그때까지 생성된 텍스트를 `result`에 남기고 실패로 표시하는지 확인·보강.
3. **승인 게이트 적대적 24케이스 구현** — `output/ai-bus/haru-claude-review/results/approval_attacks.md`의 표를 그대로 `tests/test_gate_adversarial.py`로 옮긴다. Claude가 예측한 함정 3개를 피할 것: 워커 조건은 문자열 복붙 대신 `worker.py`에서 확인, 만료 테스트는 메시지 문구가 아니라 `code`로 단언, `approval_race` 테스트는 `request_started_at`에 고정 과거값을 줘 시간 해상도 의존을 없앤다.
4. **/v1 모델 목록 확장** — 지금 `/v1/models`는 `haru` 하나만 낸다. Ollama에 실제로 올라온 모델을 함께 노출할지 정하고(Open WebUI 모델 선택 UX), 노출한다면 "이름이 곧 provider/model" 규칙과 충돌하지 않게 한다.
5. **docs/OPEN-WEBUI.md의 /v1 대화방 설명 갱신** — 아직 "X-Haru-Conversation(또는 user 필드)이 없으면 첫 발화 해시로 방을 정한다"로 적혀 있다(v0.1.8 기준). v0.1.9 계약(헤더 → X-OpenWebUI-Chat-Id → 서버 발급, 400 검증)으로 고치고 `ENABLE_FORWARD_USER_INFO_HEADERS=true` 안내를 넣는다. 이번 작업 범위가 `docs/API.md`까지라 남겼다.
6. **클라이언트가 400 `invalid_conversation_id`를 만났을 때 복구 규칙** — 지금은 400만 낸다. 앱 쪽에서 헤더를 버리고 새 방으로 재시도할지 정한다(닷과 함께). 잘못된 id를 조용히 새 방으로 바꾸면 이력이 갈라지므로 서버가 임의로 고치지 않는다.
7. **문서: 취소 확인 시점 정의(닷 요청)** — 워커가 `cancel_requested_at`을 보는 지점(클레임 직후 · context 조립 뒤 · 호출 직후 · 저장 직전 가드)과 "그 사이에 들어온 취소는 어느 쪽으로 귀결되는가"를 `docs/ARCHITECTURE.md`·`docs/API.md`에 한 표로 못박는다. 지금은 코드 주석과 API.md "실행 중 취소"가 부분적으로만 말한다(취소 접수 시각과 실제 차단 시점의 관계, 호출 도중 취소는 막지 못한다는 한계).
8. **문서: `action_mismatch`에서 토큰을 지우지 않는 이유(닷 요청)** — `/run`의 expectedActionHash 불일치·approved_hash 불일치는 409지만 토큰을 보존한다. "서버가 앱의 승인을 대신 버리지 않는다 / 앱이 새로 조회해 다시 승인하면 보존된 토큰 대신 새 토큰으로 실행한다"는 근거를 `docs/CONTRACT-ALIGNMENT.md`에 계약 문장으로 적는다(DECISIONS 8에 요약만 있음).
9. **문서: run~execute 사이 payload 불변을 코드가 보장한다는 근거(닷 요청)** — `/run` 마지막 UPDATE의 WHERE(`approved_hash = ? AND request_id/conversation_id/title/payload 동일 AND approval_expires_at > ?`)와 rowcount 0 처리, 그리고 그 뒤 워커가 읽는 시점의 남은 창(claim 자체는 payload를 다시 대조하지 않는다 — running에 있다는 것이 승인된 그 내용이라는 전제)을 `docs/ARCHITECTURE.md`에 적는다. 필요하면 claim SQL에도 payload 해시 조건을 넣는 후속을 검토.
10. **`/v1`의 외부 provider 거절 코드 통일 여부** — v0.3.0에서 닷 회신으로 **통일하지 않는 것으로 확정**(아래 완료 참고). `/api/chat` 400 `external_not_allowed`, `/v1`·`providers.choose()` 403 유지.
11. **대화방 소유권의 한계 명문화** — 지금 소유권은 단일 토큰 기준이라 "토큰이 바뀐 요청·다른 기기"만 막는다. 다중 사용자(사람별 계정·토큰 회전·초대 공유 방)는 범위 밖으로 남겼고, 필요해지면 `conversations.owner` 위에 사용자 테이블·권한을 얹어야 한다(docs/API.md §7에 범위 밖으로 적음).
12. **타임아웃 후 남은 호출 추적** — 타임아웃으로 응답 대기를 포기한 호출은 데몬 스레드에서 계속될 수 있고, 그 뒤에 시작하는 호출과 겹칠 수 있다(동시 상한 1은 "시작"만 직렬화한다). 지금은 `evidence.timedOutAt`으로 사실만 남긴다. 실제 중단(요청 취소·keepalive)은 미착수 1과 같이 본다.

## 사용자 맥/폰 필요 (코드 쪽 준비만)

- 실제 Ollama 추론·모델 교체 시 인격 유지 확인
- Open WebUI 연결(`http://host.docker.internal:8000/v1`)과 스트리밍 체감. **`ENABLE_FORWARD_USER_INFO_HEADERS=true`를 켜야** Open WebUI가 `X-OpenWebUI-Chat-Id`를 보내 대화별 방이 유지된다(안 켜면 턴마다 새 방 — 대화는 되지만 우리 DB 이력이 한 턴씩만 남는다).
- APK 설치 후 앱 종료 상태에서 큐 보존 확인

## 닷에게 넘길 것

- **v0.3.0 계약(PR #8 검토 반영)**:
  ①`/run`의 409가 둘로 갈렸다 — `action_mismatch`(앱이 낡은 해시, **토큰 살아 있음**, 응답의 `actionHash`로 화면 갱신 후 같은 토큰으로 재실행) vs `payload_changed`(**승인 뒤 서버 내용이 바뀜 — 승인 무효**, 다시 읽고 **사용자에게 다시 승인**받아야 한다). 앱은 두 코드를 다르게 보여 줘야 한다.
  ②대화방: 같은 id로 다른 소유자가 오면 400 `conversation_owner_mismatch`. 헤더 없이 온 요청은 `x_haru.conversationSource="server_new"`(구 `generated`) + `contextContinued=false` — "이어졌다"로 표시하지 말 것.
  ③타임아웃: `errorCode=provider_timeout`, `result=null`, 문구에 "응답 대기가 끝났을 뿐 모델 호출이 실제로 중단됐다고 보장할 수 없습니다. 자동 재실행하지 않았습니다". 같은 requestId 재전송은 409 `request_after_timeout` — 원터치 재실행 버튼을 두지 말고 새 requestId로 새 작업을 만든다.
  ④`evidence_write_failed`(모델 미호출) / `evidence_incomplete`(`state=done`인데 관측 기록 불완전 — **결과는 유효**) / `orphan_running_no_approval`(승인 없이 running이던 행 정리).
  ⑤로컬 모델 주소가 loopback이 아니면 400 `local_endpoint_not_loopback`, `/api/health`의 `policy.localEndpointOk`로 진단.
- **PR 트리 확인 결과(2026-12-05)**: `personal-agent/app/js/api.js`(`approveAndRun`)는 이미 `/run` body에 `expectedActionHash: result.actionHash`를 보낸다(원격 커밋 b855b63, 68행). 로컬 `output/app/personal-agent/app/js/api.js`만 낡아 토큰만 보낸다 — 앱 코드는 고치지 않았다(수정 금지 범위).
- **v0.2.0 계약(커밋 5a9e468)**: ①`/run` body에 `expectedActionHash`를 함께 보낸다 — 다르면 409 `action_mismatch`이고 **토큰은 지워지지 않으니** 작업을 다시 읽어 새 해시로 다시 승인한다 ②만료 시각을 읽을 수 없는 승인은 fail-closed로 거부된다(409 `approval_expired` "확인할 수 없어") — 화면은 재승인 안내 ③`evidence`는 API에 나오지 않는다(내부 관측용) ④`/api/chat`에서 외부 provider를 직접 고르면 400 `external_not_allowed`(HARU_ALLOW_EXTERNAL은 개발·검수 전용).
- `app/**`의 승인 화면·실행 중 화면에 "취소" 버튼 추가 — 서버 `POST /api/jobs/{id}/cancel` 준비됨(v0.1.8): pending_approval은 즉시 failed, running은 200 접수 + `cancelRequestedAt`(폴링해 failed가 되면 `error` 표시)
- actionHash를 앱이 직접 계산하는지 확인(서버가 payload를 해시에 넣으면 정의가 바뀐다)
- `failed` 화면에서 `errorCode`를 함께 보여 줄 것 — `recovery_unknown_result`·`recovery_cancelled`면 "결과가 반영됐을 수 있으니 새로 실행 전에 확인" 안내를 띄우고, 원터치 "다시 실행" 버튼을 두지 않는다(이중 실행 방지). `approval_expired`는 재승인 안내.
- `/v1`을 직접 부르는 화면이 생기면 응답 헤더 `X-Haru-Conversation`(또는 본문 `conversationId`)을 다음 요청 헤더에 넣어야 같은 방이 유지된다(v0.1.9).

## 완료

- **v0.3.0 승인 해시 3자 판정** — 완료(커밋 feat). (i) `payload_changed`(승인 무효화) / (ii) `action_mismatch`(토큰 보존 + 현재 actionHash 반환) / (iii) 실행. 읽기·판정·UPDATE는 `BEGIN IMMEDIATE` 한 트랜잭션(다른 연결 쓰기 잠금 검사 포함). 검사 15종(smoke 23).
- **v0.3.0 대화방 소유권** — 완료(커밋 feat). `conversations.owner` + 같은 id 다른 소유자 400 `conversation_owner_mismatch`(이력 조회 포함), 옛 방은 첫 접근에 채움, 헤더 없음은 `conversationSource=server_new`·`contextContinued=false`. 단일 사용자 토큰만 지원한다는 점을 docs/API.md에 명시. 검사 8종(smoke 24).
- **v0.3.0 타임아웃·동시 호출·자동 재시도** — 완료(커밋 feat). `provider_timeout` + `result NULL` + `evidence.status=started`·`timedOutAt`, 문구에 "중단 보장 없음·자동 재실행 안 함", `MAX_CONCURRENT_CALLS=1`(세마포어로 시작 직렬화), 같은 requestId 재요청 409 `request_after_timeout`, 새 requestId만 허용. 검사 9종(smoke 25).
- **v0.3.0 증거 기록 실패 fail-closed** — 완료(커밋 feat). 호출 전 기록 실패 → 모델 미호출·`evidence_write_failed`, 호출 뒤 갱신 실패 → `result` 보존·`evidence_incomplete`. DB 트리거로 실패를 주입해 검사(TRIGGER 기반). 검사 6종(smoke 25).
- **v0.3.0 로컬 provider URL 제한** — 완료(커밋 feat). `providers.ollama_host()`·`research_url()`이 loopback(127.0.0.1·::1·localhost) 또는 `HARU_LOCAL_ENDPOINTS`만 받고, 아니면 400 `local_endpoint_not_loopback`. `/api/health`에 `policy.localEndpointOk`·`localEndpointIssues`. 검사 7종(smoke 26).
- **v0.3.0 NULL의 두 얼굴** — 완료(커밋 feat). `approval_consumed_at` 추가, `running` + NULL은 워커가 집기 전에 `failed` + `orphan_running_no_approval`(모델 미호출), 옛 행은 approved_at으로 구제, `/api/health`의 `db.orphanRunning`. 검사 8종(smoke 27).
- **`/v1` 외부 provider 거절 코드 통일** — **하지 않기로 확정**(닷 회신 2026-12-05). `/api/chat` 400 `external_not_allowed`, `/v1`·`providers.choose()` 403을 유지한다. 장기적으로는 403이 정책상 적절하다는 판단을 DECISIONS 17에 남겼다.
- **제품 저장소 정리(닷 지적)** — 완료. `git rm docs/claude-review-brief.txt docs/claude-review-result.json docs/claude_once.py`.
  옮긴 위치: **`/workspace/output/ai-bus/haru-claude-review/claude-review-brief.txt` · `claude-review-result.json` · `claude_once.py`**(파일 보존, 키·개인정보 없음 확인 — `docs/claude_once.py`는 `/workspace/ai-hub`의 config에서 키를 읽을 뿐 키를 담고 있지 않았다). 연구·API 실행 파일은 제품 경로에 두지 않는다.
- **승인 만료 fail-closed** — 완료(커밋 5a9e468). `approval_expires_at`이 NULL·빈 값·손상이면 만료로 보고 `/run` 409 `approval_expired`(토큰·만료 시각 정리, state 유지, 문구는 "확인할 수 없어"). 승인 기록 없는 작업은 미승인 409에서 끝나 영향 없음. **running 행의 워커 안전망은 값이 있을 때만** 판정 — `/run`이 만료 시각을 지우므로 정상 running 행은 NULL이고, 여기서 NULL을 만료로 보면 모든 작업이 막힌다. 검사 23종(smoke 19).
- **`/run`의 `expectedActionHash` 명시 계약** — 완료(커밋 5a9e468). 있으면 현재 actionHash와 `hmac.compare_digest` 대조, 불일치 409 `action_mismatch`(토큰 보존), 64자 hex 아님 400 `invalid_action_hash`(토큰 확인 뒤), 미전송은 기존 동작. 검사 15종(smoke 20).
- **A-11 증거 보존 방식 교체** — 완료(커밋 5a9e468). 닷 지적 수용: 응답 원문을 저장하지 않고 `jobs.evidence`에 callId·status·provider·model·시각 3종·requestChars·responseChars·responseSha256·promptSha256만 JSON으로 남긴다. 호출 전 status=started 선기록(크래시 시 "호출은 시작됨" 증거), 호출 뒤 취소는 status=cancelled + 응답 해시. API 응답 비노출, migrate에 컬럼 추가. 검사 21종(smoke 21).
- **외부 provider 차단을 제품 기본값으로 고정** — 완료(커밋 5a9e468). `/api/chat`에서 외부 직접 선택은 400 `external_not_allowed`, `HARU_ALLOW_EXTERNAL`은 개발·검수 전용으로 코드·문서에 명시, `auto`는 플래그와 무관하게 로컬 고정(로컬 없으면 503), 외부 실패 시 폴백 없음, 작업(payload.provider)도 로컬 대체 없이 정책 오류로 failed. 검사 13종(smoke 22). `/v1`은 기존 403 `policy_blocked` 유지(미착수 10).
- **/v1 대화방 id 충돌 · 만료·재시작 복구 문구**(백로그 2·3) — 완료(커밋 00bf851). 방 id는 `X-Haru-Conversation` 헤더 → `X-OpenWebUI-Chat-Id`(Open WebUI) → 서버 발급(`conv_<16hex>`) 순서로 정하고, 확정 id를 응답 헤더·본문으로 돌려준다(SSE도 헤더 먼저, 청크에도 실음). 첫 발화 해시 시드 제거. 헤더 형식 위반은 400 `invalid_conversation_id`. 실패에는 `errorCode`(`recovery_unknown_result`·`recovery_cancelled`·`approval_expired`·`cancelled`)를 붙이고 복구 문구를 "새로 실행 전에 결과부터 확인"으로 정리. smoke 474·e2e 64·verify_frontend 31 통과.
- **A-11 실행 중 취소** — 완료(커밋 48a3f13). `jobs.cancel_requested_at`을 두고 워커가 모델 호출 전·후에 확인해 결과를 반영하지 않고 `failed`(자동 재실행 없음), `POST /api/jobs/{id}/cancel`은 running에 200 접수. smoke 438·e2e 64·verify_frontend 31 통과.
