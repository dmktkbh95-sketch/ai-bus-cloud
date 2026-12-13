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
12. **타임아웃 후 남은 호출 추적** — v0.4.0에서 부분 완료(아래 완료 참고): 슬롯을 실제 스레드 종료까지 유지, `callsInFlight`·`slotsHeld`·`jobsWaitingSlot` 노출, 늦은 결과는 evidence에만(`lateResultAt`·`lateResponseHmac`), 회차(`attempt`)로 귀속. 실제 중단(요청 취소·keepalive)은 미착수 1과 같이 본다.
13. **스트리밍 응답의 전체 시간 상한** — `urlopen(timeout=)`은 소켓 작업 하나의 타임아웃이다. 서버가 바이트를 계속 흘리면(`keepalive`·긴 생성) 호출 스레드는 소켓 타임아웃 안에서도 오래 살 수 있다. "마지막 바이트 이후 N초"식 전체 상한과 청크 단위 취소 확인을 넣는다(미착수 1·2와 한 묶음). 완료 신호 없이 끝난 스트림의 처리(fail-closed)는 v0.4.2에서 했다 — 여기서 남은 것은 **시간 상한**이다.
14. **승인 상태 재조정(reconcile) 클라이언트 규칙** — 무효화 409는 best-effort다(DECISIONS 20). 앱이 시작·재접속 때 `GET /api/jobs`로 `invalidatedReason`·`approvalToken` 부재를 확인해 승인 화면을 다시 그리는 규칙이 필요하다(닷 담당 범위).
15. **HMAC 키 회전 절차 문서·도구** — 지금은 `HARU_HMAC_VERSION`을 올려 "회전 뒤 과거 증거는 검증 불가"로 둔다. 회전 전후 evidence를 비교해야 할 필요가 생기면 이중 기록(구·신 키) 기간을 두는 방식을 검토한다(지금은 하지 않기로 — DECISIONS 19).
16. **토큰 기반 컨텍스트 예산** — 지금 상한은 `MAX_MESSAGE=4000`자·`MAX_HISTORY=20`건이라 토큰 상한이 아니다(DECISIONS 40). 로컬 모델별 컨텍스트 창을 알고 있다면 ①모델별 창 조회(ollama `/api/show`) ②프롬프트 토큰 추정·절단 정책(무엇을 먼저 버릴지)을 정해 구현한다. 절단해서 버린 이력을 사용자에게 보이게 할지도 같이 정한다.
17. **완료 신호를 보내지 않는 OpenAI 호환 서버 대응** — v0.4.2는 `[DONE]`을 완료의 유일한 증거로 본다. 사내 프록시·중계 서버 중 `[DONE]` 없이 소켓만 닫는 곳이 있으면 그런 서버는 실패한다. 필요해지면 `finish_reason`이 있는 마지막 청크를 대체 완료 신호로 인정하는 옵션(`HARU_STREAM_DONE_FALLBACK` 같은)을 검토한다 — 단, 절단과 구분할 수 있을 때만.
18. **스트리밍 부분 응답의 증거 기록** — 스트리밍 경로(`/v1`)는 evidence를 남기지 않는다. 끊긴 턴의 조각 수·길이를 남기려면 `/v1` 응답에도 호출 단위 관측(로그·메트릭)을 붙여야 한다. 지금은 오류 문구의 수치가 유일한 흔적이다.

## 사용자 맥/폰 필요 (코드 쪽 준비만)

- 실제 Ollama 추론·모델 교체 시 인격 유지 확인
- Open WebUI 연결(`http://host.docker.internal:8000/v1`)과 스트리밍 체감. **`ENABLE_FORWARD_USER_INFO_HEADERS=true`를 켜야** Open WebUI가 `X-OpenWebUI-Chat-Id`를 보내 대화별 방이 유지된다(안 켜면 턴마다 새 방 — 대화는 되지만 우리 DB 이력이 한 턴씩만 남는다).
- APK 설치 후 앱 종료 상태에서 큐 보존 확인

## 닷에게 넘길 것

