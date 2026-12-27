"""작업 큐(jobs) — SQLite 테이블 하나.

서버가 재시작돼도 남는다(파일 DB). 상태는 정해진 전이만 허용한다.

  pending_approval → running | failed
  running → done | failed
  done, failed → 없음(끝난 상태)

실행 중 취소(A-11)
  running에서도 사용자가 취소할 수 있다. 다만 앱이 워커 스레드를 죽일 수는 없으므로,
  cancel()은 `cancel_requested_at`(취소 요청 시각)만 남기고 state는 running으로 둔다.
  워커가 모델을 부르기 전에 이 값을 보면 호출하지 않고 failed로, 부른 뒤에 보면 결과를
  저장하지 않고 failed로 끝낸다. 어느 쪽도 자동 재실행하지 않는다(새 state도 만들지 않는다).

실행 게이트(승인): 모델 출력은 작업을 만들 수만 있고 실행은 열 수 없다.
  approve() — 사용자가 앱에서 호출. pending_approval 작업에만 동작하고,
              화면이 본 actionHash(expectedActionHash)와 현재 내용이 같을 때만
              1회용 approval_token을 발급하고 approved_at·approved_hash를 남긴다.
              DB에는 토큰 원문이 아니라 sha256 해시만 저장한다(#5 선별 포팅) — DB·백업이
              새어도 저장값만으로는 실행을 열 수 없다. 해시 도입 전 평문으로 저장된 토큰은
              대조에 실패해 실행되지 않는다(fail-closed, 다시 승인하면 된다).
  run()     — 그 토큰이 맞고, 승인 뒤 내용이 바뀌지 않았을 때(approved_hash == 현재 actionHash)
              pending_approval → running. 토큰은 실행에 성공하면 지운다(1회용).
              검사 순서는 **승인 이력 → 토큰 → 만료 → 상태 → 승인 해시**다. 토큰 검증을 만료보다
              앞에 두는 이유: 만료 처리가 승인 토큰을 지우므로, 토큰을 모르는 호출자가 남의 승인을
              무효로 만들지 못하게 하기 위해서다.
  set_state() 로는 pending_approval → running 에 들어갈 수 없다(내부 호출자도 run()을 쓴다).
  cancel()  — 사용자가 취소. pending_approval이면 즉시 failed + 토큰 소거(모델은 부르지 않는다).
              running이면 cancel_requested_at만 남기고 state는 running 유지 — 워커가 집어 정리한다.
              done/failed는 409, 없는 id는 404. 두 경우 모두 cancel_requested_at을 남겨 관측 가능하다.

승인 무효화의 커밋 경계(v0.4.0)
  (i) 승인 뒤 내용이 바뀐 경우의 무효화 UPDATE는 **판정 트랜잭션과 분리해 자기 트랜잭션으로 커밋**한
  뒤에 409 `payload_changed`를 만든다. 판정 트랜잭션 안에서 지우면, 응답을 만들다(직렬화·전송) 예외가
  나 `with connect()`가 롤백할 때 무효화까지 사라져 무효가 되어야 할 토큰이 살아남는다.
  반대로 (iii) 정상 경로(판정·승인 소비·state 전이)는 **한 트랜잭션 그대로**다 — 쪼개면 판정과 승인
  소비 사이에 다른 실행이 끼어들어 이중 실행이 생긴다.
  무효화 UPDATE는 CAS다(`WHERE id=? AND COALESCE(approved_hash,'')=? AND state='pending_approval'`).
  그 사이 다시 승인·실행됐으면 0행으로 끝나 새 승인을 건드리지 않고, 최신 행으로 다시 판정해 응답한다.
  무효화 사유는 `invalidated_reason`·`invalidated_at`에 남긴다 — 무효화는 응답보다 먼저 확정되므로
  그 409를 받지 못한 클라이언트는 이후 `/run`에서 409 `approval_invalidated`(extra.reason)로 원인을
  알 수 있다. 그래서 409 자체는 best-effort다(docs/DECISIONS.md 20).

실행 회차(attempt, v0.4.0)
  `/run`이 running으로 올릴 때 `attempt`를 +1 한다. 워커의 evidence 갱신은 `WHERE id=? AND attempt=?`를
  걸어, 타임아웃으로 포기한 1회차 호출이 늦게 깨어나도 재승인된 2회차 행의 증거를 덮어쓰지 않는다
  (불일치면 그냥 버리고 로그만 남긴다 — 별도 테이블 없음).

actionHash 정의(docs/CONTRACT-ALIGNMENT.md): 실행에 영향을 주는 필드만 정규화해 sha256.
  {"id", "requestId", "conversationId", "title", "message", "payload"} — 상태·시각·결과·에러는 넣지 않는다.
  payload는 값 전체를 넣는다(워커가 payload.provider·payload.model을 읽는다).
  승인 화면에서 사용자가 본 내용과 실제 실행될 내용을 묶는 장치다.

같은 request_id로 다시 만들면 새 행을 만들지 않고 기존 작업을 돌려준다(멱등) — 단, 이번 요청의
내용(actionHash)이 기존 작업과 같을 때만이다. 같은 request_id로 제목·메시지·payload가 다르면
409 'request_conflict'로 거부한다(화면이 본 내용과 저장된 내용이 갈라지지 않게).
DB 연결은 호출자가 넘긴다(app.py의 connect()). 화면은 닷 담당이 이 API를 읽도록 바꾼다.

워커(worker.py)는 /run으로 running이 된 작업 중 아직 집히지 않은 것(started_at IS NULL)을
집어 처리하고 result에 응답 본문, finished_at에 끝난 시각을 남긴다. 상태 전이는 그대로다.

승인 만료(TTL)
  approve()가 approval_expires_at(UTC ISO)을 남긴다. 기본 30분(HARU_APPROVAL_TTL_SEC, 0 이하는 1800).
  만료 뒤 run()은 409 'approval_expired'로 거부하고 approval_token·approval_expires_at을 지운다.
  **state는 pending_approval 그대로 둔다**(클라이언트가 아는 상태 이름을 늘리지 않는다).
  만료 검사는 **fail-closed**다 — approval_expires_at을 읽을 수 없으면(NULL·빈 문자열·손상) 만료로 본다.
  승인 게이트가 묻는 것은 "이 승인이 아직 유효함을 증명할 수 있는가"이고, 증명할 수 없으면 실행하지
  않는다(모델을 부르지 않는 쪽이 안전). 승인 자체가 없는 작업은 토큰·approved_at 검사에서 먼저 409로
  끝나므로 만료 검사까지 오지 않는다. running 행의 안전망(approval_window_passed)은 다르다 —
  /run이 running으로 올릴 때 만료 시각을 지우므로 정상 running 행은 NULL이고, 거기서 NULL을 만료로
  보면 모든 정상 작업이 실행되지 않는다. 그래서 그 함수는 **값이 있을 때만** 판정한다.

재시작 복구
  recover_orphans()가 시작 시 한 번 돈다. `running AND started_at IS NOT NULL`은 결과를 알 수 없으므로
  failed + 안내 문구로 내린다(자동 재실행 없음). `started_at IS NULL`인 running은 워커가 이어 집는다.

실패 사유 코드(error_code → 응답 errorCode)
  복구·만료처럼 "다시 눌러도 되는가"를 사람 문구만으로 판단하기 어려운 종료에 기계용 이름을 붙인다.
    recovery_unknown_result  재시작 복구(처리 시작됨) — 결과가 반영됐을 수 있다. 새로 실행 전에 확인.
    recovery_cancelled       재시작 복구(취소 요청 있음) — 결과는 반영하지 않았다.
    approval_expired         승인 유효 시간이 지나 워커가 집기 전에 실행 자격을 잃었다(모델 미호출).
    cancelled                사용자가 취소(실행 전).
    provider_timeout         응답 대기가 끝났을 뿐, 모델 호출이 중단됐다고 보장할 수 없다(자동 재실행 없음).
    timed_out_after_cancel   취소가 접수된 뒤에 응답 대기가 끝나 마감(결과는 반영 안 함, 타임아웃 사실은 남김).
    evidence_write_failed    호출 전 증거 기록 실패 — 모델을 부르지 않았다(fail-closed).
    evidence_incomplete      호출 뒤 증거 갱신 실패 — 결과는 남기고 표시만 했다(done + code).
    orphan_running_no_approval  승인을 소비하지 않은 running 행을 워커가 정리했다(모델 미호출).
  그 밖의 실패(모델 오류 등)는 NULL이다.

동시 승인
  approve()의 UPDATE는 state='pending_approval'과 방금 읽은 approval_token을 함께 조건으로 건다.
  같은 순간에 두 번 들어온 승인은 한 번만 레코드를 남기고, 나머지는 409 'approval_race'다.
  (이미 승인된 뒤 사용자가 다시 승인하는 것은 정상 동작이므로 새 토큰을 발급한다. 다만 이 요청이
   시작된 뒤에 만들어진 승인은 '동시에 들어온 같은 승인'으로 보고 거부한다 — request_started_at.)
"""

