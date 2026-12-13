# PR #5 → #8 이식 계획서

> 대상: `dmktkbh95-sketch/ai-bus-cloud` PR #5 (`haru-v1-approval-backend`, head `be402cee2bf5bba5528b9484248723b11ab13d1c`)
> 수용: `personal-agent` v0.3.0 정본(HEAD `f174e8c`) → v0.4.0 작업 중인 트리
> 작성일: 2026-12-05 · 성격: **계획서(코드 변경 없음)**
> 이 문서 외에 `server/**` · `tests/**` · `app/**`는 수정하지 않았다.

---

## 0. 결론 요약

| # | 이식 항목 | 판정 | 한 줄 이유 |
|---|---|---|---|
| 1 | 모델 제안의 신뢰 근거 검증(`parse_and_guard` → `route`) | **변형 이식** | guard 모듈은 그대로 가져오되, #8에는 아직 "실행 핸들러"가 없으므로 **관찰(감사) 경로로만** 붙인다 |
| 2 | 승인 토큰 해시 저장 + 사용자 바인딩 | **변형 이식** | 토큰은 해시로 저장하되, PR의 `HARU_TOKEN` 필수 조건은 버리고 #8의 `conversation_owner()`를 주체로 쓴다 |
| 3 | 내부 일정 등록·취소 + `GET /api/schedules` | **변형 이식** | `job_actions`·`local_schedules` 신설은 그대로, PR의 "queued + action = pending_approval 뷰" 방식은 버린다( #8은 실제 상태) |
| 4 | 승인 소비와 DB 변경의 원자적 처리 | **변형 이식** | 한 트랜잭션 원칙은 그대로, 실행 위치를 워커가 아니라 `/run` 안으로 옮긴다(아래 3.4) |
| 5 | 엄격한 외부 API 차단(`HARU_ALLOW_EXTERNAL` 무효화) | **그대로 이식** | 코드 변경은 4줄 수준, 대신 기존 검사 8개를 반대로 바꿔야 한다 |
| – | 위험도별 승인 TTL(30분/5분) | **신규 설계** | PR은 300초 고정, #8은 1800초 고정 — 둘 다 아니다(4장) |

가장 중요한 판단 두 가지:

1. **#8은 승인이 모델 호출보다 앞선다.** PR #5는 "모델이 낸 제안을 서버가 검증해 승인 대기에 올리고 → 사용자가 승인 → 실행"이지만, #8의 `pending_approval`은 *모델을 아직 부르지 않은 작업*이다. 그래서 PR의 `stage_action()`을 문자 그대로 옮기면 **제안이 존재할 수 없는 시점에 제안을 요구**하게 된다(3.1·9.1).
2. **guard는 지금 그대로는 운영에서 절대 `confirm`에 도달하지 못한다.** `route()`가 `abstain_prob`·`calibrated_threshold`(보정값)를 요구하는데, 이 값을 만들어 내는 생산 경로가 없다. PR 본문도 "the trusted worker still needs … calibrated confidence"라고 인정한다. 따라서 1·3번을 이식해도 **일정 등록은 테스트에서만 도달 가능**하고, 이 사실을 문서·검사에 명시해야 한다.

---

## 1. 읽은 범위와 스냅샷

### 1.1 PR #5 메타 (REST API로 읽음)

```
number          5
title           HARU: server-enforced one-use approval for local actions
state           open (미병합)
base            personal-agent-v1 @ 08163102e752fd7172f507a2569d45cb3b5a501b
head            haru-v1-approval-backend @ be402cee2bf5bba5528b9484248723b11ab13d1c
commits         2개
  1ec85ebe8ab781d104d0e77a18b0d5624d4183b2  2026-12-05T08:39:13Z  Add guarded one-use approval for HARU local schedules
  be402cee2bf5bba5528b9484248723b11ab13d1c  2026-12-05T08:43:41Z  Keep HARU runtime local-only regardless of legacy API settings
files           10개 (+521 / −37)
```

변경 파일 전부:

| 파일 | 상태 | +/− |
|---|---|---|
| `personal-agent/docs/API.md` | M | +21 −3 |
| `personal-agent/docs/APPROVAL_GATE_V1.md` | A | +48 |
| `personal-agent/server/app.py` | M | +70 −1 |
| `personal-agent/server/approvals.py` | A | +116 |
| `personal-agent/server/jobs.py` | M | +33 −13 |
| `personal-agent/server/providers.py` | M | +8 −12 |
| `personal-agent/server/schema.sql` | M | +27 |
| `personal-agent/tests/run_client_contract.py` | M | +3 −1 |
| `personal-agent/tests/smoke_test.py` | M | +19 −7 |
| `personal-agent/tests/test_approval_server.py` | A | +176 |

**중요**: `personal-agent/guard/**`는 PR diff에 없다. `guard/guarded_dispatch.py`의 blob sha는 base(`0816310`)·PR head(`be402ce`)·닷 shadow 커밋(`12a9336`) **모두 `f00610cbbe…`로 동일**하다. 즉 guard는 `personal-agent-v1` 계보에 원래 있던 파일이고, #8(v0.3.0 재작성 계보)에는 **없다**. 이식 대상은 "PR이 수정한 것"이 아니라 "PR이 의존하는 것"이다.

### 1.2 닷의 shadow-guard 커밋

```
12a9336de87465fac08d4dc407ea1cf1f01acb7f  2026-12-05T08:41:08Z
HARU: connect guarded action preview to the real chat server
parent 08163102e752fd7172f507a2569d45cb3b5a501b  (= PR #5의 base와 같은 커밋)
files  +1 guard/__init__.py · +51 server/action_preview.py · app.py +9 −2 · +105 tests/test_chat_action_preview.py
```

PR 브랜치와 shadow 브랜치는 같은 base에서 갈라졌다(`git compare` 기준 3 ahead / 2 behind). **PR #5 트리에는 `server/action_preview.py`가 없다.** 1번 항목은 두 커밋을 합쳐 읽어야 한다: 검증기(guard)는 PR이 쓰고, **서버 쪽 신뢰 문맥 조립 방법**은 shadow 커밋이 보여 준다.

### 1.3 #8 정본 스냅샷

읽은 시점: 2026-12-05 19:1x (KST). **다른 서브에이전트가 v0.4.0으로 `server/**`를 고치는 중**이었다.

```
HEAD      f174e8c  (v0.3.0)
작업 트리 수정 중:
  M server/app.py  M server/jobs.py  M server/providers.py  M server/schema.sql  M server/worker.py  M tests/smoke_test.py
  ?? server/evidence.py  ?? scripts/
VERSION   '0.4.0'  (작업 트리 app.py:86 — HEAD에서는 0.3.0)
```

그래서 이 문서의 #8 줄 번호는 **내가 읽은 19:1x 작업 트리 기준**이고, v0.4.0이 커밋되면 밀린다. 줄 번호는 위치를 빨리 찾기 위한 것이고, **검사의 정본은 줄 번호가 아니라 검사 이름(`check('…')`의 문자열)** 이다. 함수도 이름으로 찾을 것.

검증 기준선(내가 이 환경에서 실제로 돌린 값):

| 스위트 | 기준(v0.3.0 = HEAD `f174e8c`) | 비고 |
|---|---|---|
| `tests/smoke_test.py` | **전부 통과 (601개 확인)** | `git archive f174e8c`로 꺼낸 트리에서 실행 |
| `tests/e2e_demo.py` | **전부 통과 (64개 확인)** | 동일 |
| `tests/verify_frontend.py` | **전부 통과 (31개 확인)** | 동일 |
| `tests/run_client_contract.py` / `tests/*.mjs` | **실행 불가** | 이 환경에 `node` 없음 (`node: not found`) |
| `guard/test_guard_integration.py` (PR 원본) | **13 tests OK** | `cwd=guard`, `python3 -B -m unittest` |

참고: v0.4.0 작업 트리 스냅샷은 `tests/smoke_test.py` **659개 중 1개 실패**(`④-2 무효화 UPDATE는 별도 트랜잭션(BEGIN 2개·ROLLBACK 뒤)에서 커밋된다`). 그 실패는 **다른 서브에이전트의 진행 중 작업**에서 나온 것이고 이 계획의 근거로 쓰지 않았다. 이식 착수 시점의 기준선은 601이다.

### 1.4 읽지 못한 파일

- PR 트리의 `app/js/*`(api.js·main.js·agent.js)는 **읽었다**(뷰어 계약 확인용). 다만 #8의 `app/**`는 v0.3.0 이후 별도 계보라 **화면 쪽 영향은 검증하지 못했다** — `[미확인]`.
- PR의 `tests/client_contract.mjs`, `tests/approval_contract.mjs`는 읽었으나 **실행하지 못했다**(node 없음). PR이 주장하는 "21/21"은 재현 불가 `[미확인]`.
- PR의 `guard/split_audit.py`는 읽었고 `test_guard_integration.py`가 import하므로 함께 실행됐다(13/13). 별도 데이터 파일은 필요 없다.
- PR의 `server.py`(레거시 단일 파일 서버), `research/**`, `mobile/**`은 이식 대상이 아니므로 훑기만 했다.

---

## 2. 지금 #8 코드에서 대응하는 지점

| 역할 | #8 현재 위치 | 성격 |
|---|---|---|
| 작업 상태 | `server/jobs.py` `STATES = ('pending_approval','running','done','failed')`, `TRANSITIONS` (L104–110) | 실제 DB 상태값. `queued` 없음 |
| 승인 | `jobs.approve()` (L546–600), `jobs.run()` (L607–755) | jobs 테이블 컬럼 기반 |
| 승인 해시 | `jobs.action_hash(row)` (L355–377) | **행 전체(payload 포함)** 의 sha256 |
| 3자 판정 | `jobs.run()` 안 `approved_hash` / `client_hash` / `current_hash` | v0.3.0 계약 |
| 토큰 | `jobs.approval_token` **평문** 저장, `hmac.compare_digest(given, stored)` (L689) | 1회용, 30분 |
| TTL | `DEFAULT_APPROVAL_TTL_SEC = 1800`, `approval_ttl_sec()` (L116, L249–259) | 환경변수 하드 오버라이드 |
| 주체(actor) | `app.conversation_owner()` (app.py L460–471) | `token_<sha16>` 또는 `local` — **승인에 아직 안 씀** |
| 상태 API 우회 차단 | `jobs.set_state()` (L976–987) | pending→running 을 이미 409로 막고 `/run` 안내 |
| 워커 | `worker.claim()` `CLAIM_SQL`(L137–143) → `worker.process()` (L640–738) | running·approved_at 있는 작업만 집음. **부수효과 없음(모델 호출→result 저장)** |
| 고아 정리 | `jobs.sweep_orphan_running()` (L900), `count_orphan_running()` (L887) | `approval_consumed_at` NULL running → failed |
| 외부 차단 | `providers.external_allowed()` (L266–272) | `HARU_ALLOW_EXTERNAL` 로 **켜진다** |
| 표(table) | `persona·conversations·messages·memories·jobs` 5계열 | `job_actions`·`job_approvals`·`local_schedules` 없음 |
| FK | `schema.sql`에만 `PRAGMA foreign_keys=ON`, `app.connect()`에는 **없음** (L275–279) | 연결마다 꺼져 있음 → FK CASCADE 실효 없음 |

---

## 3. 기능별 이식안

### 3.1 모델 제안의 신뢰 근거 검증 (1번)

**PR #5 / shadow의 실제 위치**

- `personal-agent/guard/guarded_dispatch.py`
  - `CONTRACT` (L8–14): intent → (risk, 허용 slot·길이)
  - `TrustedContext` (L25–32): **호스트가 조립**, 모델 응답에서 역직렬화 금지
  - `parse_and_guard()` (L58–96)
  - `route()` (L102–119)
- `personal-agent/server/action_preview.py` (shadow 커밋) — `preview_model_reply()` (L16–51)

```python
# guard/guarded_dispatch.py L58-75 (발췌)
def parse_and_guard(raw_output):
    if not isinstance(raw_output, str) or len(raw_output) > 16_000:
        raise GuardError("invalid_model_output")
    try:
        doc = json.loads(raw_output, object_pairs_hook=_pairs, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as e:
        raise GuardError("invalid_json") from e
    if type(doc) is not dict or set(doc) != {"intent", "slots", "need_confirm", "abstain_reason"}:
        raise GuardError("schema_invalid")
    intent, slots, confirm, reason = (doc[k] for k in ("intent", "slots", "need_confirm", "abstain_reason"))
    if not isinstance(intent, str) or intent not in CONTRACT:
        raise GuardError("unknown_intent")
    ...
```

```python
# guard/guarded_dispatch.py L102-119 (전문)
def route(parsed, trusted):
    if parsed.intent == "abstain":
        return Decision("abstain", "model_abstain")
    risk, _ = CONTRACT[parsed.intent]
    if type(trusted) is not TrustedContext or trusted.condition_ok is not True:
        return Decision("abstain", "condition_not_verified", risk)
    if not _unit_value(trusted.abstain_prob) or not _unit_value(trusted.calibrated_threshold):
        return Decision("abstain", "confidence_not_calibrated", risk)
    if trusted.abstain_prob >= trusted.calibrated_threshold:
        return Decision("abstain", "model_uncertain", risk)
    if risk == "read" and trusted.has_evidence is not True:
        return Decision("abstain", "no_grounded_evidence", risk)
    if risk != "read" or parsed.need_confirm:
        return Decision("confirm", "requires_separate_approval", risk)
    if trusted.allow_auto_read is not True:
        return Decision("abstain", "auto_read_disabled", risk)
    return Decision("execute", "verified_local_read", risk)
```

shadow의 조립 방식(이식할 패턴):

```python
# server/action_preview.py L27-51 (발췌)
    requested = (user_message[len(MEMO_PREFIX):].strip()
                 if isinstance(user_message,str) and user_message.startswith(MEMO_PREFIX) else "")
    condition = (proposal.intent=="memo_search" and bool(requested)
                 and requested == proposal.slots["query"])
    evidence = False
    if condition and con is not None:
        row = con.execute("SELECT 1 FROM memories WHERE consent=1 AND scope='user' "
                          "AND body=? LIMIT 1", (requested,)).fetchone()
        evidence = row is not None
    trusted = TrustedContext(condition_ok=condition,has_evidence=evidence,
                             abstain_prob=None,calibrated_threshold=None,allow_auto_read=False)
    decision = route(proposal,trusted)
    if decision.action == "execute":
        action, reason = "abstain", "shadow_execution_disabled"   # 방어적 이중 잠금
    else:
        action, reason = decision.action, decision.reason
```

**#8과의 충돌**

1. `guard/` 패키지가 없다. #8의 모델 호출 경로는 두 곳이다: `app.Handler._handle_chat()`(동기)과 `worker.process()`(비동기 job). 어느 쪽에도 제안 파싱이 없다.
2. #8의 `SYSTEM_PROMPT`(providers.py L88~)는 JSON 제안을 요구하지 않는다 → 모델이 우연히 `{`로 시작하는 답을 하지 않는 한 `preview_model_reply()`는 `None`을 돌려준다. **즉 지금 프롬프트로는 관찰조차 거의 발화하지 않는다.**
3. #8의 `actionHash`는 "승인 전에 이미 계산 가능한 payload 해시"다. 제안은 "승인 뒤 모델이 낸다". 두 순서가 반대다(9.1).
4. shadow 테스트가 단언하는 계약(`/api/chat` 응답에 `actionPreview` 추가, `jobs` 0건)은 **#8의 601개 검사와 충돌하지 않는다**(응답 키 추가는 가산적, 11-b의 "모델 응답이 job을 만들지 않음"과 같은 방향).

**이식 방법**

- **가져올 코드**: `guard/guarded_dispatch.py`, `guard/__init__.py`, `guard/split_audit.py`, `guard/test_guard_integration.py` **4개 파일 그대로**. 이 환경에서 13/13 통과를 확인했고 외부 의존이 없다. `server/action_preview.py`는 이름만 `server/guard_audit.py`로 바꿔 가져오되 아래를 고친다.
- **새로 쓸 부분**
  - `guard_audit.audit_reply(reply, user_message, con)` → `dict|None`. `memories` 조회는 #8 스키마에서도 그대로 유효(`scope`·`consent` 컬럼 동일).
  - 호출 지점 2곳: `worker.process()`의 `_finish(...)` 직전(감사 결과를 **evidence JSON에 `guard` 키로** 저장, API 비노출), `_handle_chat()`의 `save_exchange` 직전(응답에 `actionPreview` 가산).
  - 어떤 경우에도 `jobs.create`/`jobs.approve`/`jobs.run`을 부르지 않는다. 11-b의 소스 스캔 검사(`'jobs.run' not in chat_body …`)를 깨지 않도록 **모듈 경계로 분리**한다.
- **버릴 부분**: `memo_search` 외 intent의 `condition_ok=True` 판정(근거를 서버가 만들 방법이 아직 없다), `external_send`의 모든 처리(핸들러가 없고 앞으로도 이 경로로는 만들지 않는다), `abstain_metrics.py`(head에 없음).

**검증**

- 가능: `guard/test_guard_integration.py` 13개, 신규 `tests/test_guard_audit.py`(가짜 con·가짜 reply로 `invalid_json`/`confidence_not_calibrated`/`condition_not_verified` 확인), smoke 601 유지.
- 불가 `[미검증]`: 실제 로컬 모델이 strict JSON을 내는지, `/api/chat` 응답에 `actionPreview`가 붙는 것을 실제 앱이如何处理하는지.

---

### 3.2 승인 토큰 해시 저장 + 사용자 바인딩 (2번)

**PR #5의 실제 위치**: `personal-agent/server/approvals.py` `_hash` (L27), `approve()` (L58–76), `run_local()` (L79–101), `schema.sql`의 `job_approvals`.

```python
# server/approvals.py L58-76 (발췌, ON CONFLICT 절 생략)
def approve(con, job_id, expected_hash, actor, now=None):
    """Authenticated user approval bound to exact job/action/actor/expiry."""
    if not actor or type(expected_hash) is not str or len(expected_hash) != 64:
        raise jobs.JobError('승인 정보가 올바르지 않습니다.', status=400)
    at = int(time.time() if now is None else now)
    con.execute('BEGIN IMMEDIATE')
    job = jobs.get(con, job_id)
    if job['state'] != 'pending_approval' or not hmac.compare_digest(job['actionHash'], expected_hash):
        raise jobs.JobError('작업 내용이 바뀌었거나 승인 대상이 아닙니다.', status=409)
    previous = con.execute('SELECT expires_at, consumed_at FROM job_approvals WHERE job_id=?', (job['id'],)).fetchone()
    if previous and previous['consumed_at'] is None and previous['expires_at'] > at:
        raise jobs.JobError('이미 승인되었습니다. 중복 승인은 허용하지 않습니다.', status=409)
    token = secrets.token_urlsafe(32)
    con.execute('INSERT INTO job_approvals (job_id, action_hash, actor_hash, token_hash, expires_at, consumed_at) '
                'VALUES (?, ?, ?, ?, ?, NULL) ON CONFLICT(job_id) DO UPDATE SET ...',
                (job['id'], job['actionHash'], _hash(actor), _hash(token), at + APPROVAL_SECONDS))
    return {'actionHash': job['actionHash'], 'approvalToken': token, 'expiresAt': at + APPROVAL_SECONDS}
```

```python
# server/approvals.py L93-101 (발췌) — 토큰·주체·해시·만료를 한 번에 대조
    if (not approval or not action or approval['consumed_at'] is not None or
            approval['expires_at'] <= at or not hmac.compare_digest(approval['token_hash'], _hash(token)) or
            not hmac.compare_digest(approval['actor_hash'], _hash(actor)) or
            not hmac.compare_digest(approval['action_hash'], action['action_hash']) or
            not hmac.compare_digest(job['actionHash'], action['action_hash'])):
        raise jobs.JobError('승인이 만료되었거나 내용이 다릅니다.', status=403)
```

**#8과의 충돌**

| 항목 | PR #5 | #8 현재 |
|---|---|---|
| 토큰 저장 | `token_hash`만 | `jobs.approval_token` **평문** |
| 주체 | `actor` 필수, HTTP는 `auth_token()` 전달 | 없음(단일 토큰) |
| 토큰 없을 때 | approve/run **403 거부** (app.py L663–665, L683–685) | 루프백·토큰 없이 정상 동작(테스트 다수) |
| 만료 형식 | epoch 정수 | UTC ISO 문자열 |
| 승인 테이블 | `job_approvals`(1행/작업, CAS upsert) | `jobs` 컬럼 |
| 재승인 | 미소비·미만료면 **409** | 새 토큰 발급(이전 토큰 무효) |

**테스트가 정면으로 반대하는 곳**: #8 `tests/smoke_test.py`가 반환된 토큰과 DB 값을 **문자열 동등 비교**한다(해시로 바꾸면 즉시 깨짐).

```
L1998, L2004  15) 승인 만료·재승인   raw_order['approval_token'] == order_token
L2714         20) /run 계약          raw['approval_token'] == mismatch_token
L2744         20) /run 계약          raw['approval_token'] == format_token
L3058         23) 3자 해시 판정      raw_ii['approval_token'] == ii_token
L3129         23) 3자 해시 판정      v2_raw(...)['approval_token'] == fmt_token
L3615         28) v0.4.0 CAS         v2_raw(...)['approval_token'] == cas_token
L1906         15) 동시 승인          bool(raw_race['approval_token'])   ← 통과
```

그리고 **더 위험한 쪽**: “토큰을 지웠다”를 단언하는 검사들이 `approval_token IS NULL`을 본다. `approval_token`을 항상 NULL로 두면 이 검사들은 **항상 참이 되어 아무것도 검증하지 않는다**(조용한 검사 약화).

```
L769   11) 실행 성공 시 토큰 즉시 파기(1회용)      raw['approval_token'] in (None, '')
L1799  15-a) 실행 뒤 토큰·만료 시각 지움
L1820  15-b) 만료 뒤 토큰·만료 시각 삭제
L1984  15)  동시 승인 원자성
L2012  15)  승인 순서
L2074  16)  pending 취소가 승인 토큰을 지움
L2254  16)  실행 중 취소
L2663  19)  fail-closed: 토큰·만료 시각을 지움
L2770  20)  payload 변경 무효화
L3081  23)  payload_changed 무효화
L3112  23)  셋 다 다름
L3519  28)  무효화 커밋 경계
(직접 UPDATE 픽스처) L3760, L3791  "UPDATE jobs SET state='pending_approval', approval_token = NULL, approved_at = NULL"
```

→ 이 단계는 “7개 비교 수정”이 아니라 **12개 검사를 `approval_token_hash IS NULL`로 교체 + 2개 픽스처에 새 컬럼 추가**를 포함한다. 이것을 빼먹으면 601개는 초록불인데 승인 소비 보증이 사라진다.

**이식 방법**

- **가져올 코드**: `_hash`(sha256 hex), `hmac.compare_digest`로 해시끼리 비교, `secrets.token_urlsafe`( #8은 `token_urlsafe(24)` 유지 — 길이 검사가 `len(token) >= 20`이므로 32자도 무방하나 굳이 바꾸지 않는다), "이미 소비된 승인은 재사용 불가" 판정.
- **새로 쓸 부분**
  - 스키마: `jobs.approval_token_hash TEXT`, `jobs.approved_by TEXT` 추가(둘 다 nullable). `approval_token` 컬럼은 **남기고 항상 NULL**로 쓴다(검사 `jobs에 approval_token·approved_at 컬럼` 유지).
  - `approve()`: 토큰 원문을 저장하지 않고 `hashlib.sha256(token)`. `approved_by = app.conversation_owner()`를 인자로 받아 저장.
  - `run()`: `hmac.compare_digest(sha256(given), row['approval_token_hash'])` + `approved_by == 현재 owner` 둘 다 확인. 주체가 다르면 403 `approval_actor_mismatch`(새 code — 기존 code 목록에 없으므로 API.md 표에 추가).
  - 마이그레이션: 평문 토큰이 남은 행은 **파이썬에서 해시로 옮기고 평문을 NULL**로(6.2).
- **버릴 부분**: PR의 "`HARU_TOKEN`이 없으면 승인 자체를 403" — #8은 루프백 단일 사용자 모드가 정상 계약이고, 601개 중 승인 관련 검사 대부분이 토큰 없이 돈다. 대신 **외부 바인딩이면 이미 토큰이 필수**(`resolve_bind`)이므로 노출 구간은 그대로 막혀 있다. `job_approvals` 테이블도 만들지 않는다(중복 승인 규칙은 #8의 `approval_token IS ?` CAS로 이미 있다).

**검증**

- 가능: 위 7개 검사를 "해시 저장" 계약으로 **같이 고쳐** 실행(토큰 원문이 DB에 없다는 신규 검사 +1), smoke 601 유지.
- `[미검증]`: 앱(안드로이드 WebView/브라우저)이 토큰을 재사용하지 않는 실제 흐름, 토큰 교체 시 진행 중 승인이 끊기는 체감.

---

### 3.3 내부 일정 등록·취소 + `GET /api/schedules` (3번)

**PR #5의 실제 위치**

- `server/approvals.py` `stage_action()` (L36–55), `LOCAL_ACTIONS`(L24)
- `server/schema.sql` `job_actions`(L66–73), `job_approvals`(L75–81), `local_schedules`(L83–90)
- `server/app.py` `_handle_local_schedule_list()` (L583–593), `do_GET` 라우팅(L417–419)
- `server/jobs.py` `_row()`의 pending_approval 뷰(L57–73), `list_jobs()`의 상태 필터(L159–168)

```python
# server/approvals.py L36-55 (전문)
def stage_action(con, job_id, model_output, trusted):
    """Internal-only. Host owns trusted evidence, never the model response."""
    try:
        proposal = parse_and_guard(model_output)
    except GuardError as exc:
        raise jobs.JobError('모델 제안을 검증하지 못했습니다: ' + str(exc), status=422) from exc
    decision = route(proposal, trusted)
    if proposal.intent not in LOCAL_ACTIONS or decision.action != 'confirm':
        raise jobs.JobError('실행 가능한 로컬 일정 제안이 아닙니다.', status=422)
    con.execute('BEGIN IMMEDIATE')
    job = jobs.get(con, job_id)
    if job['state'] != 'queued':
        raise jobs.JobError('대기 중인 작업만 승인 대기 상태로 만들 수 있습니다.', status=409)
    args = dict(proposal.slots)
    canonical = _canonical(job['id'], proposal.intent, args)
    action_hash = _hash(canonical)
    summary = '내부 일정 등록' if proposal.intent == 'schedule_create' else '내부 일정 취소'
    con.execute('INSERT INTO job_actions (job_id, action_json, action_hash, summary) VALUES (?, ?, ?, ?)',
                (job['id'], canonical, action_hash, summary))
    return jobs.get(con, job['id'])
```

```python
# server/app.py L583-593 (전문)
    def _handle_local_schedule_list(self):
        """Only schedules saved inside HARU; this is not a device calendar."""
        try:
            with connect() as con:
                rows = con.execute('SELECT id, title, starts_at FROM local_schedules '
                                   'WHERE active=1 ORDER BY starts_at, id LIMIT 200').fetchall()
        except sqlite3.Error as err:
            self._db_error(err, '내부 일정 조회')
            return
        self._json(200, {'ok': True, 'schedules': [dict(row) for row in rows],
                         'scope': 'haru_local_only'})
```

취소의 "정확히 1건" 규칙(`run_local`): `SELECT id … WHERE title=? AND active=1 LIMIT 2` → `len(matches) != 1`이면 409, 아무것도 쓰지 않는다.

**#8과의 충돌**

1. **상태 모델이 다르다.** PR은 `jobs.state`를 `queued`로 두고 `job_actions` 존재 여부로 `pending_approval`을 **파생**한다(“unsafe migration of older SQLite CHECK constraints” 회피). #8은 이미 `pending_approval`을 실제 상태로 쓰고 CHECK도 4개로 재작성했다. **파생 방식은 버린다.**
2. **actionHash의 정의가 다르다.** PR: `sha256(canonical{jobId,intent,slots})`, #8: `sha256(행 전체)`. 같은 필드 이름으로 다른 값 → 3자 판정을 그대로 두면 staged 작업에서 거짓 `payload_changed`가 난다.
3. `stage_action()`의 `state != 'queued'` 조건 → #8에서는 항상 409가 된다.
4. `local_schedules`가 #8 스키마에 없다. #8 `connect()`는 FK를 켜지 않으므로 PR처럼 `REFERENCES jobs(id) ON DELETE CASCADE`를 걸어도 **실효가 없다**.

**이식 방법**

- **가져올 코드**: `local_schedules` DDL(그대로), `_handle_local_schedule_list`(그대로 + 인증은 #8 `_require_auth`가 이미 처리), 취소의 "정확히 1건" 규칙, `stage_action`의 **검증→거부** 순서(GuardError 422, 로컬 intent 아니면 422, 토큰·원문 인자 비노출).
- **새로 쓸 부분**
  - `job_actions` 테이블( #8판 ):
    ```sql
    CREATE TABLE IF NOT EXISTS job_actions (
      job_id       INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
      intent       TEXT NOT NULL CHECK (intent IN ('schedule_create','schedule_cancel')),
      action_json  TEXT NOT NULL,          -- canonical {jobId,intent,slots}
      action_hash  TEXT NOT NULL,          -- sha256(action_json)
      risk         TEXT NOT NULL,          -- 'local_write' (외부 발송은 staging 불가)
      summary      TEXT NOT NULL,
      created_at   TEXT NOT NULL DEFAULT (datetime('now'))
    );
    ```
  - `jobs.stage_action(con, job_id, model_output, trusted)`: 상태 조건을 `pending_approval`로, `job_actions`가 이미 있으면 409(1회만 staging).
  - `jobs.action_hash(row)` 확장: staged 행이 있으면 `sha256(canonical(payload 필드) + '\n' + action_hash)` — **staged 없으면 지금 값과 완전히 동일**해야 한다(기존 601개가 전부 이 경로).
  - `_candidate_hash()`(멱등 재전송 판정, L454–467)는 staged를 **빼는** 별도 함수(`_payload_hash`)로 분리한다. 그러지 않으면 staging 뒤 같은 `requestId` 재전송이 409 `request_conflict`가 된다(계약 위반).
  - `GET /api/schedules` 라우팅( `do_GET`에서 `/api/jobs` 옆 ), `scope: 'haru_local_only'`.
- **버릴 부분**: `_row()`의 상태 파생 뷰, `list_jobs()`의 `EXISTS(job_actions)` 필터, `state='queued'` CHECK, `job_approvals` 테이블, `APPROVAL_SECONDS = 300` 고정값(→ 4장).

**검증**

- 가능: `tests/test_schedules.py` 신설 — staging 성공/거부(미검증 근거·external intent), `GET /api/schedules` 형태·`scope`, 취소 대상 0/2건 409, staging 1회 제한, `actionHash`가 staged에서 바뀌고 staged 없으면 불변(회귀 고정).
- 불가 `[미검증]`: 기기·구글 캘린더 연동(설계상 범위 밖 — `haru_local_only`로 명시), 실제 모델 제안으로 staging 도달(9.1).

---

### 3.4 승인 소비와 DB 변경의 원자적 처리 (4번)

**PR #5의 실제 위치**: `server/approvals.py` `run_local()` (L79–116).

```python
# server/approvals.py L79-116 (발췌)
def run_local(con, job_id, token, actor, now=None):
    ...
    con.execute('BEGIN IMMEDIATE')
    job = jobs.get(con, job_id)
    if job['state'] != 'pending_approval':
        raise jobs.JobError('승인 대기 작업이 아닙니다.', status=409)
    approval = con.execute('SELECT * FROM job_approvals WHERE job_id=?', (job['id'],)).fetchone()
    action = con.execute('SELECT * FROM job_actions WHERE job_id=?', (job['id'],)).fetchone()
    if (... 토큰·주체·만료·해시 대조 실패 ...):
        raise jobs.JobError('승인이 만료되었거나 내용이 다릅니다.', status=403)
    payload = json.loads(action['action_json'])
    if not hmac.compare_digest(_hash(_canonical(job['id'], payload['intent'], payload['slots'])), action['action_hash']):
        raise jobs.JobError('작업 내용 무결성 오류.', status=409)
    intent, args = payload['intent'], payload['slots']
    if intent == 'schedule_create' and set(args) == {'title', 'datetime'}:
        con.execute('INSERT INTO local_schedules (title, starts_at) VALUES (?, ?)', ...)
    elif intent == 'schedule_cancel' and set(args) == {'target'}:
        matches = con.execute('SELECT id FROM local_schedules WHERE title=? AND active=1 LIMIT 2', ...).fetchall()
        if len(matches) != 1:
            raise jobs.JobError('취소 대상이 없거나 하나로 특정되지 않습니다.', status=409)
        con.execute('UPDATE local_schedules SET active=0 WHERE id=? AND active=1', ...)
    else:
        raise jobs.JobError('지원하지 않는 로컬 작업입니다.', status=403)
    con.execute('UPDATE job_approvals SET consumed_at=? WHERE job_id=? AND consumed_at IS NULL', ...)
    changed = con.execute("UPDATE jobs SET state='done', updated_at=? WHERE id=? AND state='queued'", ...)
    if changed.rowcount != 1:
        raise jobs.JobError('작업 상태가 변경됐습니다.', status=409)
    return jobs.get(con, job['id'])
```

**#8과의 충돌 — 이 이식에서 가장 큰 구조 문제**

- #8의 `/run`은 **실행을 열기만** 한다: `state='running'`, `approval_consumed_at=now`, `attempt+1`, 토큰 삭제(한 트랜잭션). 실제 일은 워커가 하고, 결과는 `jobs.result`다.
- PR의 `/run`은 **일을 끝낸다**: 같은 트랜잭션에서 `local_schedules`를 쓰고 `state='done'`.
- PR 테스트가 단언: `done = self.run_local(...); assertEqual(done['state'], 'done')`.
- #8 테스트가 단언: `'승인 후 run 200 → running'` (smoke L761–762). **정면 충돌.**
- #8의 고아 정리(`sweep_orphan_running`)는 "`approval_consumed_at` 없는 running"만 잡는다. staged 작업을 running으로 열고 워커가 실행하게 하면, 크래시 시 "승인은 소비됐는데 일정은 안 써졌다"가 남고, 이는 #8이 `recovery_unknown_result`로 다루는 **되돌릴 수 없는 상태**가 된다. 로컬 SQLite 쓰기는 되돌릴 수 있으므로 **원자적으로 처리할 수 있는데도** 그렇게 하는 것은 손해다.

**이식 방법(권고): staged 작업만 `/run` 안에서 끝낸다**

`jobs.run()` 안에서 staged 행 존재 여부로 두 경로를 가른다.

- staged 없음(현재 모든 작업): 지금 그대로 `pending_approval → running` (601개 유지).
- staged 있음: 같은 `BEGIN IMMEDIATE` 안에서
  1. 토큰 해시·주체·만료·3자 해시 대조 (기존 로직 재사용)
  2. `action_json` 무결성 재계산 대조
  3. intent별 `local_schedules` INSERT/UPDATE (취소는 정확히 1건)
  4. `approval_consumed_at = now`, `approval_token_hash = NULL`, `approval_expires_at = NULL`
  5. `state='running'` → (같은 트랜잭션 안에서) `state='done'`, `finished_at`, `attempt+1`
  6. `commit()` — **커밋한 뒤 응답을 만든다**(PR의 "무효화를 응답보다 먼저 커밋" 원칙과 같은 이유)
  7. 실패 시 `rollback()` → 승인은 살아 있고 일정은 안 써진 상태로 409/403. 재시도 가능.

응답은 `{ok, job:{state:'done'}, actionHash, schedule:{...}}`. 앱은 `done` 라벨을 이미 알고 있다(`app/js/main.js` L6). `CLAIM_SQL`은 `state='running'`만 집으므로 이 작업은 워커가 절대 보지 않는다.

- **가져올 코드**: `BEGIN IMMEDIATE` + 판정·쓰기·소비를 한 트랜잭션으로 묶는 구조, `rowcount != 1`이면 409, 취소 "정확히 1건", "지원하지 않는 intent" 403.
- **새로 쓸 부분**: 위 2경로 분기, `TRANSITIONS`에 `'pending_approval': ('running','done','failed')` — 문서 주석으로 "done은 staged 로컬 작업의 원자 실행 전용, 워커는 이 전이를 쓰지 않는다"를 명시. (또는 running→done을 같은 트랜잭션에서 연속 실행하고 `TRANSITIONS`는 건드리지 않는 쪽이 더 보수적 — 어느 쪽이든 **한 곳에서만** 전이시키고 검사로 고정한다.)
- **버릴 부분**: PR의 `WHERE state='queued'` UPDATE, `job_approvals` 소비 UPDATE( #8은 jobs 컬럼), `local_schedules` FK CASCADE 의존.
- **주의**: `_payload_changed_response()`는 판정 트랜잭션을 `rollback()`하고 **별도 트랜잭션으로 무효화를 커밋**한다(v0.4.0). staged 경로에서도 그 규칙을 지켜야 하며, staged 해시가 무효화 대상이 되면 재승인 전까지 실행 불가여야 한다.

**검증**

- 가능: 원자성 주입 검사 — `local_schedules` INSERT 뒤 예외를 강제로 던져 `rollback`되고 **승인 토큰이 살아 있는지**, 반대로 커밋 뒤 응답 직렬화를 실패시켜도 `state='done'`·일정 1건이 남는지. 동시 `/run` 2스레드 → `['done', 409]`, 일정 1건. (PR의 `test_approval_server.py` `test_concurrent_one_execution`·`test_approval_one_time_persistence_and_no_state_bypass`를 #8 상태 모델로 옮겨 쓰는 것이 가장 빠르다.)
- 불가 `[미검증]`: 서버 재시작 후 실패 복구 시나리오의 실제 기기 재현(로컬 SQLite라 테스트로는 재현 가능 — 프로세스 kill은 이 환경에서 가능하나 스레드 환경이라 신뢰도 낮음).

---

### 3.5 엄격한 외부 API 차단 (5번)

**PR #5의 실제 위치**: `server/providers.py` `external_allowed()` (L87–89), `EXTERNAL_BLOCKED_MESSAGE`(L78), `available()`(L151), `choose()`(L200–243). 그리고 `tests/smoke_test.py`의 반전.

```python
# server/providers.py (PR head) L87-89
def external_allowed():
    """Runtime is local-only. Development reviews use a separate executor."""
    return False
```

```python
# server/providers.py (PR head) L78
EXTERNAL_BLOCKED_MESSAGE = '이 앱의 대화는 로컬 모델만 사용합니다. 외부 AI API는 사용할 수 없습니다.'
```

`choose()`는 flag와 무관하게 `FREE_MODELS` 직접 지정을 403으로 거부하고, 로컬 실패 시 503으로 끝난다(자동 폴백 없음).

**#8과의 충돌 / 테스트가 반대를 단언하는 곳**

`tests/smoke_test.py` 13) 제공자 정책 (L4042~):

```
'외부 기본값 꺼짐 → 직접 지정도 거부’   : err.status == 403 and 'HARU_ALLOW_EXTERNAL' in str(err)   → 문구 변경 필요
'HARU_ALLOW_EXTERNAL=1 → 외부 허용'      : providers.external_allowed() is True                    → False로 반전
'허용 후 gemini 선택'                    : providers.choose('gemini') == gemini                    → raise로 반전
'available에 외부 포함'                  : 'gemini' in providers.available()                       → not in 으로 반전
```

`tests/smoke_test.py` 22) 외부 provider 차단 (L2934~):

```
'(4-a) 안내에 HARU_ALLOW_EXTERNAL(개발·검수용)' : 문구 변경 필요
'(4-b) 플래그를 켜면 직접 선택 통과(기존 테스트 유지)' : providers.choose('gemini')[0] == 'gemini' → raise로 반전
'(4-e) 외부 provider 작업은 failed … '외부 AI 호출이 꺼져' in error'          → 문구 변경 필요
```

`tests/e2e_demo.py` L339: `'외부 AI 호출이 꺼져' in failed_job['error']` → 문구 변경 필요.
`tests/client_contract.mjs` L10: `h.policy.externalAllowed === false` → 그대로 통과(이미 false 기대).

합계 **8개 검사**(smoke 7 + e2e 1)가 이 단계에서 바뀐다. PR도 정확히 같은 4+3개를 갈아 끼웠다(132 checks 시절).

**이식 방법**

- **가져올 코드**: `external_allowed() → False`, `choose()`의 무조건 거부, `available()`에서 외부 제외, 새 `EXTERNAL_BLOCKED_MESSAGE`. PR의 smoke 교체 블록을 #8 문구·검사 이름에 맞춰 옮긴다.
- **새로 쓸 부분**: `HARU_ALLOW_EXTERNAL`은 **무시하되 감지**한다 — 기동 시 `"HARU_ALLOW_EXTERNAL=1 은 더 이상 효과가 없습니다(무시됨)"`를 한 줄 출력( #8 app.py L1664의 현재 안내 문구 교체 ). `external_selection_requested()`와 `external_not_allowed` code는 유지(클라이언트 계약).
- **버릴 부분**: `providers`의 외부 구현 삭제는 **하지 않는다**(PR과 동일 판단). 코드 경로를 지우면 diff가 커지고 연구용 executor가 같은 파일을 참조한다.
- 문서: `docs/API.md` §4 제공자 정책·§6 환경변수 표, `docs/DECISIONS.md` 10번, `.env.example` L9·L14, `README.md`, `QUICKSTART.md`.

**검증**: 위 8개 반전 + `python3 -B tests/smoke_test.py` 601(반전 후에도 총 개수 유지: 4개 이름 유지, 3개 교체) + `e2e_demo.py` 64.

---

## 4. 위험도별 TTL 설계안

### 4.1 무엇으로 30분/5분을 고르나

브리프의 제안("payload 실행 종류가 로컬 DB 변경·일정·발송이면 5분, 순수 생성이면 30분")은 **방향은 맞지만 기준을 payload에 두면 안 된다.** `payload`는 `POST /api/jobs`로 **클라이언트가 보내는 값**이고 그대로 `actionHash`에 들어간다. 클라이언트가 `payload.kind='generation'`이라고 적으면 데이터 변경 작업이 30분을 받는다(승인 창 연장 = 사용자가 본 것과 다른 시점 실행).

**권고: 위험도는 서버가 만든 `job_actions.risk`에서만 온다.** 이 값은 guard `CONTRACT`의 intent→risk 매핑(`schedule_create/cancel → local_write`, `external_send → external`)에서 파생되고, staging은 **HTTP로 열지 않는다**(PR과 동일). payload는 **줄이는 방향으로만** 참고한다.

| 조건 (우선순위 순) | TTL | 근거 |
|---|---|---|
| `HARU_APPROVAL_TTL_SEC`가 설정됨 | 그 값 | 개발·검수용 하드 오버라이드(기존 15-i 검사 유지) |
| `job_actions` 행이 있고 `risk='local_write'` | **300초** | 로컬 DB 변경(일정 등록·취소) |
| `job_actions` 행이 있고 `risk='external'` | 300초 | staging 자체를 막으므로 도달 불가(방어) |
| `job_actions` 행이 있는데 risk/intent 해석 불가 | **300초** | fail-closed: 모르면 짧게 |
| `job_actions` 없음(순수 생성) | **1800초** | 기존 계약 유지 |

`payload.risk`/`payload.kind`가 `local_write`·`external_send`를 가리키면 **1800 → 300으로만 낮춘다**(절대 올리지 않는다).

### 4.2 코드 모양

```python
# server/jobs.py (신규)
RISK_TTL = {'local_write': 300, 'external': 300}
GENERATION_TTL = DEFAULT_APPROVAL_TTL_SEC          # 1800

def approval_ttl_for(con, job_id, payload):
    override = _ttl_env_override()                  # HARU_APPROVAL_TTL_SEC (있으면 그 값)
    if override is not None:
        return override, 'env'
    row = con.execute('SELECT risk FROM job_actions WHERE job_id=?', (job_id,)).fetchone()
    if row is not None:
        risk = (row['risk'] or '').strip()
        return RISK_TTL.get(risk, 300), (risk or 'unknown')   # 모르면 300
    hinted = payload.get('risk') or payload.get('kind') if isinstance(payload, dict) else None
    if hinted in RISK_TTL:
        return RISK_TTL[hinted], 'payload_shortened'
    return GENERATION_TTL, 'generation'
```

- `approve()`가 이 값을 써서 `approval_expires_at`을 만든다. 응답·`GET job`의 `approvalExpiresAt`은 그대로라 **클라이언트 계약 변경 없음**.
- 메시지의 `(30분)`은 이미 `_approval_window_label(approved_at, expires_at)`가 저장된 두 시각의 차이로 만든다(jobs.py L314–320) → 5분 작업은 자동으로 `(5분)`이 된다. **문구 코드 수정 불필요.** 새 검사로 `'승인 유효 시간(5분)이 지났어요'`를 고정한다.
- `approval_ttl_sec()` 함수는 **그대로 둔다**(15-i가 직접 호출해 1800/900을 단언).

### 4.3 기존 승인 행이 있는 DB의 마이그레이션

1. 스키마 추가는 전부 nullable이라 **재작성(rebuild) 불필요**: `jobs.approval_token_hash`, `jobs.approved_by`, `job_actions`, `local_schedules`.
2. 평문 토큰 → 해시: `migrate()`에서
   ```
   SELECT id, approval_token FROM jobs WHERE approval_token IS NOT NULL AND approval_token_hash IS NULL
   → UPDATE jobs SET approval_token_hash=?, approval_token=NULL WHERE id=?
   ```
   이미 해시가 있으면 건드리지 않는다(멱등). **진행 중 승인은 그대로 유효**하다(같은 토큰으로 `/run` 가능).
3. **기존 `approval_expires_at`은 줄이지 않는다.** 이미 발급된 30분 승인은 그때의 정책으로 유효했고, 조용히 앞당기면 사용자가 누른 승인이 사라진다. staging이 없던 DB이므로 `job_actions`가 비어 있어 5분 대상 자체가 없다. 굳이 정리하려면 기동 1회 로그로 "정책 이전 승인 N건(만료 유지)"만 남긴다.
4. 새 승인부터 `approval_ttl_for()`를 적용한다.
5. 검증: 레거시 DB 픽스처(승인 토큰 평문 1건 + 만료 30분)로 `init_db()` → ①해시로 옮겨지고 평문 NULL ②`/run` 성공 ③새 작업은 1800 ④staged 작업은 300.

---

## 5. 예상 작업 순서 (1~6)

각 단계는 **단독으로 601개를 통과**한 상태에서 다음으로 넘어간다. 괄호는 그 단계에서 깨질 수 있는 기존 검사.

**1단계 — guard 패키지 이식 + shadow 감사 (스키마 변경 없음)**
`guard/` 4파일, `server/guard_audit.py`, `worker.process()` evidence `guard` 키, `_handle_chat()` `actionPreview` 가산, `tests/test_guard_audit.py`.
깨질 수 있는 검사: **없음(가산적)**. 단 ①11-b의 소스 스캔('`/api/chat` 처리부에 `jobs.run`·`jobs.approve`·`jobs.set_state` 없음')에 새 호출 이름이 걸리지 않게 ②`/api/chat` 응답 키를 정확히 비교하는 검사가 있는지 확인(현재는 필드 단위 비교라 안전).

**2단계 — 토큰 해시 + 주체 바인딩**
`schema.sql`·`MIGRATION_COLUMNS`에 `approval_token_hash`·`approved_by`, `approve()`/`run()` 수정, `migrate()` 백필, `run_client_contract` 무관.
깨질 수 있는 검사: **15) L1998·L2004, 20) L2714·L2744, 23) L3058·L3129, 28) L3615** — 7개(문자열 동등 비교). 같은 단계에서 `sha256(token)` 비교로 고친다. **추가로 “토큰을 지웠다”를 `approval_token IS NULL`로 단언하는 12개**(L769·L1799·L1820·L1984·L2012·L2074·L2254·L2663·L2770·L3081·L3112·L3519)와 직접 UPDATE 픽스처 2개(L3760·L3791)를 `approval_token_hash IS NULL` 기준으로 바꾼다 — 그대로 두면 초록불인 채 검사가 무의미해진다(3.2). 나머지 `IS NULL` 검사들(15-a, 16, 19, 20, 23, 27의 상태·만료 시각)은 그대로 통과해야 하며, 통과하지 않으면 구현이 틀린 것.

**3단계 — staging + 로컬 일정 + `GET /api/schedules`**
`job_actions`·`local_schedules` DDL, `jobs.stage_action()`, `action_hash()` 확장 + `_payload_hash` 분리, 라우팅.
깨질 수 있는 검사: 1)의 '테이블 5계열'(부분집합 검사라 통과), 11) 멱등 재전송(→ `_payload_hash` 분리로 보존), 23) 3자 해시(staged 없는 행에서 값 불변이어야 통과). **staged 경로 테스트를 여기서 새로 만들지 않으면 아무 것도 검증되지 않는다** — `tests/test_schedules.py` 필수.