- **v0.4.2 계약(변경점만)** — 앱이 알아야 하는 것:
  ①`/v1` 스트림이 **완료 신호 없이 끊기면** 이제 성공이 아니다: 오류 프레임 `code=stream_ended_before_done`이 오고 **`finish_reason: "stop"` 청크가 없다**. 앱은 "stop이 없으면 잘린 응답"으로 보여 주고 이력에 확정하지 않는다([DONE]이 와도 완료가 아니다).
  ②`failed` 코드 `timed_out_after_cancel` 추가 — 사용자가 취소한 작업인데 마감 직전에 타임아웃이 겹친 경우다. 취소 화면 문구를 쓰고, 타임아웃 사실은 함께 안내한다(`sideEffectUnknown: true` — 재실행 전 결과 확인).
  ③`/api/chat`의 로컬 모델 오류가 `code`로 구분된다: `local_model_unreachable`(ollama를 켜라) / `model_not_installed`(모델을 받아라). 문구 해석 없이 분기할 수 있다.
  ④스트리밍 중간 오류 프레임의 `code`가 구체화됐다(`stream_ended_before_done` 등). 기존 `upstream_error`는 예상 밖 예외에만 남는다.

- **v0.4.1 계약(변경점만)**:
  ①`/run`의 409에 `code=approval_race`가 하나 더 생겼다 — 무효화 CAS가 3회 연속 0행(승인·내용이 계속 바뀜)일 때다. 문구 "승인 상태가 계속 바뀌고 있어요. 잠시 뒤 다시 확인해 주세요."이고 **승인은 무효가 아니다(토큰 보존)** — `payload_changed`(재승인 필요)와 구분해 보여 준다.
  ②슬롯을 기다리는 중 취소된 작업은 이제 모델을 부르지 않고 `failed` + `errorCode=cancelled`(문구 `실행 전에 취소되어 모델을 호출하지 않았어요.`)로 끝난다 — 앱은 이미 `cancelled`를 다룬다.
  ③옛 running 행 구제(`approved_at` → `approval_consumed_at`)는 **기본 꺼짐**. 앱 동작 변화는 없지만, `orphan_running_no_approval`로 정리되는 행이 늘 수 있다.
  ④키 파일 권한을 좁히지 못하면 `HARU_HMAC_STRICT=1`에서만 기동/실행이 실패한다(`EvidenceKeyError` → `evidence_write_failed`). 기본은 경고 후 계속.
- **이식 범위**: `guard/guarded_dispatch.py`는 원격 base 트리에 이미 존재 — 이식 불필요(닷 확인 19:45). 중복 복사하지 않는다.

- **v0.4.0 계약**:
  ①무효화 409는 응답보다 먼저 커밋된다. 그래서 그 409를 받지 못했을 수 있고, 나중에 같은 토큰으로 `/run`하면 **409 `approval_invalidated`**(+`reason`·`invalidatedAt`)가 온다 — "미승인"과 구분해 보여 주고 다시 승인받는다. `GET /api/jobs/{id}`의 `invalidatedReason`·`invalidatedAt`으로도 확인 가능.
  ②작업 객체에 `attempt`(실행 회차)·`sideEffectUnknown`(bool)이 추가됐다. `sideEffectUnknown: true`(provider_timeout)면 "외부 효과가 이미 일어났을 수 있다"를 강하게 안내하고 원터치 재실행을 두지 않는다.
  ③`failed` 코드 `slot_timeout`(모델 미호출 — 앞선 호출이 안 끝나 시작 못 함). 새 requestId로 새 작업만.
  ④로컬 모델 3xx는 `502 code=local_endpoint_redirected`(프록시·리다이렉트 차단). 앱은 "로컬 모델 주소를 확인하라"로 보여 준다.
  ⑤`/api/health`의 `worker.callsInFlight`·`slotsHeld`·`jobsWaitingSlot`로 "타임아웃으로 실패했지만 호출은 진행 중"을 관측할 수 있다(개발·진단 화면에만).
  ⑥evidence는 키드 HMAC(`promptHmac`·`responseHmac`·`hmacVersion`, 30일 보존) — API에 나오지 않는다는 점은 그대로다.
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