import hashlib
import math
import hmac
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

import evidence as evidence_store

STATES = ('pending_approval', 'running', 'done', 'failed')
TRANSITIONS = {
    'pending_approval': ('running', 'failed'),
    'running': ('done', 'failed'),
    'done': (),
    'failed': (),
}
MAX_TITLE = 200
MAX_REQUEST_ID = 200
LIST_DEFAULT = 50

# 승인 유효 시간(초). HARU_APPROVAL_TTL_SEC로 바꾼다. 0 이하·해석 불가는 기본값.
DEFAULT_APPROVAL_TTL_SEC = 1800

# 재시작 복구가 running(처리 시작됨) 작업에 남기는 문구. 자동 재실행은 하지 않는다.
# 문구의 핵심: "실패했으니 다시 눌러라"가 아니라 **새로 실행하기 전에 결과부터 확인하라**(이중 실행 방지).
RECOVERY_ERROR = (
    '실행 중 서버가 재시작되어 결과가 반영됐는지 확인할 수 없어요. '
    '이미 반영됐다면 새로 실행하는 순간 같은 일이 두 번 일어나니, 새로 실행하기 전에 결과부터 확인해 주세요. '
    '자동으로 다시 실행하지 않았습니다.'
)
RECOVERY_ERROR_CODE = 'recovery_unknown_result'

# 승인 유효 시간이 지나 워커가 집기 전에 실행 자격을 잃은 작업(모델을 부르지 않았다).
# 실행된 것이 없으므로 반영된 결과도 없지만, 확인 없이 다시 누르지 않도록 같은 규칙으로 안내한다.
APPROVAL_EXPIRED_ERROR = (
    '승인 유효 시간이 지나 실행하지 않았어요. '
    '이 작업은 모델을 부르지 않았지만, 같은 내용을 다른 곳에서 이미 실행했을 수 있으니 '
    '새로 실행하기 전에 결과부터 확인해 주세요. 자동으로 다시 실행하지 않았습니다.'
)
APPROVAL_EXPIRED_ERROR_CODE = 'approval_expired'

# 승인 유효 시각을 읽을 수 없을 때(빈 값·손상). fail-closed — 실행하지 않고 다시 승인받는다.
# "30분이 지났다"고 단정할 수 없으므로 지난 시각일 때와 문구를 구분한다(같은 code).
APPROVAL_WINDOW_UNKNOWN_ERROR = (
    '승인 유효 시간을 확인할 수 없어 실행하지 않았어요(저장된 승인 시각이 없거나 손상됐어요). '
    '아직 실행되지 않았으니 결과가 반영된 것은 없습니다. 다시 승인해 주세요.'
)

# /run이 body로 받는 expectedActionHash(앱이 본 해시)의 형식.
ACTION_HASH_PATTERN = re.compile(r'^[0-9a-fA-F]{64}$')


def approval_token_hash(token):
    """DB에 저장할 승인 토큰 해시(sha256 hex). 원문은 approve 응답으로 1회만 나간다."""
    return hashlib.sha256(token.encode('utf-8')).hexdigest()

# 승인 뒤 **서버 쪽** payload가 실제로 바뀐 경우(v0.3.0) — 승인 자체를 무효로 만든다.
# 앱이 보낸 해시가 낡은 경우(아래)와 구분한다: 이쪽은 서버가 승인 화면과 다른 내용을 들고 있다.
PAYLOAD_CHANGED_CODE = 'payload_changed'
PAYLOAD_CHANGED_ERROR = (
    '승인한 내용이 바뀌어 새로 승인해야 합니다. 저장된 작업 내용이 승인 화면에서 본 것과 달라 이 승인은 무효가 되었어요. '
    '작업을 다시 조회해 내용을 확인한 뒤 새로 승인해 주세요.'
)

# 앱이 보낸 해시만 낡은 경우 — 서버 내용은 승인한 그대로이고 토큰도 살아 있으므로 실행만 보류한다.
ACTION_MISMATCH_CODE = 'action_mismatch'
ACTION_MISMATCH_ERROR = (
    '앱이 본 actionHash와 지금 작업 내용이 달라요. 앱이 낡은 화면을 들고 있을 수 있으니 '
    '작업을 다시 읽어 새 actionHash로 새로 승인해 주세요.'
)

# 무효화 CAS가 재시도 안에서도 계속 0행일 때(v0.4.1) — 드문 경합이다. 이때 `payload_changed`를
# 내면 "승인이 무효가 됐다"고 말하면서 토큰은 그대로 살아 있다(거짓). 그래서 경합 자체를 코드로 낸다
# — 같은 `approval_race`를 쓰되 문구는 무효화 여부를 단정하지 않는다.
APPROVAL_RACE_CODE = 'approval_race'
APPROVAL_RACE_CONTENTION_ERROR = '승인 상태가 계속 바뀌고 있어요. 잠시 뒤 다시 확인해 주세요.'

# 승인이 **이미** 무효화된 뒤에 실행을 시도한 경우(v0.4.0).
# 무효화는 응답보다 먼저 커밋되므로(그래야 응답이 유실되어도 무효화가 남는다) 409를 받지 못한
# 클라이언트가 올 수 있다. 그때 "승인되지 않았어요"만 보이면 이유를 알 수 없으므로,
# 남겨 둔 invalidated_reason으로 원인을 알려 준다.
APPROVAL_INVALIDATED_CODE = 'approval_invalidated'
APPROVAL_INVALIDATED_ERROR = (
    '이 작업의 승인은 이미 무효가 되었어요(이유: %s). 그때 안내(409)를 받지 못했을 수 있습니다. '
    '작업을 다시 조회해 내용을 확인한 뒤 새로 승인해 주세요. 자동으로 다시 실행하지 않았습니다.'
)
# invalidated_reason의 사람용 설명(모르는 값은 그대로 보여 준다).
INVALIDATION_REASONS = {
    'payload_changed': '승인한 뒤 저장된 작업 내용이 바뀜',
}

# 워커의 응답 대기(타임아웃)로 끝난 작업(v0.3.0). 데몬 스레드 join만 끝난 것이라
# **모델 호출이 실제로 중단됐다고 보장할 수 없다** — "작업 중단"이라고 적으면 거짓이다.
PROVIDER_TIMEOUT_CODE = 'provider_timeout'
PROVIDER_TIMEOUT_TEXT = '응답 대기가 끝났을 뿐 모델 호출이 실제로 중단됐다고 보장할 수 없습니다. 자동 재실행하지 않았습니다.'

# 타임아웃으로 끝나도 그때까지 받은 텍스트를 result에 남긴다(v0.4.3).
# state는 failed 그대로이고, 클라이언트는 partial·partialChars·finishReason으로 "부분 응답 + 실패 사유"를
# 구분해 본다. 새 state는 만들지 않는다(클라이언트가 아는 상태 이름은 그대로).
PARTIAL_FINISH_REASON = 'timeout'

# 실행 중 취소가 접수된 뒤에 응답 대기 상한이 지나 마감된 작업(v0.4.2).
# 취소가 먼저 접수됐으므로 종료 사유는 취소("결과를 반영하지 않았다")이고, 타임아웃이 있었다는 사실은
# code로 구분해 남긴다(evidence.timedOutAt에도 그 시각이 남는다).
TIMEOUT_AFTER_CANCEL_CODE = 'timed_out_after_cancel'
TIMEOUT_AFTER_CANCEL_ERROR = (
    '실행 중 취소가 접수된 뒤에 응답 대기 시간이 끝나 작업을 실패로 마감했어요. '
    '결과는 반영하지 않았습니다. 다만 응답 대기가 끝났을 뿐 모델 호출이 실제로 중단됐다고 보장할 수 없으니, '
    '새로 실행하기 전에 결과부터 확인해 주세요. 자동 재실행하지 않았습니다.'
)