**4단계 — 위험도 TTL**
`approval_ttl_for()`, `approve()` 연결, `(5분)` 문구 검사.
깨질 수 있는 검사: 15-a('1800'·'약 30분 뒤'·`(30분)` 문구) — **순수 생성 작업이므로 그대로 통과해야 한다**; 통과하지 않으면 분류가 잘못된 것. 15-i(환경변수) 통과 필수.

**5단계 — 원자 실행**
`jobs.run()` staged 분기, `TRANSITIONS`(또는 동일 트랜잭션 내 running→done), 응답 `state:'done'`.
깨질 수 있는 검사: 11) '승인 후 run 200 → running'(staged 없는 작업 → 그대로), 15) '실행 뒤 토큰·만료 시각 지움'(staged도 동일 규칙), 27) '승인을 소비한 running'(staged는 running을 남기지 않으므로 영향 없음 — 새 검사로 명시), 28) 무효화 커밋 경계(staged에서도 rollback→별도 커밋 순서 유지).

**6단계 — 외부 API 엄격 차단 + 문서**
`providers` 4곳, 앱 문구, `.env.example`, `docs/API.md`(§3 jobs·§3 신규 schedules·§4 제공자·§6 환경변수), `docs/DECISIONS.md`, `README.md`, `BACKLOG.md`.
깨질 수 있는 검사: **13) 4개 + 22) 3개 + e2e L339 1개 = 8개**(반전). `client_contract.mjs`는 node 부재로 이 환경에서 확인 불가 → PR이 바꾼 `run_client_contract.py`의 Node 버전 분기(+3 −1)도 같이 가져오는 것을 권한다(Node 24에서 `--experimental-default-type=module` 제거 대응).