- **v0.4.2 스트리밍 완료 신호 fail-closed** — 완료(커밋 feat). `providers.stream_chat`이 `done: true`/`[DONE]`을 실제로 받았을 때만 `done`을 내고, 없이 끝나면 `ProviderError(502, code=stream_ended_before_done)`(부분 조각 수·길이는 메타로만). 완료 뒤 데이터는 무시. `/v1`은 오류 뒤 `finish_reason=stop` 미전송 + 오류 프레임에 구체 code. 검사 10종(smoke 34) + AT-03·AT-06.
- **v0.4.2 워커 실패 경로의 취소 우선** — 완료(커밋 feat). `_finish`의 실패 UPDATE에 `cancel_requested_at IS NULL`을 걸고 0행이면 취소 조건으로 재실행 → `cancelled` / `timed_out_after_cancel`(evidence에 `timedOutAt`·`status: cancelled`). 실행 전 취소 문구는 유지(`marking_cancel`), 성공 경로 불변. `sideEffectUnknown`·`request_after_timeout`도 새 코드에 적용. 검사 8종(smoke 34).
- **v0.4.2 로컬 모델 오류 코드** — 완료(커밋 feat). `/api/chat`에 `local_model_unreachable`·`model_not_installed`(503). 검사 2종(AT-01) + smoke 기존 문구 검사 유지.
- **v0.4.2 수용 테스트 AT-01~AT-07** — 완료(커밋 test). `tests/acceptance_loopback.py` 신설 — 실제 서버 프로세스 + 루프백 가짜 Ollama(NDJSON·인위적 지연·완료 신호 없는 절단·모델 404·제공자 500·컨텍스트 400). 36개 확인. 스트리밍 시간은 가짜 지연임을 출력에 명시.

- **v0.4.1 클로드 검수 7건** — 완료(커밋 feat). ①`_record_started_evidence`가 **0행이면 False**(모델 미호출, 사유 로그) ②슬롯 획득 직후 취소 재확인 + started UPDATE에 `cancel_requested_at IS NULL`을 같은 문장으로(둘 다) ③`gave_up` 판정과 호출 스레드 종료를 같은 락으로(늦은 결과 유실 없음) ④키 파일을 임시 파일 + `os.link`로 원자 생성(빈 파일 읽기 없음) ⑤보존 정리를 `datetime()` 정규화로(형식 혼재 시 하루 일찍 삭제 없음 — **`finished_at` 있는 행만 보는 대안은 쓰지 않았다**: `finished_at`이 빈 옛 종료 행이 무기한 남아 삭제 정책이 무의미해진다. 정규화 비교가 더 정확하고 대상도 넓다) ⑥CAS 3회 실패는 `payload_changed` 대신 `approval_race`(토큰 보존) ⑦health GET(`_get_json`)은 로컬 주소에만(아니면 요청 없이 `local_endpoint_not_loopback`). 검사 23종(smoke 33), 수정 전 코드에서 각 항목 검사가 실패하는 것도 확인.
- **v0.4.1 닷 재감사 2건** — 완료(커밋 feat). ①옛 running 행 구제는 **기본 OFF**(`HARU_LEGACY_RESCUE=1`일 때만, 켜도 `attempt=0` 한정) — 기본은 전부 `failed` + `orphan_running_no_approval`(모델 미호출). 기존 검사 (a)는 env를 켠 상태로 유지하고, env 미설정 시 같은 행이 failed가 되는 검사를 추가했다. ②키 파일 권한을 0600으로 좁히지 못하면 경고(기본) / `HARU_HMAC_STRICT=1`이면 `EvidenceKeyError`(fail-closed) / 새로 만드는 키는 항상 fail-closed. 검사 6종(⑦(a0)·env 활성·P1-4b 3종 + 기본값 확인).
- **v0.4.1 문서 보강** — `claim_conversation`이 먼저 만드는 빈 방 행이 요청 실패 시에도 남는 것은 의도된 trade-off로 DECISIONS 25에 명시(경쟁을 닫는 대신 빈 방, 방 목록에서 메시지 0인 방은 거를 것).

