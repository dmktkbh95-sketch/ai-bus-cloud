# 서버 계약 정렬 — 닷 v0.2 클라이언트 기준

2026-12-05 17:30. 닷이 올린 `haru-v02-approval-app-patch.zip`의 클라이언트가 기대하는 계약과
우리 서버의 현재 계약이 다르다. 화면을 다시 만들지 않고 **서버를 클라이언트에 맞춘다.**

## 차이

| 항목 | 닷 클라이언트 기대 | 현재 서버 | 결정 |
|---|---|---|---|
| 승인 대기 상태 이름 | `pending_approval` | `queued` | 서버를 `pending_approval`로 바꾼다 |
| 작업 객체 | `actionHash`(64-hex) 포함 | 없음 | 추가한다 |
| `/approve` 요청 | `{expectedActionHash}` | `{}` | 필수로 받는다(불일치 409) |
| `/approve` 응답 | `{ok, actionHash, approvalToken}` | `{ok, job, approvalToken}` | `actionHash` 추가(기존 필드 유지) |
| `/run` 요청·응답 | `{approvalToken}` → `{ok, job}` | 동일 | 그대로 |

`actionHash`는 장식이 아니다. 승인 화면에서 사용자가 본 작업 내용과 실제로 실행될 작업 내용이
같은지 묶는 장치다. 승인 후 내용이 바뀌면 해시가 달라져 실행이 거부된다.

## actionHash 정의

작업 내용에서 실행에 영향을 주는 필드만 정규화해 SHA-256을 취한다.

```
payload = {"id": <int>, "requestId": <str>, "conversationId": <str>, "title": <str|"">, "message": <str>}
canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
actionHash = sha256(canonical.encode("utf-8")).hexdigest()   # 64자 소문자 hex
```

- `state`·`updatedAt`·`error`·`result`처럼 실행 뒤에 바뀌는 값은 **해시에 넣지 않는다.**
- 해시는 job 객체에 항상 실어 보내되, `approval_token`은 여전히 응답에 넣지 않는다(발급 때 1회만).
- 승인 시점의 해시를 `jobs.approved_hash`에 저장하고, `/run`에서 현재 해시와 다시 대조한다
  (승인 → 실행 사이에 내용이 바뀌는 경우까지 막는다).

## 상태 이름 변경 범위

- DB에는 `pending_approval`을 저장한다. 기존 `queued` 행은 마이그레이션에서 바꾼다.
- 전이: `pending_approval → running → done|failed`.
- `/api/jobs/{id}/state`는 `running → done|failed`만 허용(기존 규칙 유지).

## 함께 처리할 것

1. Gemini `P0-03` 요구 중 우리 서버에 해당하는 것: 승인 취소(`/approve` 재호출로 토큰 교체),
   만료(`approved_hash` 불일치), 다른 요청에 연결된 승인 거부 — 셋 다 위 설계로 덮인다.
2. `/v1/chat/completions`(Open WebUI 연결)는 별건. 이 문서 범위 밖.
3. 테스트: `smoke_test.py`·`e2e_demo.py`의 `queued` 표기를 `pending_approval`로 바꾸고,
   `actionHash` 일치/불일치·승인 후 내용 변경 거부 케이스를 추가한다.

---
구현 완료 (2026-12-05 17:5x): 위 계약대로 서버 반영, smoke 218·e2e 49·verify_frontend 31 통과.