문서만 따로 6단계로 미루지 말고, 각 단계에서 **그 단계의 계약 변화만** 해당 절에 적는 편이 낫다(단계별 PR 리뷰가 가능해진다).

---

## 6. 검증 방법 (이 환경에서 실제로 가능한 것 / 불가능한 것)

### 가능 (내가 직접 돌려 확인한 실행 방법)

```bash
# 기준선 재현 (v0.3.0)
git archive f174e8c | tar -x -C /tmp/v030 && cd /tmp/v030
python3 -B tests/smoke_test.py        # 전부 통과 (601개 확인)
python3 -B tests/e2e_demo.py          # 전부 통과 (64개 확인)
python3 -B tests/verify_frontend.py   # 전부 통과 (31개 확인)

# guard 단위 검사 (PR 원본, 이식 후 신규 저장소에서도 동일)
cd guard && python3 -B -m unittest -v test_guard_integration   # 13 tests OK
```

- 신규: `tests/test_guard_audit.py`(제안 파싱·abstain 사유·job 미생성), `tests/test_schedules.py`(staging·`/api/schedules`·취소 1건 규칙), `tests/test_atomic_run.py`(원자성 주입·동시 실행), `tests/test_approval_ttl.py`(300/1800·문구·환경변수), `tests/test_token_hash.py`(평문 미저장·주체 불일치 403).
- 마이그레이션: 레거시 픽스처 DB(평문 토큰 포함)로 `init_db()` 왕복.
- 회귀: 위 3개 스위트 + guard 13개.