# 타임아웃으로 끝난 작업을 같은 requestId로 다시 만들려 할 때(자동 재시도 금지).
# 그 모델 호출이 백그라운드에서 계속됐을 수 있으므로 새 실행은 새 requestId로만 연다.
TIMEOUT_RETRY_CODE = 'request_after_timeout'
TIMEOUT_RETRY_ERROR = (
    '같은 requestId의 작업이 응답 대기 종료(타임아웃)로 끝났어요. 그 모델 호출은 실제로 계속됐을 수 있어 '
    '같은 requestId로 자동 재실행하지 않습니다. 결과가 이미 반영됐는지 먼저 확인하고, '
    '새로 실행하려면 requestId를 새로 만들어 주세요.'
)

# 증거(evidence) 기록 실패(v0.3.0) — 호출 **전** 기록이 실패하면 모델을 부르지 않는다(fail-closed).
# 지금은 관측 누락이지만, 외부 부작용을 내는 작업에서는 "기록 없는 실행"이 곧 감사 불가가 된다.
EVIDENCE_WRITE_FAILED_CODE = 'evidence_write_failed'
EVIDENCE_WRITE_FAILED_ERROR = (
    '실행 전에 실행 기록(증거)을 남기지 못해 모델을 호출하지 않았어요. '
    '기록 없는 실행은 나중에 확인할 수 없으므로 실행하지 않습니다. 서버 저장 공간·DB 상태를 확인한 뒤 다시 실행해 주세요.'
)
# 호출 **뒤** 기록 갱신 실패 — 실행은 이미 일어나 되돌릴 수 없다. 결과는 남기고 표시만 한다.
EVIDENCE_INCOMPLETE_CODE = 'evidence_incomplete'

# 승인 없이 running이 된 비정상 행(v0.3.0). 승인을 소비한 정상 running 행과 구분한다.
ORPHAN_RUNNING_CODE = 'orphan_running_no_approval'
ORPHAN_RUNNING_ERROR = (
    '승인 기록 없이 실행 중(running)으로 남아 있던 작업이라 실행하지 않고 정리했어요. '
    '모델을 호출하지 않았습니다. 새로 실행하려면 작업을 다시 만들고 승인해 주세요.'
)

# 옛 running 행 구제(approved_at → approval_consumed_at)는 추정이다 — 기본은 끔(v0.4.1).
# 코드가 시작한 DB에서 추정으로 실행 자격을 만들어 주지 않는다(모르는 행은 failed로 내린다).
LEGACY_RESCUE_ENV = 'HARU_LEGACY_RESCUE'


def legacy_rescue_enabled():
    """옛 running 행 구제를 할지. 기본 꺼짐 — 출처가 확인된 DB에서만 `HARU_LEGACY_RESCUE=1`."""
    return (os.environ.get(LEGACY_RESCUE_ENV) or '').strip().lower() in ('1', 'true', 'yes', 'on')

# 사용자가 실행 전에 취소한 작업에 남기는 문구(모델은 부르지 않았다).
CANCEL_ERROR = '사용자가 실행 전에 취소했어요.'
CANCEL_ERROR_CODE = 'cancelled'

# 실행 중 취소(A-11) — 워커가 취소 요청을 본 시점에 따라 남기는 문구.
# 전: 모델을 아예 부르지 않았다. 후: 모델 호출은 끝났지만 결과를 반영하지 않았다(부수효과 없음).
CANCEL_BEFORE_CALL_ERROR = '실행 전에 취소되어 모델을 호출하지 않았어요.'
CANCEL_AFTER_CALL_ERROR = '실행 중 취소되었어요. 모델 호출은 이미 끝났고, 결과는 반영하지 않았습니다.'
# 취소 요청을 받은 채 서버가 재시작된 경우(recover_orphans). 결과를 반영하지 않았다는 점은 같다.
# 다만 모델 호출은 끝났을 수 있으므로 새로 실행 전에 확인하라는 규칙을 같이 쓴다.
CANCEL_RECOVERED_ERROR = (
    '취소 요청 뒤 서버가 재시작되어 결과를 반영하지 않았어요. '
    '다만 모델 호출은 이미 끝났을 수 있으니, 새로 실행하기 전에 결과부터 확인해 주세요. '
    '자동으로 다시 실행하지 않았습니다.'
)
CANCEL_RECOVERED_ERROR_CODE = 'recovery_cancelled'