- **v0.4.0 대화방 소유권 등록 경쟁·토큰 교체** — 완료(커밋 feat). `claim_conversation`이 `INSERT … ON CONFLICT(id) DO NOTHING`으로 방을 먼저 만들고(동시 첫 요청에서 한 쪽만 `new`), 진 쪽은 400 `conversation_owner_mismatch`. 토큰 교체는 `HARU_TOKEN_PREVIOUS`로 기동하면 `migrate_conversation_owners`가 옛 소유자를 새 토큰 값으로 옮긴다(멱등). 검사 8종(smoke 32).
- **v0.4.0 옛 행 구제 조건 한정** — 완료(커밋 feat). `sweep_orphan_running`의 `approved_at → approval_consumed_at` 구제는 `attempt = 0`인 행만. `attempt > 0` + consumed NULL은 failed(`orphan_running_no_approval`). 검사 2종(smoke 29).
- **v0.4.0 무효화 커밋 회귀 테스트** — 닷 지적(무효화가 예외로 롤백)은 실제 코드가 이미 `commit()`을 부르고 있어 새 구현 없이, 409 뒤 **새 DB 연결**에서 토큰·approved_hash·만료 NULL과 invalidated_reason이 보이는지로 고정했다(`test_payload_changed_invalidation_survives_new_connection`, smoke 28).

- **v0.4.0 승인 무효화의 커밋 분리·CAS·사유** — 완료(커밋 feat). 무효화는 판정 트랜잭션을 끝낸 뒤 자기 트랜잭션에서 `UPDATE`+`COMMIT`을 먼저 하고 그 뒤 409 `payload_changed`를 만든다(응답 직렬화가 실패해도 무효화 유지 — 검사로 고정). CAS(`COALESCE(approved_hash,'')=? AND state='pending_approval'`)로 새 승인을 건드리지 않고, 0행이면 최신 행으로 재판정. `invalidated_reason`·`invalidated_at` 기록, 토큰 없는 `/run`은 409 `approval_invalidated`(+`reason`), 작업 객체에 `invalidatedReason`·`invalidatedAt`. 정상 경로는 `BEGIN IMMEDIATE` 한 트랜잭션 유지(SQL 추적으로 고정). 검사 17종(smoke 28).
- **v0.4.0 슬롯을 실제 호출 종료까지 유지 + 교착 방지** — 완료(커밋 feat). 슬롯 반납은 호출 스레드의 finally. 대기 상한 `HARU_SLOT_WAIT`(기본 300초) 초과 → `failed` + `slot_timeout`(모델 미호출). health에 `callsInFlight`·`slotsHeld`·`jobsWaitingSlot`·`slotWait`, 타임아웃 로그에 진행 중 호출 수. provider 호출에는 항상 유한한 소켓 타임아웃(`HARU_PROVIDER_TIMEOUT`). 검사 13종(smoke 29).
- **v0.4.0 늦은 결과 귀속(attempt)** — 완료(커밋 feat). `jobs.attempt`(+1 on run), 모든 evidence UPDATE에 `WHERE id=? AND attempt=?`, 불일치면 드롭+로그. 늦은 결과는 `lateResultAt`·`lateResponseChars`·`lateResponseHmac`만(`lateResponseSha256` 대신 HMAC — DECISIONS 22). `sideEffectUnknown` 표시. 검사 9종(smoke 29).
- **v0.4.0 로컬 호출 프록시·리다이렉트 차단** — 완료(커밋 feat). 로컬(ollama·연구) 호출은 `ProxyHandler({})`(환경 프록시 무시) + 리다이렉트 핸들러 비활성 opener. 3xx는 `code=local_endpoint_redirected`로 실패. loopback 판정 유지. 검사 8종(smoke 30).
- **v0.4.0 evidence 키드 HMAC·보존 정리** — 완료(커밋 feat). `HARU_HMAC_KEY`/`server/data/.hmac-key`(0600, 32바이트 생성), `hmacVersion` 기록, `promptHmac`·`responseHmac`으로 교체(sha256 필드 제거), `sweep_evidence`가 30일 지난 종료 작업의 evidence만 NULL로(기동 시 실행). 검사 13종(smoke 31).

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

## 2026-12-05 21:07 AI 팀 후보 (검증 전)
- [후보] 승인 토큰 단언 기준을 `approval_token_hash IS NULL`로 (Gemini DOCS-12) — 토큰을 항상 NULL로 두면 "토큰 삭제" 단언 12개가 무조건 참이 되는 구멍.
- [후보] TTL을 서버 `job_actions.risk`로 5분/30분 판정, payload는 하향만 허용 + `HARU_APPROVAL_TTL_SEC` 개발 오버라이드 (Gemini DOCS-12).
- [후보] 취소·타임아웃 경합 pytest 12개 이름/단언 (Groq TESTS-10).