### 불가능 → 문서에 `[미검증]`으로 남길 것

| 항목 | 이유 |
|---|---|
| 실제 로컬 모델(Ollama)이 strict JSON 제안을 내는지 | 이 환경에 모델·데몬이 없다. 가짜 응답으로만 검사 가능 |
| `abstain_prob`/`calibrated_threshold` 보정값의 실제 분포 | 보정 데이터·평가 파이프라인이 #8에 없다(연구 자산은 제품 저장소에서 제거됨) |
| Node 클라이언트 계약(`tests/*.mjs` 21+3개), `approval_contract.mjs` | `node` 없음 |
| 안드로이드 앱이 `state:'done'` 즉시 응답·`actionPreview`를 어떻게 표시하는지 | 기기·WebView 없음 |
| 기기 캘린더·구글 캘린더 동기화 | 설계상 범위 밖(`haru_local_only`) — "미구현"이 아니라 "약속하지 않음"으로 적는다 |
| 서버 프로세스 강제 종료 후 staged 작업 복구 | 스레드 환경에서 신뢰도 있는 재현 불가 |

---

## 7. PR #5에 있었지만 가져오지 않기로 한 것

| 항목 | PR 위치 | 가져오지 않는 이유 |
|---|---|---|
| `pending_approval`을 `queued + job_actions`의 **파생 뷰**로 표현 | `jobs.py` `_row()`, `list_jobs()`, `schema.sql` CHECK | #8은 이미 실제 상태·CHECK 4종·마이그레이션 재작성까지 끝냈다. 되돌리면 1)·15)·23)·27) 검사가 전부 무너진다 |
| `job_approvals` 테이블(1행/작업, CAS upsert) | `schema.sql` | #8의 `approval_token IS ?` CAS + `approved_hash`가 같은 보증을 이미 한다. 테이블을 늘리면 두 곳에 승인 상태가 생겨 불일치 위험만 커진다 |
| `approve`/`run`의 **`HARU_TOKEN` 필수(없으면 403)** | `app.py` L663–665, L683–685 | #8의 루프백 무토큰 단일 사용자 모드가 정상 계약이고 관련 검사 대부분이 그 모드로 돈다. 대신 `conversation_owner()` 주체 바인딩으로 목적(남의 승인 실행 방지)을 달성 |
| `run_local`이 `jobs.state='done'`으로 **직접** 끝내는 방식 | `approvals.py` L111–114 | #8은 `running`→워커→`done`이 계약. staged 로컬 작업만 `/run` 안에서 원자적으로 끝내되 `attempt`·`finished_at`·`approval_consumed_at` 규칙은 #8 것을 따른다 |
| `APPROVAL_SECONDS = 300` **고정** | `approvals.py` L23 | 위험도별 TTL(4장)로 대체. 순수 생성 작업까지 5분으로 줄이면 #8 15-a가 깨지고 사용성도 나빠진다 |
| 만료 시각 **epoch 정수** | `schema.sql`·`approvals.py` | #8은 UTC ISO 문자열이고 검사·문서·메시지가 전부 ISO를 전제. 형식 통일이 목적이면 별도 과제 |
| `requestId` 내용 불일치 409 | `jobs.py` `create()` | **이미 #8에 있다**(`request_conflict`, v0.3.0). 중복 이식 금지 |
| `state API로 pending→running 금지` | `jobs.py` `TRANSITIONS['pending_approval']=()` | **이미 #8 `set_state()`가 `/run` 안내와 함께 409로 막는다**(11-a 검사 존재) |
| `stage_action`의 `state != 'queued'` 조건 | `approvals.py` L44 | #8에는 `queued`가 없다. `pending_approval` + `job_actions` 없음으로 바꾼다 |
| `tests/run_client_contract.py`의 Node 24 분기 | +3 −1 | **가져오는 것을 권장**(6단계). 다만 이 환경에서 검증 불가 → `[미검증]`으로 표시하고 PR한다 |
| `guard/split_audit.py`·`test_guard_integration.py` | guard/ | 런타임이 아니라 **데이터 분할 감사 도구**다. guard 테스트가 import하므로 **함께** 가져오되, 제품 경로에서 호출하지 않는다 |
| `docs/APPROVAL_GATE_V1.md` **전문** | docs/ | PR 브랜치 기준 문서(queued 뷰·132 검사)라 #8과 맞지 않는다. 이 문서(§3~5)를 근거로 #8용 승인 게이트 절을 새로 쓴다 |