class JobError(Exception):
    """API로 그대로 돌려줄 오류(status + 한국어 메시지 + 선택적 기계용 code + 추가 필드).

    `extra`는 응답 본문에 그대로 실린다 — 화면이 스스로 갱신할 수 있게 현재 actionHash를
    함께 보내야 하는 경우(`action_mismatch`)에 쓴다.
    """

    def __init__(self, message, status=400, code=None, extra=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.extra = dict(extra or {})


def _now():
    # 초 단위로는 전이가 같은 초에 일어나면 updated_at이 안 보이므로 밀리초까지 쓴다.
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def now_iso():
    """다른 모듈(app.py)이 요청 도착 시각을 같은 형식으로 찍을 때 쓴다."""
    return _now()


def _digest_eq(a,b):
    return hmac.compare_digest(str(a).encode('utf-8','surrogatepass'),str(b).encode('utf-8','surrogatepass'))


def approval_ttl_sec():
    """승인 유효 시간(초). HARU_APPROVAL_TTL_SEC이 없거나 0 이하·해석 불가면 1800."""
    raw = (os.environ.get('HARU_APPROVAL_TTL_SEC') or '').strip()
    if not raw:
        return DEFAULT_APPROVAL_TTL_SEC
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_APPROVAL_TTL_SEC
    if not math.isfinite(value) or value <= 0 or value > 86400:  # NaN·inf·0 이하·1일 초과
        return DEFAULT_APPROVAL_TTL_SEC
    return value


def _ttl_label(seconds):
    """'30분'처럼 사람이 읽는 길이. 분으로 떨어지지 않으면 초로 쓴다."""
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        seconds = DEFAULT_APPROVAL_TTL_SEC
    if not math.isfinite(seconds) or seconds <= 0:
        seconds = DEFAULT_APPROVAL_TTL_SEC
    if seconds >= 60 and abs(seconds / 60 - round(seconds / 60)) < 1e-9:
        return '%d분' % int(round(seconds / 60))
    return '%g초' % seconds


def _parse_iso(text):
    """우리가 쓴 UTC ISO(밀리초)를 datetime으로. 해석 못 하면 None."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        value = datetime.fromisoformat(text.strip())
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


def _expired(expires_at, now=None):
    """승인 만료 여부(fail-closed). NULL·빈 문자열·해석 불가한 값은 **만료**로 본다.

    "읽을 수 없음"은 "아직 유효함을 증명할 수 없음"이다. 증명할 수 없는 승인으로 모델을 부르면
    승인 화면이 본 내용과 다른 실행이 열릴 수 있으므로, 실행하지 않는 쪽(fail-closed)을 고른다.
    승인 기록이 아예 없는 작업은 run()이 토큰·approved_at 검사에서 먼저 409로 끝낸다.
    """
    value = _parse_iso(expires_at)
    if value is None:
        return True
    current = _parse_iso(now) if isinstance(now, str) else (now or datetime.now(timezone.utc))
    return current >= value


def approval_window_passed(expires_at):
    """running 행의 안전망: 저장된 만료 시각이 **있고** 지났을 때만 True.

    /run이 running으로 올릴 때 approval_expires_at을 지우므로 정상 running 행의 값은 NULL이다.
    여기서 NULL·손상 값을 만료로 보면 승인을 마친 모든 작업이 실행되지 않는다 — 이 함수는
    값이 있을 때만 판정한다(fail-closed 판단은 실행을 여는 run()의 몫이다).
    """
    value = _parse_iso(expires_at)
    if value is None:
        return False
    return datetime.now(timezone.utc) >= value


def _approval_window_label(approved_at, expires_at):
    """메시지에 쓸 승인 유효 시간. 저장된 승인~만료 폭이 있으면 그 값, 없으면 설정값."""
    start, end = _parse_iso(approved_at), _parse_iso(expires_at)
    if start and end and end > start:
        return _ttl_label((end - start).total_seconds())
    return _ttl_label(approval_ttl_sec())


def _begin_write(con):
    """읽기·판정·UPDATE를 **한 트랜잭션**으로 묶기 시작한다(v0.3.0).

    sqlite3은 SELECT로는 트랜잭션을 열지 않으므로, 명시적으로 BEGIN IMMEDIATE로 쓰기 잠금을
    먼저 잡는다. 그래야 해시를 대조한 시점과 UPDATE 사이에 다른 연결이 payload를 바꿀 수 있는
    창이 생기지 않는다(다른 연결의 쓰기는 이 트랜잭션이 끝날 때까지 기다린다).
    호출자가 이미 트랜잭션을 열었으면 그 트랜잭션을 그대로 쓴다.
    """
    if not con.in_transaction:
        con.execute('BEGIN IMMEDIATE')


def valid_state(state):
    return state in STATES


def _decode_payload(raw):
    try:
        return json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return raw or ''


def _message(row):
    """실제로 실행될 작업 메시지(워커가 모델에 보내는 것과 같은 규칙: payload.message → title)."""
    payload = _decode_payload(row['payload'])
    if isinstance(payload, dict):
        message = payload.get('message')
        if isinstance(message, str) and message.strip():
            return message.strip()
    return (row['title'] or '').strip()


def action_hash(row):
    """작업 내용의 sha256 hexdigest(64자 소문자). 상태·시각·결과·에러는 넣지 않는다.

    payload는 **값 전체**를 넣는다. 워커가 실행할 때 payload.provider·payload.model을 실제로
    읽으므로(worker.job_provider), message만 해시하면 승인 뒤 provider/model만 바꾼 작업이
    해시 대조를 통과해 승인 화면에서 본 것과 다른 제공자(외부 API 포함)로 실행된다.
    payload가 객체가 아닌 행(비정형)은 {}로 본다.
    """
    payload = _decode_payload(row['payload'])
    message = payload.get('message') if isinstance(payload, dict) else None
    body = {
        'id': row['id'],
        'requestId': row['request_id'] or '',
        'conversationId': row['conversation_id'] or '',
        'title': row['title'] or '',
        'message': message if isinstance(message, str) else '',
        # 실행에 영향을 주는 나머지 payload 값(provider·model 등).
        'payload': payload if isinstance(payload, (dict, list)) else {},
    }
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def _row(row):
    """API로 내보내는 작업 모양. approval_token 자체는 절대 밖으로 내보내지 않는다."""
    keys = row.keys()
    approved_at = row['approved_at'] if 'approved_at' in keys else None
    error_code = row['error_code'] if 'error_code' in keys else None
    result_text = row['result'] if 'result' in keys else None
    # 실패한 작업의 result는 **부분 응답**이다(v0.4.3 — 타임아웃으로 끊긴 호출이 그때까지 받은 텍스트).
    # 성공(done)한 result와 섞이지 않게 partial로 표시하고, 왜 끝났는지를 finishReason에 적는다.
    partial = bool(result_text) and row['state'] == 'failed'
    return {
        'id': row['id'],
        'requestId': row['request_id'],
        'conversationId': row['conversation_id'],
        'title': row['title'],
        'state': row['state'],
        'payload': _decode_payload(row['payload']),
        # 승인 화면이 보여 주는 내용(실행될 메시지). 닷 v0.2 클라이언트가 이 필드를 요구한다.
        'summary': _message(row),
        # 승인 화면에서 본 내용 ↔ 실제 실행 내용을 묶는 해시. 단건·목록 모두에 싣는다.
        'actionHash': action_hash(row),
        'error': row['error'],
        # 기계용 실패 사유(없으면 null). 문구를 해석하지 않고도 "결과가 반영됐을 수 있나"를 알게 한다.
        # recovery_unknown_result · recovery_cancelled · approval_expired · cancelled
        'errorCode': row['error_code'] if 'error_code' in keys else None,
        # 워커가 남긴 실행 결과와 시각(없으면 null). 토큰은 여기에도 싣지 않는다.
        'result': result_text,
        # 부분 결과(v0.4.3): failed인데 result가 남아 있으면 그 텍스트는 완성이 아니다.
        # 앱은 partial로 "잘린 답"을 구분해 보여 주고, 완료된 답처럼 이력에 넣지 않는다.
        'partial': partial,
        'partialChars': len(result_text) if partial else None,
        # 왜 끝났는가 — 지금은 타임아웃(provider_timeout)으로 남긴 부분 응답뿐이다.
        'finishReason': (PARTIAL_FINISH_REASON if partial else None),
        'startedAt': row['started_at'] if 'started_at' in keys else None,
        'finishedAt': row['finished_at'] if 'finished_at' in keys else None,
        # 실행 중 취소 요청 시각(A-11). 없으면 null. running+값이면 "취소 접수, 워커가 정리 중"이다.
        'cancelRequestedAt': row['cancel_requested_at'] if 'cancel_requested_at' in keys else None,
        # evidence(모델 호출 메타데이터)는 **내보내지 않는다** — 내부 관측용이고 응답 계약이 아니다
        # (docs/API.md "실행 증거"). 여기에 키를 추가하면 원문이 섞여 나갈 여지가 생긴다.
        'approved': bool(approved_at),
        'approvedAt': approved_at,
        # 승인 유효 시각(UTC ISO). 만료된 뒤에는 null(지웠다). 토큰은 여기에도 싣지 않는다.
        'approvalExpiresAt': row['approval_expires_at'] if 'approval_expires_at' in keys else None,
        # 실행 회차(v0.4.0). /run이 running으로 올릴 때 +1 — 늦은 결과 귀속을 가른다.
        'attempt': row['attempt'] if 'attempt' in keys else 0,
        # 승인이 무효가 된 이유·시각(v0.4.0). 무효화 뒤에는 토큰이 없으므로, 앱이 이유를 볼 수 있는 곳은 여기다.
        'invalidatedReason': row['invalidated_reason'] if 'invalidated_reason' in keys else None,
        'invalidatedAt': row['invalidated_at'] if 'invalidated_at' in keys else None,
        # 타임아웃(provider_timeout)은 "모델 호출이 중단됐다"고 보장할 수 없다 — 외부 부작용이
        # 실제로 일어났을 수 있다는 표시(v0.4.0). 자동 재실행 금지 규칙과 함께 본다.
        # 취소 뒤에 타임아웃으로 마감된 작업(timed_out_after_cancel, v0.4.2)도 같은 불확실성을 안고 있다.
        'sideEffectUnknown': (error_code in (PROVIDER_TIMEOUT_CODE, TIMEOUT_AFTER_CANCEL_CODE)),
        'created_at': row['created_at'],
        'updated_at': row['updated_at'],
    }


def _as_id(job_id):
    try:
        return int(job_id)
    except (TypeError, ValueError):
        raise JobError('작업 id가 올바르지 않아요.', status=400)


# approval_token · approved_at · approved_hash는 migrate()가 보장하는 컬럼이라 항상 같이 읽는다.
# attempt·invalidated_reason·invalidated_at은 v0.4.0 컬럼이다(migrate가 붙인다).
_COLUMNS = ('id, request_id, conversation_id, title, state, payload, error, error_code, approval_token, approved_at, '
            'approved_hash, approval_expires_at, approval_consumed_at, attempt, invalidated_reason, invalidated_at, '
            'result, started_at, finished_at, cancel_requested_at, created_at, updated_at')


def get(con, job_id):
    job_id = _as_id(job_id)
    row = con.execute('SELECT %s FROM jobs WHERE id = ?' % _COLUMNS, (job_id,)).fetchone()
    if row is None:
        raise JobError('그 작업을 찾지 못했어요: %s' % job_id, status=404)
    return _row(row)


def get_by_request(con, request_id):
    if not request_id:
        return None
    row = con.execute(
        'SELECT %s FROM jobs WHERE request_id = ? ORDER BY id LIMIT 1' % _COLUMNS, (request_id,)
    ).fetchone()
    return _row(row) if row else None


def _candidate_hash(job_id, title_text, body, request_id, conversation_id):
    """아직 저장되지 않은 요청 내용을 기존 행과 같은 모양으로 해시한다(멱등 재전송 판정용).

    action_hash()와 같은 함수를 쓰므로 필드·정규화 규칙이 한 곳에만 있다.
    id는 비교 대상 행의 id를 그대로 넣어, 나머지 필드만 비교되게 한다.
    """
    return action_hash({
        'id': job_id,
        'request_id': request_id or '',
        'conversation_id': conversation_id or '',
        'title': title_text or '',
        'payload': json.dumps(body, ensure_ascii=False),
    })


def _existing_for_request(con, request_id, title_text, body, conversation_id):
    """같은 request_id의 기존 작업. 내용이 다르면 409 request_conflict.

    타임아웃(provider_timeout)으로 끝난 작업은 같은 requestId 재전송을 409로 거부한다(v0.3.0) —
    그 모델 호출이 실제로 계속됐을 수 있어 조용히 같은 작업을 돌려주면 "다시 실행됐다"로 읽힌다.
    취소 뒤에 타임아웃으로 마감된 작업(timed_out_after_cancel, v0.4.2)도 같다.
    자동 재시도 금지: 새 실행은 새 requestId로만 연다.
    """
    if not request_id:
        return None
    row = con.execute(
        'SELECT %s FROM jobs WHERE request_id = ? ORDER BY id LIMIT 1' % _COLUMNS, (request_id,)
    ).fetchone()
    if row is None:
        return None
    if action_hash(row) != _candidate_hash(row['id'], title_text, body, request_id, conversation_id):
        raise JobError(
            '같은 requestId로 이미 다른 내용의 작업이 있어요. 새 작업이면 requestId를 새로 만들어 주세요.',
            status=409,
            code='request_conflict',
        )
    if (row['error_code'] or '') in (PROVIDER_TIMEOUT_CODE, TIMEOUT_AFTER_CANCEL_CODE):
        raise JobError(TIMEOUT_RETRY_ERROR, status=409, code=TIMEOUT_RETRY_CODE,
                       extra={'jobId': row['id']})
    job = _row(row)
    job['duplicated'] = True
    return job


def create(con, title=None, payload=None, request_id=None, conversation_id=None, message=None):
    """작업 1건 등록(pending_approval).

    - title이 없으면 message 앞부분을 제목으로 쓴다. 둘 다 없으면 400.
    - request_id가 이미 있으면 새로 만들지 않고 그 작업을 돌려준다(created=False) —
      단, 이번 요청의 내용(actionHash)이 기존 작업과 같을 때만이다.
      같은 request_id로 다른 내용을 보내면 409 'request_conflict'다(조용히 다른 작업을
      돌려주면 화면이 본 내용과 저장된 내용이 갈라진다).
    """
    if request_id is not None and (type(request_id) is not str or len(request_id.strip()) > MAX_REQUEST_ID):
        raise JobError('requestId가 올바르지 않아요.', status=400)
    request_id = (request_id or '').strip() or None
    if not isinstance(payload, (dict, list)) and payload is not None:
        raise JobError('payload는 JSON 객체나 배열이어야 해요.', status=400)

    text = (title or '').strip() or (message or '').strip()
    if not text:
        raise JobError('title 또는 message가 필요해요.', status=400)
    title_text = text.replace('\n', ' ')[:MAX_TITLE]

    body = dict(payload) if isinstance(payload, dict) else {}
    if message is not None:
        body.setdefault('message', message)
    if request_id:
        body.setdefault('requestId', request_id)
    if conversation_id:
        body.setdefault('conversationId', conversation_id)

    existing = _existing_for_request(con, request_id, title_text, body, conversation_id)
    if existing is not None:
        return existing, False

    now = _now()
    try:
        cur = con.execute(
            'INSERT INTO jobs (request_id, conversation_id, title, state, payload, created_at, updated_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?)',
            (request_id, (conversation_id or None), title_text, 'pending_approval',
             json.dumps(body, ensure_ascii=False), now, now),
        )
    except sqlite3.IntegrityError:
        # 같은 request_id가 동시에 들어온 경우 — 먼저 들어간 것을 돌려준다(내용이 같을 때만).
        existing = _existing_for_request(con, request_id, title_text, body, conversation_id)
        if existing is not None:
            return existing, False
        raise
    job = get(con, cur.lastrowid)
    job['duplicated'] = False
    return job, True


def approve(con, job_id, expected_hash=None, request_started_at=None):
    """사용자가 앱에서 실행을 승인한다 → (job, approval_token, action_hash).

    - pending_approval 작업만 승인할 수 있다(실행 중·끝난 작업은 409).
    - body의 expectedActionHash(승인 화면이 본 해시)가 현재 내용의 해시와 같아야 한다.
      다르면 409 — 화면이 낡았다는 뜻이므로 새로 읽고 다시 승인받아야 한다.
    - 승인 시점의 해시를 approved_hash에 저장한다(실행 직전에 다시 대조한다).
    - 승인 유효 시각(approval_expires_at)을 함께 남긴다(기본 30분, HARU_APPROVAL_TTL_SEC).
    - 다시 승인하면 토큰을 새로 발급해 이전 토큰을 무효로 만든다.
    - 토큰은 응답으로 1회만 나가고 job 객체에는 싣지 않는다. DB에는 해시만 남는다.
    - 동시 승인(A-12): UPDATE는 state='pending_approval'과 방금 읽은 approval_token을 함께 조건으로 건다.
      같은 순간에 들어온 두 번째 승인은 rowcount 0으로 끝나고 409 'approval_race'가 된다
      (이미 있는 승인은 건드리지 않는다). request_started_at(이 요청이 시작된 시각)이 있으면
      그 뒤에 만들어진 승인도 같은 승인으로 보고 거부한다 — 두 요청이 동시에 읽고 순서대로 쓴 경우까지 막는다.
    """
    job_id = _as_id(job_id)
    _begin_write(con)
    row = con.execute('SELECT %s FROM jobs WHERE id = ?' % _COLUMNS, (job_id,)).fetchone()
    if row is None:
        raise JobError('그 작업을 찾지 못했어요: %s' % job_id, status=404)
    if row['state'] != 'pending_approval':
        raise JobError(
            '이미 %s 상태라 승인할 수 없어요. 실행 전(pending_approval) 작업만 승인할 수 있어요.'
            % row['state'],
            status=409,
        )
    expected = expected_hash.strip().lower() if isinstance(expected_hash, str) else ''
    if not expected:
        raise JobError(
            'expectedActionHash가 필요해요. 승인 화면에서 본 작업의 actionHash를 body에 담아 주세요.',
            status=400,
        )
    current = action_hash(row)
    if not _digest_eq(expected, current):
        raise JobError('작업 내용이 바뀌었어요. 새로 승인해 주세요.', status=409, code='action_mismatch')

    # 이 요청이 시작된 뒤에 승인이 만들어졌다면, 같은 승인을 두 번 누른 것으로 본다(동시 승인).
    # 같은 밀리초에 걸친 순차 재승인은 정상 재승인이므로 "더 나중"일 때만 거부한다(approved_at > 도착 시각).
    if request_started_at and row['approved_at'] and (row['approved_at'] or '') > str(request_started_at):
        raise JobError(
            '같은 승인이 방금 처리됐어요. 새로 조회한 뒤 다시 확인해 주세요.',
            status=409,
            code='approval_race',
        )

    token = secrets.token_urlsafe(24)  # 32자 내외
    moment = datetime.now(timezone.utc)
    now = moment.isoformat(timespec='milliseconds')
    expires_at = (moment + timedelta(seconds=approval_ttl_sec())).isoformat(timespec='milliseconds')
    cur = con.execute(
        "UPDATE jobs SET approval_token = ?, approved_hash = ?, approved_at = ?, "
        "approval_expires_at = ?, invalidated_reason = NULL, invalidated_at = NULL, updated_at = ? "
        "WHERE id = ? AND state = 'pending_approval' AND approval_token IS ?",
        (approval_token_hash(token), current, now, expires_at, now, job_id, row['approval_token']),
    )
    if cur.rowcount != 1:
        # 그 사이 다른 승인이 먼저 들어와 토큰이 바뀌었다 — 그 승인은 그대로 둔다.
        raise JobError('다른 승인이 먼저 처리됐어요. 작업을 다시 조회한 뒤 승인해 주세요.',
                       status=409, code='approval_race')
    return get(con, job_id), token, current


def run(con, job_id, approval_token=None, expected_hash=None):
    """승인된 작업을 실행한다(pending_approval → running).

    v0.3.0 — 해시를 **세 개**로 나눠 판정한다.
      client_hash  = 요청 body의 expectedActionHash (앱이 본 해시, 없으면 None)
      approved_hash= 승인 시점에 저장한 해시
      current_hash = 지금 서버의 payload 해시
    (i)   approved_hash ≠ current_hash → 승인 뒤 **서버 쪽 내용이 바뀌었다.** 승인을 무효로 만든다:
          409 `payload_changed`, 승인 토큰·approved_at·approved_hash·approval_expires_at을 NULL,
          state는 pending_approval 유지(새 state 없음).
    (ii)  approved_hash = current_hash이고 client_hash만 다름 → 앱이 낡은 화면을 들고 있다.
          서버 내용은 승인한 그대로이므로 **토큰을 보존**하고 409 `action_mismatch`.
          응답에 지금 actionHash를 실어 화면이 스스로 갱신할 수 있게 한다.
    (iii) 셋이 모두 같으면 200, 실행.
    v0.2.0은 (i)도 `action_mismatch`로 답하면서 토큰을 남겼다 — "재승인하세요"라고 하면서
    원래 토큰으로 그대로 실행되는 모순이 있었다(닫 지적).

    **읽기·판정·UPDATE는 한 트랜잭션**이다(BEGIN IMMEDIATE). 판정한 뒤 UPDATE까지 다른 연결이
    payload를 바꿀 수 있는 창을 남기지 않는다.

    검사 순서: 승인 이력 → **토큰 → (형식) → 만료** → 상태 → **3자 해시 판정** → 실행.
    토큰을 먼저 보는 이유: 만료 검사가 앞에 있으면 토큰을 모르는 호출자가 남의 작업의
    승인 토큰을 지워 버릴 수 있다(만료 뒤 정리는 토큰·만료 시각을 NULL로 만든다).

    - 승인 이력이 없으면 409.
    - 토큰이 없거나 틀리면 403(해시를 hmac.compare_digest로 대조). 이때는 만료됐어도 아무것도 지우지 않는다.
    - 승인 유효 시간을 읽을 수 없거나(NULL·손상) 지났으면 409 'approval_expired' — 토큰·만료 시각을
      지우고 state는 pending_approval로 둔다(fail-closed).
    - 이미 실행 중이거나 끝났으면 409.
    - 64자 hex가 아닌 expectedActionHash는 400 'invalid_action_hash'.
    - 성공하면 승인 시각을 approval_consumed_at에 남긴다(승인을 실제로 소비했다는 증거 —
      running인데 이 값이 없는 행은 비정상으로 워커가 정리한다).
    - 마지막 UPDATE는 읽은 내용과 승인 해시를 WHERE에 함께 걸어, 어떤 이유로든 그 사이 내용이
      바뀌면 rowcount 0 → 409로 끝난다(승인 내용 = 실행 내용).
    - 토큰은 1회용이다. 실행에 성공하면 즉시 지운다(새로 실행하려면 다시 approve).
    """
    job_id = _as_id(job_id)
    # 판정과 실행을 한 트랜잭션으로 — 이 사이에 다른 연결의 쓰기는 잠긴다.
    # (iii) 정상 경로를 둘로 쪼개면 판정과 승인 소비 사이에 다른 실행이 끼어들어 이중 실행이 생긴다.
    _begin_write(con)
    row = con.execute('SELECT %s FROM jobs WHERE id = ?' % _COLUMNS, (job_id,)).fetchone()
    if row is None:
        raise JobError('그 작업을 찾지 못했어요: %s' % job_id, status=404)

    stored = row['approval_token'] or ''
    if not stored or not row['approved_at']:
        # 승인이 이미 무효화된 작업이면 이유를 알려 준다(v0.4.0) — 무효화는 응답보다 먼저 커밋되므로
        # 그 409를 받지 못한 클라이언트가 여기로 올 수 있다.
        invalidated_reason = row['invalidated_reason'] if 'invalidated_reason' in row.keys() else None
        if invalidated_reason:
            raise JobError(
                APPROVAL_INVALIDATED_ERROR % INVALIDATION_REASONS.get(invalidated_reason, invalidated_reason),
                status=409,
                code=APPROVAL_INVALIDATED_CODE,
                extra={'reason': invalidated_reason,
                       'invalidatedAt': row['invalidated_at'] if 'invalidated_at' in row.keys() else None},
            )
        raise JobError(
            '아직 승인되지 않은 작업이에요. 앱에서 먼저 승인(POST /api/jobs/%s/approve)해야 실행할 수 있어요.' % job_id,
            status=409,
        )

    given = approval_token.strip() if isinstance(approval_token, str) else ''
    if not given:
        raise JobError('승인 토큰이 필요해요. 승인할 때 받은 approvalToken을 body에 담아 주세요.', status=403)
    # 저장값은 토큰 해시다. 해시 도입 전 평문 행은 여기서 실패한다(다시 승인하면 된다).
    if not _digest_eq(approval_token_hash(given), stored):
        raise JobError('승인 토큰이 올바르지 않아요.', status=403)

    # body의 expectedActionHash(앱이 본 해시) — 형식부터 본다(토큰을 맞힌 호출자에게만 형식 안내).
    expected = None
    if expected_hash is not None:
        expected_text = expected_hash.strip() if isinstance(expected_hash, str) else ''
        if not ACTION_HASH_PATTERN.match(expected_text):
            raise JobError(
                'expectedActionHash는 64자 hex여야 해요(작업의 actionHash를 그대로 담아 주세요).',
                status=400,
                code='invalid_action_hash',
            )
        expected = expected_text.lower()

    # 승인 유효 시간이 지났거나 읽을 수 없으면 실행하지 않고 승인을 비운다(다시 승인받게 한다).
    # 새 state는 만들지 않는다. fail-closed: 값을 읽을 수 없으면 "유효함을 증명할 수 없다"로 본다.
    if _expired(row['approval_expires_at']):
        readable = _parse_iso(row['approval_expires_at']) is not None
        _clear_expired_approval(con, job_id, row)
        if readable:
            message = (
                '승인 유효 시간(%s)이 지났어요. 아직 실행되지 않았으니 결과가 반영된 것은 없습니다. 다시 승인해 주세요.'
                % _approval_window_label(row['approved_at'], row['approval_expires_at'])
            )
        else:
            message = APPROVAL_WINDOW_UNKNOWN_ERROR
        raise JobError(message, status=409, code='approval_expired')

    if row['state'] != 'pending_approval':
        raise JobError('이미 %s 상태라 실행할 수 없어요.' % row['state'], status=409)

    current_hash = action_hash(row)
    approved_hash = row['approved_hash'] or ''

    # (i) 승인 뒤 서버 쪽 내용이 실제로 바뀌었다 — 이 승인으로는 절대 실행하지 않고 승인을 무효로 만든다.
    # approved_hash가 비어 있는 옛 승인도 "승인한 내용과 지금 내용이 같음을 증명할 수 없다"로 같은 처리다.
    # 무효화는 **자기 트랜잭션으로 먼저 커밋**하고 그 뒤 409를 만든다(v0.4.0) — 판정 트랜잭션 안에서
    # 지우면 응답을 만들다 예외가 날 때 롤백되어 무효화되지 않은 토큰이 살아남는다.
    if not approved_hash or not _digest_eq(approved_hash, current_hash):
        _payload_changed_response(con, job_id, row, current_hash)

    # (ii) 앱이 보낸 해시만 다르다 — 서버 내용은 승인한 그대로다. 토큰을 보존하고 화면 갱신용 해시를 준다.
    if expected is not None and not _digest_eq(expected, current_hash):
        raise JobError(ACTION_MISMATCH_ERROR, status=409, code=ACTION_MISMATCH_CODE,
                       extra={'actionHash': current_hash})

    # 같은 순간에 다시 승인됐으면(토큰이 바뀌었다) 방금 대조한 토큰으로는 실행하지 않는다.
    # WHERE에 읽은 내용과 승인 해시를 함께 걸어, 대조와 UPDATE 사이에 내용이 바뀌어도 실행되지 않게 한다.
    # approval_consumed_at: 승인을 실제로 소비해 실행을 열었다는 증거(v0.3.0). running인데 이 값이
    # 없는 행은 승인 없이 running이 된 비정상 행으로 워커가 정리한다.
    # attempt: 실행 회차(v0.4.0). 늦게 끝난 1회차 호출의 결과가 재승인된 2회차 행에 붙지 않게,
    # 워커의 evidence UPDATE가 이 값을 조건으로 건다.
    timestamp = _now()
    # Revalidate at the consumption timestamp, not just before payload hashing.
    if _expired(row['approval_expires_at'], timestamp):
        _clear_expired_approval(con, job_id, row)
        raise JobError(
            '승인 유효 시간이 지났어요. 다시 승인해 주세요.',
            status=409, code='approval_expired',
        )
    cur = con.execute(
        "UPDATE jobs SET state = 'running', error = NULL, error_code = NULL, updated_at = ?, "
        "approval_token = NULL, approval_expires_at = NULL, approval_consumed_at = ?, "
        "attempt = COALESCE(attempt, 0) + 1, invalidated_reason = NULL, invalidated_at = NULL "
        "WHERE id = ? AND state = 'pending_approval' AND approval_token IS ? "
        "AND approved_hash = ? "
        "AND COALESCE(request_id, '') = ? AND COALESCE(conversation_id, '') = ? "
        "AND title = ? AND COALESCE(payload, '') = ? "
        "AND approval_expires_at IS ?",
        (timestamp, timestamp, job_id, row['approval_token'], current_hash,
         row['request_id'] or '', row['conversation_id'] or '', row['title'] or '',
         row['payload'] or '', row['approval_expires_at']),
    )
    if cur.rowcount != 1:
        current_row = con.execute('SELECT %s FROM jobs WHERE id = ?' % _COLUMNS, (job_id,)).fetchone()
        if current_row is not None and approval_window_passed(current_row['approval_expires_at']):
            _clear_expired_approval(con, job_id, current_row)
            raise JobError(
                '승인 유효 시간(%s)이 지났어요. 아직 실행되지 않았으니 결과가 반영된 것은 없습니다. 다시 승인해 주세요.'
                % _approval_window_label(current_row['approved_at'], current_row['approval_expires_at']),
                status=409,
                code='approval_expired',
            )
        if current_row is not None and (current_row['approved_hash'] or '') != action_hash(current_row):
            # 읽은 뒤 UPDATE 사이에 내용이 바뀌었다 — 승인 화면이 본 내용으로는 실행하지 않는다.
            _payload_changed_response(con, job_id, current_row, action_hash(current_row))
        raise JobError('작업 상태가 그 사이에 바뀌었어요. 다시 조회해 주세요.', status=409)
    con.commit()
    return get(con, job_id)


def _invalidate_approval_cas(con, job_id, approved_hash, reason, invalidated_at, approval_token=None):
    """승인을 무효화한다 — CAS(`approved_hash` 조건) + 자기 트랜잭션(v0.4.0).

    반환: (1, None) 무효화를 **커밋했다**. (0, 최신행) 그 사이 승인·상태가 바뀌어 아무것도 바꾸지 않았다.
    조건에 `state='pending_approval'`과 판정에서 읽은 `approved_hash`를 넣는다 — 다른 요청이 사이에
    다시 승인했으면(승인 해시가 다르면) 영향 행 0으로 끝나 새 승인을 건드리지 않는다.
    """
    if con.in_transaction:
        con.rollback()   # 판정 트랜잭션을 끝낸다(쓰기 잠금 반환) — 무효화만의 트랜잭션을 연다.
    _begin_write(con)
    cur = con.execute(
        'UPDATE jobs SET approval_token = NULL, approved_at = NULL, approved_hash = NULL, '
        'approval_expires_at = NULL, approval_consumed_at = NULL, '
        'invalidated_reason = ?, invalidated_at = ?, updated_at = ? '
        "WHERE id = ? AND COALESCE(approved_hash, '') = ? AND state = 'pending_approval' "
        "AND approval_token IS ?",
        (reason, invalidated_at, invalidated_at, job_id, approved_hash or '', approval_token),
    )
    if cur.rowcount == 1:
        con.commit()     # 응답을 만들기 전에 확정 — 뒤에서 무슨 예외가 나도 무효화는 남는다.
        return 1, None
    con.rollback()
    fresh = con.execute('SELECT %s FROM jobs WHERE id = ?' % _COLUMNS, (job_id,)).fetchone()
    return 0, fresh


def _payload_changed_response(con, job_id, row, current_hash):
    """(i) 승인 뒤 내용 변경 → **무효화를 커밋한 뒤** 409 payload_changed를 낸다(v0.4.0).

    CAS가 0행이면(그 사이 다시 승인·실행됨) 최신 행으로 다시 판정한다. 항상 JobError를 던진다.

    재시도(3회) 안에도 CAS가 한 번도 성공하지 못하면 **`payload_changed`를 쓰지 않는다**(v0.4.1).
    실제로는 무효화가 일어나지 않았는데(토큰 살아 있음) "승인이 무효가 됐다"고 말하게 되기 때문이다.
    그 경합은 `approval_race`(문구: 승인 상태가 계속 바뀌고 있다)로 내고 토큰은 건드리지 않는다.
    """
    for _ in range(3):
        affected, fresh = _invalidate_approval_cas(
            con, job_id, row['approved_hash'] or '', PAYLOAD_CHANGED_CODE, _now(),
            approval_token=row['approval_token'])
        if affected:
            raise JobError(PAYLOAD_CHANGED_ERROR, status=409, code=PAYLOAD_CHANGED_CODE,
                           extra={'actionHash': current_hash})
        if fresh is None:
            raise JobError('그 작업을 찾지 못했어요: %s' % job_id, status=404)
        if fresh['state'] != 'pending_approval':
            # 그 사이 누군가 실행을 열었다(내 토큰이 아니어도) — 실행은 하나만 연다.
            raise JobError('이미 %s 상태라 실행할 수 없어요.' % fresh['state'], status=409)
        fresh_current = action_hash(fresh)
        fresh_approved = fresh['approved_hash'] or ''
        if not fresh_approved or not _digest_eq(fresh_approved, fresh_current):
            # 여전히 승인 내용 ≠ 현재 내용 — 최신 값으로 다시 CAS한다.
            row, current_hash = fresh, fresh_current
            continue
        # 그 사이 (바뀐 내용으로) 새 승인이 만들어졌다 — 내 토큰은 그 승인이 아니다.
        raise JobError(ACTION_MISMATCH_ERROR, status=409, code=ACTION_MISMATCH_CODE,
                       extra={'actionHash': fresh_current})
    # 3회 연속 CAS 0행 — 무효화가 일어나지 않았으므로 payload_changed라고 말하지 않는다.
    raise JobError(APPROVAL_RACE_CONTENTION_ERROR, status=409, code=APPROVAL_RACE_CODE,
                   extra={'actionHash': current_hash})


def _invalidate_approval(con, job_id, row):
    """(옛 이름 — v0.4.0에서 `_invalidate_approval_cas`로 교체) 승인을 버린다.

    지우는 것: 승인 토큰·승인자(approved_at)·approved_hash·승인 만료 시각·approval_consumed_at.
    남기는 것: state(`pending_approval`)와 작업 내용 — 화면은 새 해시로 **다시 승인**하면 된다.
    """
    affected, _fresh = _invalidate_approval_cas(
        con, job_id, row['approved_hash'] or '', PAYLOAD_CHANGED_CODE, _now(),
            approval_token=row['approval_token'])
    return affected


def sweep_evidence(con, days=None, now=None):
    """보존 기간(기본 30일)이 지난 종료 작업의 evidence를 NULL로 지운다(v0.4.0).

    구현은 evidence 모듈 한 곳에 있다(키드 HMAC 정책과 같은 곳 — docs/DECISIONS.md 19).
    """
    return evidence_store.sweep_evidence(con, days=days, now=now)


def _clear_expired_approval(con, job_id, row):
    """만료된 승인을 비운다(토큰·만료 시각). state와 approved_at(승인 이력)은 남긴다.

    호출자(app.py)는 `with connect()` 안에서 이 함수를 지나 예외를 던지므로,
    여기서 커밋하지 않으면 롤백되어 지운 것이 사라진다.
    """
    con.execute(
        'UPDATE jobs SET approval_token = NULL, approval_expires_at = NULL, updated_at = ? '
        'WHERE id = ? AND approval_token IS ?',
        (_now(), job_id, row['approval_token']),
    )
    con.commit()


def cancel(con, job_id):
    """사용자가 작업을 취소한다(A-10 실행 전 · A-11 실행 중).

    - pending_approval: 지금처럼 즉시 failed. error=CANCEL_ERROR, 토큰·만료 시각 소거,
      finished_at 기록, result NULL (모델·제공자를 부르지 않는 순수 DB 전이).
    - running: `cancel_requested_at`만 남기고 **state는 running 그대로** 둔다. 워커가 집어
      모델 호출 전이면 호출 없이, 후면 결과를 버리고 failed로 정리한다(자동 재실행 없음).
      앱이 워커 스레드를 죽일 수 없으므로 상태를 여기서 failed로 바꾸면 실행 중인 호출과
      기록이 어긋난다 — 정리는 실행을 아는 쪽(워커)이 한다.
    - 이미 같은 요청이 접수된 running 작업을 다시 취소하면 200으로 받아 주고 시각은 처음 것
      을 유지한다(더블탭·재시도로 실패를 보이지 않게).
    - done/failed는 409, 없는 작업은 404.
    - 새 state를 만들지 않는다. 클라이언트가 아는 상태는 pending_approval/running/done/failed뿐이다.
    """
    job_id = _as_id(job_id)
    _begin_write(con)
    row = con.execute('SELECT %s FROM jobs WHERE id = ?' % _COLUMNS, (job_id,)).fetchone()
    if row is None:
        raise JobError('그 작업을 찾지 못했어요: %s' % job_id, status=404)
    now = _now()
    if row['state'] == 'running':
        cur = con.execute(
            'UPDATE jobs SET cancel_requested_at = COALESCE(cancel_requested_at, ?), updated_at = ? '
            "WHERE id = ? AND state = 'running'",
            (now, now, job_id),
        )
        if cur.rowcount != 1:
            raise JobError('작업 상태가 그 사이에 바뀌었어요. 다시 조회해 주세요.', status=409)
        return get(con, job_id)
    if row['state'] != 'pending_approval':
        raise JobError('이미 %s 상태라 취소할 수 없어요. 끝난 작업은 취소할 수 없어요.'
                       % row['state'], status=409)
    cur = con.execute(
        "UPDATE jobs SET state = 'failed', error = ?, result = NULL, finished_at = ?, updated_at = ?, "
        "error_code = ?, approval_token = NULL, approval_expires_at = NULL, "
        "cancel_requested_at = COALESCE(cancel_requested_at, ?) "
        "WHERE id = ? AND state = 'pending_approval'",
        (CANCEL_ERROR, now, now, CANCEL_ERROR_CODE, now, job_id),
    )
    if cur.rowcount != 1:
        raise JobError('작업 상태가 그 사이에 바뀌었어요. 다시 조회해 주세요.', status=409)
    return get(con, job_id)


def count_orphan_running(con):
    """승인을 소비하지 않은 채 running으로 남은 행 수(진단용 — health에 싣는다).

    NULL의 두 얼굴을 구분하기 위한 것이다(v0.3.0). /run이 pending_approval → running으로 올릴 때
    approval_consumed_at을 반드시 남기므로 **정상 running 행은 NULL이 아니다**. 값이 NULL인 running은
    승인 없이 running이 된 비정상 행이고, 워커의 sweep_orphan_running이 failed로 정리한다.
    """
    row = con.execute(
        "SELECT COUNT(*) FROM jobs WHERE state = 'running' AND approval_consumed_at IS NULL"
    ).fetchone()
    return int(row[0] if row is not None else 0)


def sweep_orphan_running(con):
    """승인 없이 running이 된 행을 failed로 정리한다(v0.3.0, v0.4.0 구제 조건 한정, v0.4.1 기본 OFF).

    옛 행 구제(`approved_at` → `approval_consumed_at`)는 **`HARU_LEGACY_RESCUE=1`일 때만** 한다(v0.4.1).
    구제는 "기능 도입 전에 승인을 거쳐 running이 된 행"이라는 **추정**이고, 코드가 시작한 DB의 행을
    추정으로 살리는 것은 안전한 기본값이 아니다. 그래서 기본(미설정)은 구제 없이 전부 failed로 내린다
    (모델은 부르지 않는다 — 모르는 실행을 계속하지 않는 쪽이 좁은 실패다). 출처가 확인된 DB에서만 켠다.

    구제를 켰을 때도 **`attempt = 0`인 행으로 한정한다**(v0.4.0): v0.4.0의 `/run`은 running으로 올리면서
    attempt를 1 이상으로 올리고 approval_consumed_at도 같이 쓰므로, attempt > 0인데 consumed가 NULL이면
    진짜 비정상이다. 구제로 덮으면 그 비정상을 "승인 있었다"로 바꿔 버린다.
    그 뒤 남은 `running AND approval_consumed_at IS NULL`(승인 기록 자체가 없는 행)만 failed로 내린다.
    모델은 부르지 않는다. 반환: failed로 정리한 건수.
    """
    now = _now()
    if legacy_rescue_enabled():
        con.execute(
            "UPDATE jobs SET approval_consumed_at = COALESCE(approved_at, updated_at, ?), updated_at = ? "
            "WHERE state = 'running' AND approval_consumed_at IS NULL AND approved_at IS NOT NULL "
            "AND COALESCE(attempt, 0) = 0",
            (now, now),
        )
    cur = con.execute(
        "UPDATE jobs SET state = 'failed', error = ?, error_code = ?, result = NULL, "
        "finished_at = ?, updated_at = ?, approval_token = NULL, approval_expires_at = NULL "
        "WHERE state = 'running' AND approval_consumed_at IS NULL",
        (ORPHAN_RUNNING_ERROR, ORPHAN_RUNNING_CODE, now, now),
    )
    con.commit()
    return cur.rowcount


def recover_orphans(con):
    """서버 기동 시 한 번: 결과를 알 수 없는 running(처리 시작됨) 작업을 failed로 내린다.

    - 대상: `state='running' AND started_at IS NOT NULL` — 워커가 모델을 부르기 시작한 뒤
      프로세스가 죽었거나 재시작된 작업. 실행이 실제로 반영됐는지 알 수 없으므로 **자동 재실행하지 않는다**
      (같은 일이 두 번 일어나는 쪽이 더 위험하다). error에 확인·재승인 안내를 남긴다.
    - `state='running' AND started_at IS NULL`(승인·실행만 되고 워커가 아직 집지 않은 것)은 건드리지 않는다
      — 워커가 이어서 집는다.
    - 반환: failed로 정리한 건수. 로그는 호출자(migrate)가 남긴다.
    - 실행 중 취소 요청이 있던 작업(cancel_requested_at)은 취소 문구를 남긴다 — 결과를 반영하지
      않았다는 점은 같고, "확인할 수 없다"보다 이 사실이 정확하다.
    """
    now = _now()
    cur = con.execute(
        "UPDATE jobs SET state = 'failed', "
        "error = CASE WHEN cancel_requested_at IS NOT NULL THEN ? ELSE ? END, "
        "error_code = CASE WHEN cancel_requested_at IS NOT NULL THEN ? ELSE ? END, "
        "result = NULL, finished_at = ?, updated_at = ?, "
        "approval_token = NULL, approval_expires_at = NULL "
        "WHERE state = 'running' AND started_at IS NOT NULL",
        (CANCEL_RECOVERED_ERROR, RECOVERY_ERROR,
         CANCEL_RECOVERED_ERROR_CODE, RECOVERY_ERROR_CODE, now, now),
    )
    con.commit()
    return cur.rowcount


def list_jobs(con, state=None, limit=LIST_DEFAULT, conversation_id=None):
    try:
        if isinstance(limit, bool):
            raise ValueError('boolean limit')
        limit = max(1, min(int(limit), 200))
    except (TypeError, ValueError, OverflowError):
        raise JobError('limit은 숫자여야 해요.', status=400)
    sql = 'SELECT %s FROM jobs' % _COLUMNS
    where = []
    args = []
    if state:
        if not valid_state(state):
            raise JobError('state는 %s 중 하나여야 해요.' % '|'.join(STATES), status=400)
        where.append('state = ?')
        args.append(state)
    if conversation_id:
        where.append('conversation_id = ?')
        args.append(conversation_id)
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    sql += ' ORDER BY id DESC LIMIT ?'
    args.append(limit)
    rows = con.execute(sql, args).fetchall()
    return [_row(r) for r in rows]


def set_state(con, job_id, state, error=None, code=None):
    """상태 전이. 허용되지 않는 전이는 409. `code`는 실패 사유의 기계용 이름(errorCode)."""
    if not valid_state(state):
        raise JobError('state는 %s 중 하나여야 해요.' % '|'.join(STATES), status=400)
    _begin_write(con)
    current = get(con, job_id)
    if current['state'] == 'pending_approval' and state == 'running':
        # 실행은 승인 토큰을 가진 /api/jobs/{id}/run 한 곳에서만 열린다(모델·내부 호출자 포함).
        raise JobError(
            'pending_approval에서 running으로는 상태 API로 바꿀 수 없어요. 먼저 POST /api/jobs/%s/approve로 승인하고, '
            'POST /api/jobs/%s/run에 approvalToken을 담아 실행해 주세요.' % (current['id'], current['id']),
            status=409,
        )
    if state == current['state']:
        raise JobError('이미 %s 상태예요.' % state, status=409)
    if state not in TRANSITIONS[current['state']]:
        raise JobError(
            '%s에서 %s로는 바꿀 수 없어요. 가능한 상태: %s'
            % (current['state'], state, ', '.join(TRANSITIONS[current['state']]) or '없음'),
            status=409,
        )
    error_text = (error or '').strip()[:500] if state == 'failed' else None
    cur = con.execute(
        'UPDATE jobs SET state = ?, error = ?, error_code = ?, updated_at = ? WHERE id = ? AND state = ?',
        (state, error_text, (code if state == 'failed' else None), _now(), current['id'], current['state']),
    )
    if cur.rowcount != 1:
        raise JobError('작업 상태가 그 사이에 바뀌었어요. 다시 조회해 주세요.', status=409)
    return get(con, current['id'])