---

## 8. 열린 결정 (버디·닷 판단 필요)

**8.1 제안이 존재하는 시점 — 가장 중요한 미해결**
#8은 "승인 → 모델 호출 → 결과"다. PR의 staging은 "모델 제안 → 승인 → 실행"이다. 셋 중 하나를 골라야 3~5단계가 의미를 갖는다.

- (A) **관찰만**: guard는 감사만 하고 staging은 테스트에서만 호출. `GET /api/schedules`는 빈 목록. 안전, 기능 없음.
- (B) **2단계 작업**: 생성 작업(job A)이 `done`으로 끝나면, 그 결과를 서버가 `parse_and_guard`로 검사해 **새 작업(job B, staged)** 을 만든다. B는 사용자 승인 → `/run` 원자 실행. #8 계약을 깨지 않고 "제안→승인→실행"을 얻는다. 작업이 2개 생기는 것이 앱에 어떻게 보일지 결정 필요.
- (C) **명시 요청만 신뢰**: 사용자가 "일정 등록: <제목> <시각>"처럼 **정해진 형식**으로 말하면 서버가 제안을 결정적으로 조립하고(모델 출력 불사용), 정규식·파서로 검증해 staged. 모델 보정값 문제를 우회하지만, guard의 `route()` 의미(모델 불확실성 게이트)를 사실상 쓰지 않게 된다.

내 권고: **(A)로 1~5단계를 먼저 착지**시키고(계약·검사·문서가 고정됨), (B)/(C)는 별도 결정·별도 PR. 최소한 "staging은 HTTP로 열지 않는다"는 PR의 원칙은 그대로 지킨다.

**8.2 guard `route()`를 완화할 것인가**
완화하지 않으면 `confidence_not_calibrated`로 항상 abstain이다(shadow 테스트가 이 사실을 고정한다). 완화하려면 "로컬 쓰기는 보정값 없이도 `confirm`까지 허용"이라는 **의도적 예외**를 만들어야 하고, 그 순간 guard는 "모델 불확실성 게이트"가 아니라 "스키마·근거 게이트"가 된다. 결정 없이 손대지 말 것.

**8.3 staged 작업의 `/run` 응답 상태**
권고안은 `done`(원자 실행). 앱·클라이언트가 `/run` 응답에서 `running`만 기대한다면 계약 위반이므로, 3.4를 채택하기 전에 닷의 클라이언트 확인이 필요하다. `app/js`는 `done` 라벨을 갖고 있으나 **실제 승인→실행 UI 흐름은 `[미확인]`**.

**8.4 `HARU_APPROVAL_TTL_SEC`의 지위**
개발 하드 오버라이드로 남길 것인가(권고: 남긴다 — 15-i 유지), 아니면 위험도 정책이 항상 이기게 할 것인가.

---

## 9. 미확인 목록 (`[미확인]`)

- PR #5의 "server smoke 132/132, client 21/21, static 27/27" — 내가 실행한 것은 `guard/test_guard_integration.py` 13개뿐. PR 브랜치는 #8과 다른 스위트라 수치 비교 불가.
- `tests/client_contract.mjs`·`approval_contract.mjs` 실행 결과(node 부재).
- #8 앱(안드로이드/브라우저)이 `actionPreview`·`state:'done'`·`approvalExpiresAt`(5분)을 받았을 때의 표시.
- v0.4.0 작업이 끝난 뒤의 검사 개수·줄 번호(내가 읽은 트리는 659개 중 1개 실패 상태였고, 그 실패는 다른 작업의 진행 중 산물).
- 실제 모델(Ollama qwen2.5 등)이 guard 스키마를 만족하는 JSON을 낼 확률.
- `PRAGMA foreign_keys=ON`을 `connect()`에 넣었을 때 기존 601개에 미치는 영향(넣지 않는 권고안이라 실측하지 않았다).

---

## 부록 A. #8에 남길 최소 계약 문장(문서용 초안)

> - 승인은 **내용 해시(64 hex)** 로만 결속된다. 토큰 원문은 DB에 남지 않는다(`approval_token_hash`).
> - 승인 유효 시간은 위험이 아니라 **작업 종류**로 정해진다: 데이터를 바꾸는 로컬 작업 5분, 순수 생성 30분. 환경변수는 개발용 하드 오버라이드다.
> - 로컬 일정은 HARU의 SQLite에만 있다(`scope: haru_local_only`). 기기·구글 캘린더와 동기화하지 않는다.
> - 로컬 일정 실행은 승인 소비·일정 변경·작업 완료가 **한 트랜잭션**이다. 실패하면 아무것도 바뀌지 않는다.
> - 모델 출력은 어떤 경로로도 승인·실행을 열지 못한다. 제안은 서버가 조립한 신뢰 문맥으로 검증되며, 검증에 실패하면 감사 기록만 남는다.
> - 외부 AI API는 런타임에서 사용할 수 없다. `HARU_ALLOW_EXTERNAL`은 무시된다.

## 부록 B. 이 문서를 만든 읽기 기록

- 읽은 커밋: `be402cee2bf5bba5528b9484248723b11ab13d1c`(PR #5 head), `12a9336de87465fac08d4dc407ea1cf1f01acb7f`(shadow), `08163102e752fd7172f507a2569d45cb3b5a501b`(PR base), `f174e8c`(#8 v0.3.0).
- GitHub REST API(`/pulls/5`, `/pulls/5/files`, `/pulls/5/commits`, `/git/trees/{sha}?recursive=1`, `/contents/{path}?ref={sha}`, `/commits/{sha}`, `/compare`)로만 읽었다(git-over-HTTPS 프록시 차단).
- 코드 변경 없음. `server/**`·`tests/**`·`app/**` 무변경. 이 파일만 추가.
