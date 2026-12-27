"""작업 실행 워커 — 승인된 작업을 실제로 처리하는 단일 백그라운드 스레드.

서버 프로세스 안에서만 돈다(별도 프로세스·외부 큐 없음). 기본은 꺼져 있고
`HARU_WORKER=1`일 때 app.main()이 기동한다. 테스트는 worker.Worker(...)를 직접 만들어 쓴다.

무엇을 집는가
  사용자가 승인하고 `POST /api/jobs/{id}/run`으로 연 작업(`state='running'`,
  `started_at IS NULL`, `approved_at IS NOT NULL`)만 집는다. **pending_approval은 집지 않는다.**
  pending_approval은 "아직 사용자가 실행을 열지 않은" 상태이고, 그걸 집으면 모델이 만든 작업이
  승인 없이 실행되어 실행 게이트가 무의미해진다(확정 원칙: 모델 출력은 실행을 트리거할 수 없다).
  /run은 토큰과 approved_hash를 대조한 뒤에만 running으로 옮기므로, running에 있다는 것 자체가
  "사용자가 승인한 그 내용"이라는 뜻이다.

실행 중 취소(A-11)
  사용자가 running 작업을 취소하면 jobs.cancel()이 cancel_requested_at만 남기고 state는 running으로 둔다.
  워커는 모델을 부르기 **전**(클레임 직후·context 조립 뒤·**동시 호출 슬롯을 잡은 직후** — v0.4.1)과
  **후**(응답을 받은 뒤)에 이 값을 확인한다.
    전: provider를 부르지 않고 failed (CANCEL_BEFORE_CALL_ERROR)
    후: 결과를 저장하지 않고 failed (CANCEL_AFTER_CALL_ERROR) — 모델 호출 말고는 반영된 것이 없다
  어느 쪽도 자동 재실행하지 않는다. 취소 확인이 DB 오류로 실패하면 그 사실만 로그에 남기고 계속한다
  (확인하지 못한 것을 취소로 단정해 작업을 버리지 않는다 — 실행을 여는 것은 이미 사용자의 승인이다).
  **실패로 마감하는 경로도 취소를 본다**(v0.4.2): 마지막 취소 확인 뒤·저장 전에 취소가 들어오면, 실패 UPDATE가
  0행이 되고 취소 조건으로 다시 실행되어 취소 사유로 끝난다(타임아웃이었으면 `timed_out_after_cancel`).

중복 실행 방지(원자적 클레임)
  한 문장의 조건부 UPDATE로만 집는다. 두 스레드·두 프로세스가 동시에 불러도
  SQLite 쓰기 직렬화 + `started_at IS NULL` 조건 때문에 정확히 하나만 rowcount 1을 받는다.

동시 호출 상한 1 (v0.3.0 → v0.4.0에서 슬롯 유지로 보강)
  워커는 작업 1건을 집어 1건만 처리하고, 모델 호출은 `MAX_CONCURRENT_CALLS=1` 세마포어로
  한 번에 하나만 **시작**한다. v0.3.0은 타임아웃으로 응답 대기를 포기하면 세마포어를 바로 놓아서,
  실제로는 계속 도는 호출 위에 다음 호출이 올라갔다. v0.4.0은 슬롯을 **실제 호출 스레드가 끝날 때까지**
  잡고 있다(스레드의 finally에서 반납) — 타임아웃 뒤에도 슬롯이 차 있으면 다음 작업은 기다린다.
  그대신 두 겹의 상한을 둔다: ①provider 호출에는 항상 유한한 소켓 타임아웃이 걸린다(providers의
  urlopen timeout — 응답 없는 hang으로 스레드가 영원히 남지 않게) ②슬롯 대기에도 상한
  (`HARU_SLOT_WAIT`, 기본 300초)을 두고 넘기면 `failed` + `code=slot_timeout`(모델 미호출)으로 끝낸다.
  기다리는 작업 수는 `/api/health`의 `worker.jobsWaitingSlot`에, 진행 중 호출 수는
  `worker.callsInFlight`·`worker.slotsHeld`에 실린다("타임아웃으로 실패 처리됐지만 호출은 진행 중"을 관측).

실행 회차(attempt)와 늦은 결과 (v0.4.0)
  `/run`이 running으로 올릴 때 `jobs.attempt`가 +1 된다. 워커의 evidence 갱신은 전부
  `WHERE id=? AND COALESCE(attempt,0)=?`를 건다. 그래야 타임아웃으로 포기한 1회차 호출 스레드가
  늦게 깨어나도, 그 사이 재승인돼 running이 된 2회차 행의 증거를 덮어쓰지 않는다(불일치면 버리고 로그).
  타임아웃된 호출이 늦게 결과를 내면 `evidence`에 `lateResultAt`·`lateResponseChars`·`lateResponseHmac`만
  남긴다 — `result`에는 절대 넣지 않고 자동 재실행·자동 반영도 하지 않는다.

타임아웃의 정직한 표기 (v0.3.0, 닷 지적)
  daemon 스레드 join만 끝난 것이므로 모델 호출은 계속될 수 있다. 그래서
    state=failed · error_code=provider_timeout · evidence.status='started' + timedOutAt
  으로 남기고 문구에 "응답 대기가 끝났을 뿐 모델 호출이 실제로 중단됐다고 보장할 수 없습니다.
  자동 재실행하지 않았습니다"를 쓴다. 같은 requestId 재요청은 jobs.create가 409로 막는다(자동 재시도 금지).

타임아웃 부분 결과 보존 (v0.4.3)
  워커의 모델 호출은 `providers.stream_chat`으로 조각을 받는다(chat을 주입한 테스트만 비스트림).
  그래야 응답 대기를 포기하는 시점에 **그때까지 받은 조각**이 남아 있다. 조각은 호출 스레드가
  목록에 쌓고, 호출자(워커 스레드)는 타임아웃 판정과 같은 순간에 그 목록을 복사한다.
    state=failed · error_code=provider_timeout · result=<부분 텍스트> · evidence.partialChars
  상태는 failed 그대로다(부분 결과를 done으로 올리지 않는다). 클라이언트는 `partial: true`·
  `partialChars`·`finishReason: "timeout"`으로 "부분 응답 + 실패 사유"를 구분해 본다(jobs._row).
  **완료 신호 없이 끝난 스트림**(stream_ended_before_done)은 여전히 부분 결과를 저장하지 않는다 —
  그건 사용자가 중간에 끊은 것도, 우리가 포기한 것도 아닌 '잘린 응답'이고 v0.4.2의 fail-closed 정책을
  그대로 따른다. 취소가 먼저 접수된 실행도 부분 결과를 남기지 않는다(결과를 반영하지 않는다는 뜻이 우선).
  부분 텍스트가 없으면 result는 지금처럼 NULL이다.

증거 기록 실패 (v0.3.0)
  호출 **전** status=started 기록이 실패하면 모델을 부르지 않고 failed + `evidence_write_failed`.
  기록 없는 실행은 나중에 확인할 수 없고, 외부 부작용을 내는 작업에서는 곤 감사 불가가 된다(fail-closed).
  호출 **뒤** 기록 갱신이 실패하면 실행을 되돌릴 수 없으므로 결과는 그대로 두고
  `code=evidence_incomplete`만 남긴다(로그에 원인).

승인 소비 표시(approval_consumed_at)
  정상 running 행은 /run이 approval_consumed_at을 남긴다. 집기 전에 옛 running 행을 구제한 뒤
  `running AND approval_consumed_at IS NULL`(승인 기록 자체가 없는 비정상 행)만 failed +
  `orphan_running_no_approval`로 정리한다(jobs.sweep_orphan_running). 옛 행 구제(approved_at으로
  consumed 채우기)는 v0.4.1부터 **기본 꺼져 있고**(`HARU_LEGACY_RESCUE=1`일 때만), 켰을 때도
  **`attempt = 0`인 행으로 한정**한다(v0.4.0) — /run이 attempt를 1 이상으로 올리면서 consumed를 같이
  쓰므로, attempt > 0인데 consumed가 NULL이면 진짜 비정상이다. 모델은 부르지 않는다.

승인 창 검사
  잡은 작업의 approval_expires_at이 지난 값이면 모델을 부르지 않고 failed로 끝낸다
  (error_code=approval_expired). /run이 running으로 올릴 때 만료 시각을 지우므로 정상 경로에는 없고,
  옛 행·다른 기록 경로가 남긴 running 행을 막는 안전망이다.

실행 증거(evidence) — A-11 / v0.4.0 키드 HMAC
  모델을 부른 작업에는 `jobs.evidence`에 **최소 메타데이터만** 남긴다(JSON 문자열, 원문 없음):
    callId(uuid) · status(started|returned|cancelled) · provider · model · startedAt · returnedAt ·
    cancelledAt · timedOutAt · lateResultAt · lateResponseChars · lateResponseHmac ·
    requestChars · responseChars · responseHmac · promptHmac · hmacVersion
  v0.3.0의 `promptSha256`·`responseSha256`은 v0.4.0에서 **키드 HMAC(`promptHmac`·`responseHmac`)으로 교체**했다
  — "안녕" 같은 저엔트로피 문장은 sha256도 대입으로 알아낼 수 있으므로 서버 키로 HMAC한다(evidence.py).
  키는 `HARU_HMAC_KEY` 또는 `server/data/.hmac-key`(0600)이고 `hmacVersion`이 키 세대를 표시한다.
  모델 응답은 외부 부작용의 영수증이 아니고, 원문을 따로 보관하면 유출·보존 정책 문제가 생긴다.
  그래서 원문은 `result`(사용자에게 보여 줄 답)에만 남기고, evidence에는 해시·글자수만 남긴다.
  호출 전에 status=started를 먼저 기록하므로, 호출 도중 프로세스가 죽어 재시작 복구가
  `recovery_unknown_result`로 내린 작업도 "호출은 시작됐고 응답은 못 받았다"를 증거로 남긴다.
  결과를 버리는 경로(호출 뒤 취소)도 status=cancelled·returnedAt·응답 해시를 남긴다.
  evidence는 **API로 내보내지 않는다**(jobs._row에 없다 — 내부 관측용).

금지 사항(이 파일이 지키는 계약)
  - subprocess·os.system·shell 없음.
  - 파일 쓰기 없음(DB의 jobs 행 갱신만).
  - 모델 호출 외의 외부 네트워크 없음(직접 HTTP를 만들지 않고 providers.runtime_*를 쓴다).
  - payload의 문자열을 명령·인자로 해석하지 않는다. 모델에 넘길 메시지 텍스트일 뿐이다.
"""

import atexit
import json
import os
import sqlite3
import sys
import threading
import traceback
import uuid
from contextlib import closing
from datetime import datetime, timezone

import action_preview
import context
import evidence as evidence_store
import jobs
import providers

DEFAULT_POLL_INTERVAL = 1.0      # 초. HARU_WORKER_INTERVAL로 바꾼다.
DEFAULT_JOB_TIMEOUT = 120.0      # 초. HARU_JOB_TIMEOUT로 바꾼다.
MIN_POLL_INTERVAL = 0.01
MAX_POLL_INTERVAL = 60.0
MIN_JOB_TIMEOUT = 0.1
MAX_JOB_TIMEOUT = 3600.0
RESULT_MAX = 20000               # 응답 본문 저장 상한(자)
ERROR_MAX = 500                  # jobs.set_state와 같은 상한
THREAD_NAME = 'haru-worker'

# 동시 모델 호출 상한(v0.3.0) — 상수로 고정한다. v0.4.0부터 슬롯은 **실제 호출 스레드가 끝날 때까지**
# 잡고 있다(타임아웃으로 대기를 포기해도 다음 호출이 그 위에 올라가지 않는다).
MAX_CONCURRENT_CALLS = 1
_call_slots = threading.Semaphore(MAX_CONCURRENT_CALLS)

# 슬롯 대기 상한(v0.4.0) — provider가 응답 없이 hang해 슬롯이 잡혀 있어도 작업이 조용히 사라지지 않게
# 일정 시간 뒤 `failed` + slot_timeout으로 끝낸다. HARU_SLOT_WAIT로 바꾼다.
DEFAULT_SLOT_WAIT = 300.0
MIN_SLOT_WAIT = 0.1
MAX_SLOT_WAIT = 3600.0
SLOT_TIMEOUT_CODE = 'slot_timeout'
SLOT_TIMEOUT_ERROR = (
    '앞선 모델 호출이 끝나기를 기다렸지만 동시 호출 상한(1)이 비지 않아 실행을 시작하지 못했어요. '
    '이 작업은 모델을 호출하지 않았습니다. 자동 재실행하지 않았으니 잠시 뒤 새 requestId로 다시 시도해 주세요.'
)

# 진행 중 호출·잡고 있는 슬롯·슬롯을 기다리는 작업 수(v0.4.0 관측). 락 하나로 센다.
_calls_lock = threading.Lock()
_calls_in_flight = 0
_slots_held = 0
_jobs_waiting_slot = 0

# 승인된(=running으로 열린) 작업 중 아직 아무도 집지 않은 것 하나를 골라 표시한다.
# started_at을 표시로 쓴다(워커가 실제로 처리를 시작한 시각).
CLAIM_SQL = (
    "UPDATE jobs SET started_at = ?, updated_at = ? "
    "WHERE id = (SELECT id FROM jobs WHERE state = 'running' AND started_at IS NULL "
    "AND approved_at IS NOT NULL ORDER BY id LIMIT 1) "
    "AND state = 'running' AND started_at IS NULL AND approved_at IS NOT NULL"
)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def _env_flag(name):
    return (os.environ.get(name) or '').strip().lower() in ('1', 'true', 'yes', 'on')


def enabled():
    """워커를 켤지. 기본은 꺼짐 — 명시적으로 HARU_WORKER=1일 때만."""
    return _env_flag('HARU_WORKER')


def _env_seconds(name, default, low, high):
    raw = (os.environ.get(name) or '').strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if value != value:  # NaN
        return default
    return max(low, min(value, high))


def poll_interval():
    return _env_seconds('HARU_WORKER_INTERVAL', DEFAULT_POLL_INTERVAL, MIN_POLL_INTERVAL, MAX_POLL_INTERVAL)


def job_timeout():
    return _env_seconds('HARU_JOB_TIMEOUT', DEFAULT_JOB_TIMEOUT, MIN_JOB_TIMEOUT, MAX_JOB_TIMEOUT)


def slot_wait():
    """슬롯이 빌 때까지 기다리는 상한(초). HARU_SLOT_WAIT."""
    return _env_seconds('HARU_SLOT_WAIT', DEFAULT_SLOT_WAIT, MIN_SLOT_WAIT, MAX_SLOT_WAIT)


def call_stats():
    """실제 진행 중 호출 수·잡고 있는 슬롯·슬롯을 기다리는 작업 수(v0.4.0 관측)."""
    with _calls_lock:
        return {
            'callsInFlight': _calls_in_flight,
            'slotsHeld': _slots_held,
            'jobsWaitingSlot': _jobs_waiting_slot,
            'maxConcurrentCalls': MAX_CONCURRENT_CALLS,
        }


def acquire_slot():
    """동시 호출 슬롯 1개를 잡는다. 반환: 잡았으면 True, 대기 상한(HARU_SLOT_WAIT)을 넘기면 False.

    잡은 슬롯은 **반드시 실제 호출 스레드**가 끝날 때 `release_slot()`으로 반납한다(호출자 아님).
    타임아웃으로 응답 대기를 포기해도 반납하지 않는다 — 그 호출이 아직 돌고 있기 때문이다.
    """
    global _slots_held, _jobs_waiting_slot
    if _call_slots.acquire(blocking=False):
        with _calls_lock:
            _slots_held += 1
        return True
    with _calls_lock:
        _jobs_waiting_slot += 1
        stats = {'callsInFlight': _calls_in_flight, 'slotsHeld': _slots_held}
    _log('동시 호출 상한(%d)이 차 있어 기다립니다 — 앞선 호출이 아직 진행 중입니다(callsInFlight=%d, slotsHeld=%d, 상한 %gs).'
         % (MAX_CONCURRENT_CALLS, stats['callsInFlight'], stats['slotsHeld'], slot_wait()))
    try:
        got = _call_slots.acquire(timeout=slot_wait())
    finally:
        with _calls_lock:
            _jobs_waiting_slot -= 1
    if got:
        with _calls_lock:
            _slots_held += 1
    return got


def release_slot():
    """슬롯을 반납한다(실제 호출 스레드의 finally에서만 부른다)."""
    global _slots_held
    with _calls_lock:
        _slots_held = max(0, _slots_held - 1)
    _call_slots.release()


def _connect():
    # app.py가 worker를 import하므로 여기서는 함수 안에서 가져온다(순환 import 방지).
    import app
    return app.connect()


def _log(message):
    sys.stderr.write('[worker] %s\n' % message)


# ---------------------------------------------------------------- 클레임


def claim(con, now=None):
    """승인된 running 작업 1건을 원자적으로 집는다. 집었으면 id, 없으면 None.

    - 한 문장 UPDATE(서브쿼리 + 조건 재확인)로만 집는다. 조회 후 갱신 사이의 틈이 없다.
    - started_at을 표시로 쓰므로, 같은 문장이 두 번 성공할 수 없다.
    - RETURNING을 지원하지 않는 오래된 SQLite에서는 같은 문장을 RETURNING 없이 실행하고
      방금 찍은 started_at으로 id를 다시 찾는다(표시가 유일하므로 같은 결과).
    - 집기 전에 승인 없이 running이 된 비정상 행을 정리한다(v0.3.0, jobs.sweep_orphan_running).
      정리한 건수는 로그로 남기고, 그 행들은 모델을 부르지 않으므로 CLAIM_SQL에도 걸리지 않는다.
      v0.4.0: 옛 행 구제(approved_at → approval_consumed_at)는 attempt=0인 행만 — attempt>0인데
      consumed가 NULL이면 진짜 비정상이므로 구제하지 않고 failed로 내린다.
    """
    swept = jobs.sweep_orphan_running(con)
    if swept:
        _log('승인 기록 없는 running %d건을 failed로 정리했습니다(%s).' % (swept, jobs.ORPHAN_RUNNING_CODE))
    stamp = now or _now()
    args = (stamp, stamp)
    try:
        cur = con.execute(CLAIM_SQL + ' RETURNING id', args)
        row = cur.fetchone()
        con.commit()
        return row['id'] if row is not None else None
    except sqlite3.OperationalError as err:
        text = str(err).lower()
        if 'returning' not in text and 'syntax' not in text:
            _rollback(con)
            raise
        _rollback(con)

    cur = con.execute(CLAIM_SQL, args)
    if cur.rowcount != 1:
        con.commit()
        return None
    row = con.execute(
        "SELECT id FROM jobs WHERE state = 'running' AND started_at = ? ORDER BY id DESC LIMIT 1",
        (stamp,),
    ).fetchone()
    con.commit()
    return row['id'] if row is not None else None


def _rollback(con):
    try:
        con.rollback()
    except sqlite3.Error:
        pass


# ---------------------------------------------------------------- 처리


def job_message(row):
    """작업에서 모델에 보낼 사용자 메시지. payload.message → title 순서."""
    payload = jobs._decode_payload(row['payload'])
    if isinstance(payload, dict):
        message = payload.get('message')
        if isinstance(message, str) and message.strip():
            return message.strip()
    return (row['title'] or '').strip()


def job_provider(row):
    """payload에 적힌 provider/model(없으면 서버와 같은 auto)."""
    payload = jobs._decode_payload(row['payload'])
    provider = payload.get('provider') if isinstance(payload, dict) else ''
    model = payload.get('model') if isinstance(payload, dict) else ''
    return (provider if isinstance(provider, str) else ''), (model if isinstance(model, str) else '')


def _cancel_signal(job_id):
    """이 작업의 취소 요청 시각(cancel_requested_at). 없으면 None.

    모델 호출 전·후에 부른다. DB를 읽지 못하면 None(취소 아님)으로 두고 로그만 남긴다 —
    취소 여부를 확인하지 못한 것을 이유로 사용자가 연 작업을 버리지 않는다(다음 확인에서 다시 본다).
    """
    try:
        with closing(_connect()) as con, con:
            row = con.execute(
                'SELECT cancel_requested_at FROM jobs WHERE id = ?', (job_id,)
            ).fetchone()
    except sqlite3.Error as err:
        _log('작업 %s 취소 여부 확인 실패(취소 아님으로 진행): %s' % (job_id, err))
        return None
    return (row['cancel_requested_at'] if row is not None else None) or None


def _cancel_requested(job_id):
    """취소 요청이 접수됐는지(불리언). 시각까지 필요하면 _cancel_signal을 쓴다."""
    return bool(_cancel_signal(job_id))


# ---------------------------------------------------------------- 증거

def _prompt_digest(built):
    """모델에 보낸 프롬프트의 (글자수, promptHmac). 원문이 아니라 HMAC·길이만 남긴다.

    sha256이 아니라 **키드 HMAC**을 쓰는 이유: 저엔트로피 문장은 sha256도 대입으로 원문을
    알아낼 수 있다(v0.4.0). 계산은 evidence.py 한 곳에서만 한다.
    """
    system = built.get('system') if isinstance(built.get('system'), str) else ''
    messages = built.get('messages') or []
    chars = len(system)
    for item in messages:
        if isinstance(item, dict) and isinstance(item.get('content'), str):
            chars += len(item['content'])
    canonical = json.dumps({'system': system, 'messages': messages},
                           ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return chars, evidence_store.hmac_hex(canonical)


def _evidence_json(evidence):
    """jobs.evidence에 넣을 JSON 문자열. None이면 NULL(기존 값 유지 — _finish의 COALESCE)."""
    if evidence is None:
        return None
    return json.dumps(evidence, ensure_ascii=False, sort_keys=True)


def _new_evidence(provider, model, request_chars, prompt_hmac):
    """호출 시작 시점의 증거. 응답을 받으면 _returned_evidence가 채운다."""
    return {
        'callId': str(uuid.uuid4()),
        'status': 'started',
        'provider': provider or 'auto',
        'model': model or 'auto',
        'startedAt': _now(),
        'returnedAt': None,
        'cancelledAt': None,
        'timedOutAt': None,
        'lateResultAt': None,
        'lateResponseChars': None,
        'lateResponseHmac': None,
        'requestChars': request_chars,
        'responseChars': 0,
        'responseHmac': None,
        'promptHmac': prompt_hmac,
        'hmacVersion': evidence_store.hmac_version(),
    }


def _timed_out_patch(timed_out_at=None):
    """응답 대기를 포기한 호출의 증거 patch.

    status는 **started 그대로** 둔다 — 호출은 시작됐고 응답은 돌아오지 않았다. 그 호출이 실제로
    계속되고 있을 수 있으므로 returned/cancelled 어느 쪽으로도 적지 않는다.
    """
    return {'status': 'started', 'timedOutAt': timed_out_at or _now()}


def _safe_hmac(text):
    """HMAC 계산 — 키를 읽지 못해도 호출 경로를 죽이지 않는다(evidence 관측만 비운다)."""
    try:
        return evidence_store.hmac_hex(text)
    except Exception as err:  # noqa: BLE001 — 실행 결과는 저장해야 한다(관측 실패로 멈추지 않는다)
        _log('응답 HMAC 계산 실패(증거 필드를 비웁니다): %s' % err)
        return None


def _returned_evidence(evidence, result):
    """호출이 응답을 돌려준 경우. HMAC은 **원문 문자열**의 키드 HMAC이다(원문은 저장하지 않는다)."""
    reply = result.get('reply') if isinstance(result, dict) else None
    text = reply if isinstance(reply, str) else ''
    updated = dict(evidence)
    updated.update({
        'status': 'returned',
        'returnedAt': _now(),
        'provider': (result or {}).get('provider') or evidence['provider'],
        'model': (result or {}).get('model') or evidence['model'],
        'responseChars': len(text),
        'responseHmac': _safe_hmac(text),
    })
    return updated


def _late_fields(result, late_at=None):
    """늦게 도착한 결과의 증거 필드(v0.4.0) — result에는 넣지 않는다."""
    reply = result.get('reply') if isinstance(result, dict) else None
    text = reply if isinstance(reply, str) else ''
    return {
        'lateResultAt': late_at or _now(),
        'lateResponseChars': len(text),
        'lateResponseHmac': _safe_hmac(text),
    }


def _cancelled_evidence(evidence, cancelled_at):
    """결과를 버린 경우(호출 뒤 취소). 응답 HMAC·길이는 남기고 상태만 cancelled로 바꾼다."""
    if evidence is None:
        return None
    updated = dict(evidence)
    updated['status'] = 'cancelled'
    updated['cancelledAt'] = cancelled_at or _now()
    return updated


def _evidence_where(job_id, attempt, running_only=False):
    """evidence 갱신의 WHERE·인자. **회차(attempt)를 반드시 건다**(v0.4.0)."""
    where = 'id = ?'
    args = [job_id]
    if attempt is not None:
        where += ' AND COALESCE(attempt, 0) = ?'
        args.append(int(attempt))
    if running_only:
        where += " AND state = 'running'"
    return where, args


def _patch_evidence(job_id, patch, attempt=None, running_only=False):
    """evidence를 읽어 patch만 덮어쓴다(다른 필드를 지우지 않는다). 반환 'ok'|'stale'|'error'.

    읽기·쓰기를 `BEGIN IMMEDIATE` 한 트랜잭션으로 묶어, 늦은 결과 기록과 타임아웃 표시가
    서로를 지우지 않게 한다. **회차가 다르면(stale)** 아무것도 쓰지 않는다 — 늦게 살아난
    1회차 호출이 재승인된 2회차 행의 증거를 덮어쓰는 사고를 막는다.
    """
    where, args = _evidence_where(job_id, attempt, running_only=running_only)
    try:
        with closing(_connect()) as con, con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT evidence FROM jobs WHERE ' + where, args).fetchone()
            if row is None:
                con.rollback()
                return 'stale' if attempt is not None else 'error'
            current = {}
            if row['evidence']:
                try:
                    current = json.loads(row['evidence'])
                except (TypeError, ValueError):
                    current = {}
            if not isinstance(current, dict):
                current = {}
            current.update(patch)
            con.execute('UPDATE jobs SET evidence = ? WHERE ' + where, [_evidence_json(current)] + args)
        return 'ok'
    except sqlite3.Error as err:
        _log('작업 %s 증거 갱신 실패(회차 %s): %s' % (job_id, attempt, err))
        return 'error'


def _started_blocked_reason(job_id, attempt):
    """started 증거 기록이 0행이 된 이유(로그용 문장). 읽기 실패도 그 자체로 사유다."""
    try:
        with closing(_connect()) as con, con:
            row = con.execute(
                'SELECT state, COALESCE(attempt, 0) AS attempt, cancel_requested_at '
                'FROM jobs WHERE id = ?', (job_id,),
            ).fetchone()
    except sqlite3.Error as err:
        return '상태를 읽지 못했습니다: %s' % err
    if row is None:
        return '작업 행이 없습니다'
    if row['cancel_requested_at']:
        return '취소 요청이 접수됐습니다'
    if row['state'] != 'running':
        return '상태가 %s로 바뀌었습니다' % row['state']
    if int(row['attempt'] or 0) != int(attempt or 0):
        return '회차가 %s에서 %s로 바뀌었습니다' % (attempt, row['attempt'])
    return '조건이 맞지 않습니다'


def _record_started_evidence(job_id, attempt, evidence):
    """호출 **전에** status=started를 기록한다. 반환: 기록됐는가(v0.3.0, v0.4.1에서 0행 판정).

    그래야 호출 도중 프로세스가 죽어도 "모델 호출은 시작됐다"는 사실이 남는다
    (재시작 복구는 이 작업을 recovery_unknown_result로 내린다).
    **이 기록이 실패하면 호출자는 모델을 부르면 안 된다** — 기록 없는 실행은 나중에 확인할 수 없다
    (fail-closed). 그래서 성공 여부를 돌려준다.

    v0.4.0까지는 예외가 없으면 True였다 — 그래서 WHERE(`state='running' AND attempt=?`)가 0행이 되어도
    (슬롯 대기 중 취소·복구·재승인) 호출자가 모델을 불렀다. v0.4.1은 **rowcount == 1**만 성공으로 본다.
    같은 문장에 `cancel_requested_at IS NULL`을 넣어(v0.4.1) 취소와 기록을 원자적으로 판정한다 —
    "취소됐는데 started 증거가 남는" 상태도, "취소됐는데 호출은 나가는" 상태도 만들지 않는다.
    """
    where, args = _evidence_where(job_id, attempt, running_only=True)
    where += ' AND cancel_requested_at IS NULL'
    try:
        with closing(_connect()) as con, con:
            cur = con.execute('UPDATE jobs SET evidence = ? WHERE ' + where, [_evidence_json(evidence)] + args)
            written = cur.rowcount == 1
    except sqlite3.Error as err:
        _log('작업 %s 증거 기록 실패(모델을 부르지 않습니다): %s' % (job_id, err))
        return False
    if not written:
        _log('작업 %s 증거 기록이 0행이라 모델을 부르지 않습니다 — %s'
             % (job_id, _started_blocked_reason(job_id, attempt)))
    return written


def _update_evidence(job_id, attempt, evidence):
    """호출 **뒤** 증거 갱신(응답 HMAC·시각·status=returned/cancelled). 실패하면 False.

    실패해도 실행(모델 호출)은 되돌릴 수 없으므로 결과 저장을 막지 않는다. 호출자가
    `code=evidence_incomplete`로 표시한다.
    """
    return _patch_evidence(job_id, evidence, attempt=attempt, running_only=True) == 'ok'


def _mark_evidence_incomplete(job_id, attempt):
    """호출 뒤 증거 갱신에 실패한 작업을 표시한다. result·state는 건드리지 않는다."""
    where, args = _evidence_where(job_id, attempt)
    try:
        with closing(_connect()) as con, con:
            con.execute(
                "UPDATE jobs SET error_code = ?, updated_at = ? WHERE " + where + " AND state = 'done'",
                [jobs.EVIDENCE_INCOMPLETE_CODE, _now()] + args,
            )
    except sqlite3.Error as err:
        _log('작업 %s evidence_incomplete 표시 실패: %s' % (job_id, err))


def _cancel_finish_reason(code):
    """취소가 먼저 접수된 실행을 실패로 마감할 때 쓸 (error_code, 문구).

    타임아웃(provider_timeout)은 취소 사유로 마감하되, "응답 대기가 끝났다"는 사실을 code와
    evidence.timedOutAt에 남겨 둘 다 사후에 보이게 한다(v0.4.2). 그 밖의 실패는 호출 뒤 취소와 같다.
    """
    if code == jobs.PROVIDER_TIMEOUT_CODE:
        return jobs.TIMEOUT_AFTER_CANCEL_CODE, jobs.TIMEOUT_AFTER_CANCEL_ERROR
    return jobs.CANCEL_ERROR_CODE, jobs.CANCEL_AFTER_CALL_ERROR


def _cancel_evidence_json(con, job_id, guard, guard_args, evidence, now):
    """취소로 마감할 때 쓸 evidence JSON.

    호출자가 evidence를 들고 있으면 그것을 cancelled로 바꿔 쓰고, 없으면(타임아웃 경로) DB에 이미 있는
    증거(예: timedOutAt·lateResult*)를 읽어 status만 cancelled로 덮는다 — 타임아웃 시각을 지우지 않는다.
    """
    if evidence is not None:
        return _evidence_json(_cancelled_evidence(evidence, now))
    try:
        row = con.execute('SELECT evidence FROM jobs WHERE id = ?' + guard,
                          [job_id] + list(guard_args)).fetchone()
    except sqlite3.Error as err:
        _log('작업 %s 취소 증거를 읽지 못했습니다: %s' % (job_id, err))
        return None
    current = {}
    if row is not None and row['evidence']:
        try:
            current = json.loads(row['evidence'])
        except (TypeError, ValueError):
            current = {}
    if not isinstance(current, dict):
        current = {}
    current['status'] = 'cancelled'
    current['cancelledAt'] = now
    return _evidence_json(current)


def _finish(job_id, attempt=None, result=None, error=None, code=None, evidence=None, partial=None):
    """클레임한 작업을 done 또는 failed로 끝낸다(running일 때만). `code`는 실패 사유의 기계용 이름.

    `partial`은 타임아웃으로 끝날 때 그때까지 받은 텍스트다(v0.4.3). 실패해도 `result`에 남긴다 —
    state는 failed 그대로다(부분 결과를 완료로 올리지 않는다). 취소 사유로 마감하는 경로는
    결과를 반영하지 않으므로 `partial`을 받아도 NULL로 쓴다.

    `evidence`는 모델 호출 메타데이터 dict다. None이면 기존 값을 건드리지 않는다(COALESCE) —
    모델을 부르지 않은 종료(만료·취소·DB 오류)가 남아 있는 증거를 지우지 않게.
    `attempt`(회차)도 조건에 건다(v0.4.0) — 재승인으로 회차가 바뀐 뒤에 늦게 도착한 종료가
    다음 회차의 running 행을 failed로 내리지 않게.

    **실패 경로도 취소를 본다**(v0.4.2). 실패로 마감하기 직전에 취소가 접수됐으면, 사용자가 먼저 취소한
    작업을 "시간 초과"·"제공자 오류"로 마감해 취소가 묻히지 않게 취소 사유로 마감한다
    (타임아웃이었으면 code=timed_out_after_cancel로 둘 다 보이게). 성공 경로의 조건은 그대로다.
    """
    now = _now()
    guard, guard_args = '', []
    if attempt is not None:
        guard = ' AND COALESCE(attempt, 0) = ?'
        guard_args = [int(attempt)]
    # 호출자가 이미 취소 사유로 마감하는 중이면 그 문구를 그대로 쓴다(취소 전·후를 구분해서).
    marking_cancel = (code == jobs.CANCEL_ERROR_CODE)
    # 부분 결과(v0.4.3) — 타임아웃으로 끝날 때만 넘어온다. 취소로 마감하는 경로는 반영하지 않는다.
    kept = None
    if not marking_cancel and isinstance(partial, str) and partial.strip():
        kept = partial[:RESULT_MAX]
    try:
        with closing(_connect()) as con, con:
            if error is not None:
                cur = con.execute(
                    "UPDATE jobs SET state = 'failed', error = ?, error_code = ?, result = ?, finished_at = ?, "
                    "updated_at = ?, evidence = COALESCE(?, evidence) WHERE id = ? AND state = 'running'"
                    + ('' if marking_cancel else ' AND cancel_requested_at IS NULL') + guard,
                    (str(error).strip()[:ERROR_MAX], code, kept, now, now, _evidence_json(evidence), job_id)
                    + tuple(guard_args),
                )
                if cur.rowcount != 1 and not marking_cancel:
                    # 그 사이 취소가 접수됐다 — 실패 사유가 취소를 덮지 않게 취소 사유로 마감한다.
                    cancel_code, cancel_error = _cancel_finish_reason(code)
                    cur = con.execute(
                        "UPDATE jobs SET state = 'failed', error = ?, error_code = ?, result = NULL, finished_at = ?, "
                        "updated_at = ?, evidence = COALESCE(?, evidence) WHERE id = ? AND state = 'running' "
                        "AND cancel_requested_at IS NOT NULL" + guard,
                        (cancel_error, cancel_code, now, now,
                         _cancel_evidence_json(con, job_id, guard, guard_args, evidence, now), job_id)
                        + tuple(guard_args),
                    )
                    if cur.rowcount == 1:
                        _log('작업 %s: 취소가 먼저 접수되어 취소로 마감합니다(원래 사유 %s → %s).'
                             % (job_id, code or '-', cancel_code))
            else:
                text = result if isinstance(result, str) else ''
                cur = con.execute(
                    "UPDATE jobs SET state = 'done', result = ?, error = NULL, error_code = NULL, finished_at = ?, "
                    "updated_at = ?, evidence = COALESCE(?, evidence) "
                    "WHERE id = ? AND state = 'running' AND cancel_requested_at IS NULL" + guard,
                    (text[:RESULT_MAX], now, now, _evidence_json(evidence), job_id) + tuple(guard_args),
                )
                if cur.rowcount != 1:
                    # 확인과 저장 사이(마이크로초)에 취소가 들어왔다 — 결과를 쓰지 않고 취소 문구로 끝낸다.
                    # 증거도 cancelled로 바꾼다(응답 HMAC·길이는 그대로 — 호출은 끝났다는 사실이 남는다).
                    cur = con.execute(
                        "UPDATE jobs SET state = 'failed', error = ?, error_code = ?, result = NULL, finished_at = ?, "
                        "updated_at = ?, evidence = COALESCE(?, evidence) "
                        "WHERE id = ? AND state = 'running' AND cancel_requested_at IS NOT NULL" + guard,
                        (jobs.CANCEL_AFTER_CALL_ERROR, jobs.CANCEL_ERROR_CODE, now, now,
                         _evidence_json(_cancelled_evidence(evidence, now)), job_id) + tuple(guard_args),
                    )
            return cur.rowcount == 1
    except sqlite3.Error as err:
        _log('작업 %s 결과 저장 실패: %s' % (job_id, err))
        return False


def _record_late_result(job_id, attempt, evidence, result):
    """타임아웃으로 포기한 호출이 **늦게** 결과를 냈을 때(1회차 스레드).

    evidence에 `lateResultAt`·`lateResponseChars`·`lateResponseHmac`만 남긴다. `result`에는 절대
    넣지 않고, 자동 재실행·자동 반영도 하지 않는다. 회차(attempt)가 다르면(그 사이 재승인돼
    2회차가 돌고 있으면) 아무것도 쓰지 않고 로그만 남긴다 — 남의 행을 덮어쓰지 않는다.
    """
    patch = _late_fields(result)
    status = _patch_evidence(job_id, patch, attempt=attempt)
    if status == 'stale':
        _log('작업 %s 회차 %s의 늦은 결과는 버렸습니다(그 사이 새 회차). lateResponseChars=%d'
             % (job_id, attempt, patch['lateResponseChars']))
    elif status != 'ok':
        _log('작업 %s 늦은 결과(회차 %s)를 증거에 남기지 못했습니다.' % (job_id, attempt))
    return status


def _stream_result(stream_fn, built, provider, model, on_delta):
    """스트림 호출 1회를 끝까지 읽어 결과 dict로 만든다. 조각은 읽는 즉시 on_delta로 넘긴다.

    on_delta가 부분 결과의 유일한 통로다 — 호출자가 타임아웃으로 포기하면 그때까지 넘어온 조각만
    남는다. 완료 신호(`done`)를 받지 못한 스트림은 providers.stream_chat이 ProviderError
    (code=stream_ended_before_done)를 던지므로 여기서 결과로 만들지 않는다(부분 응답을 성공으로
    승격하지 않는다).
    """
    info, usage, pieces = {}, {}, []
    seen_done = False
    for kind, data in stream_fn(built, provider=provider, model=model):
        if kind == 'delta':
            if isinstance(data, str) and data:
                pieces.append(data)
                on_delta(data)
        elif kind == 'done':
            seen_done = True
            usage = (data.get('usage') or {}) if isinstance(data, dict) else {}
        elif kind == 'meta' and isinstance(data, dict):
            info = data
    text = ''.join(pieces)
    if not seen_done:
        # providers.stream_chat이 이미 같은 판정을 하지만, 스트림 함수를 갈아 끼우는 쪽(테스트·다른 호출자)이
        # 완료 신호를 빠뜨려도 잘린 답을 성공으로 승격하지 않도록 워커에서도 한 번 더 본다(fail-closed).
        raise providers.ProviderError(
            providers.STREAM_INCOMPLETE_MESSAGE % (len(pieces), len(text)), status=502,
            code=providers.STREAM_INCOMPLETE_CODE)
    # 비스트림 providers.chat은 빈 응답을 오류로 낸다 — 같은 기준을 스트림에도 건다(빈 done을 성공으로 쓰지 않는다).
    if not text.strip():
        raise providers.ProviderError('모델 응답이 비어 있어요.', status=502)
    return {
        'reply': text,
        'provider': info.get('provider') or provider,
        'model': info.get('model') or model,
        'usage': usage,
    }


def _call_with_timeout(chat_fn, built, provider, model, timeout, job_id=None, attempt=None,
                       evidence=None, stream_fn=None, partial_box=None):
    """모델 호출 1회에 시간 상한을 건다. (결과, 오류문장, 시간초과여부).

    anthropic·gemini SDK 없이 표준 라이브러리만 쓰므로, 호출을 데몬 스레드에서 돌리고
    join(timeout)으로 기다린다. **join이 끝난 것은 응답 대기를 그만둔 것이지 모델 호출을 중단한
    것이 아니다** — 늦게 끝난 호출은 계속될 수 있고 결과만 버린다. 그래서 문구도 "중단"이라고 쓰지 않는다.
    동시 호출은 `MAX_CONCURRENT_CALLS`(=1) 세마포어로 시작을 직렬화하되, 슬롯은 **이 스레드가 끝날 때**
    반납한다(v0.4.0) — 타임아웃으로 대기를 포기해도 그 호출이 도는 동안 다음 호출은 올라가지 않는다.
    늦게 나온 결과는 `_record_late_result`로 evidence에만 남긴다(클로저가 job_id·attempt를 캡처).

    `stream_fn`이 있으면 그것을 스트림으로 읽어 조각을 모은다(v0.4.3). 타임아웃으로 포기할 때
    그때까지 모은 텍스트는 `partial_box['text']`에 넣어 준다(호출자가 result에 남긴다).
    `partial_box`를 주지 않으면 부분 텍스트는 버린다. 셋째 반환값(시간초과 여부)은 그대로 둔다.
    """
    box = {}
    # 포기 여부와 호출 스레드의 종료를 **같은 락**으로 판정한다(v0.4.1).
    # v0.4.0은 `join` 만료 → `is_alive()` → `gave_up.set()` 사이에 스레드가 끝나면, 그 스레드의
    # `gave_up.is_set()`이 False라 늦은 결과가 어디에도 남지 않았다(결과 유실). 이제는
    #   - 호출 스레드가 먼저 락을 잡고 `done=True`를 남기면 → 호출자는 포기하지 않고 결과를 쓴다.
    #   - 호출자가 먼저 락을 잡고 `gave_up=True`를 남기면 → 스레드는 끝나면서 늦은 결과를 evidence에 남긴다.
    # 둘 중 하나는 반드시 일어나므로 "결과가 있는데 아무 데도 없는" 상태가 없다.
    call_state = {'done': False, 'gave_up': False}
    state_lock = threading.Lock()
    # 부분 조각은 호출 스레드가 쌓고 호출자가 읽는다 — 같은 락으로 복사해 반쯤 쓰인 문자열을 피한다.
    partial_parts = []
    partial_lock = threading.Lock()

    def collect_partial(piece):
        with partial_lock:
            partial_parts.append(piece)

    def partial_text():
        with partial_lock:
            return ''.join(partial_parts)

    def target():
        global _calls_in_flight
        with _calls_lock:
            _calls_in_flight += 1
        try:
            if stream_fn is not None:
                box['result'] = _stream_result(stream_fn, built, provider, model, collect_partial)
            else:
                box['result'] = chat_fn(built, provider=provider, model=model)
        except BaseException as err:  # noqa: BLE001 — 워커가 죽지 않게 전부 받는다
            box['error'] = err
        finally:
            with _calls_lock:
                _calls_in_flight = max(0, _calls_in_flight - 1)
            release_slot()   # 실제 호출 스레드가 끝날 때만 슬롯을 반납한다
            with state_lock:
                call_state['done'] = True
                gave_up_already = call_state['gave_up']
        # 이미 타임아웃으로 실패 처리된 작업이면 결과는 evidence에만 남긴다(result에는 넣지 않는다).
        if gave_up_already and 'result' in box:
            _record_late_result(job_id, attempt, evidence, box['result'])

    thread = threading.Thread(target=target, name='haru-job-call', daemon=True)
    try:
        thread.start()
    except BaseException:
        release_slot()
        return None, '모델 호출 스레드를 시작하지 못해 작업을 실행하지 못했어요.', False
    thread.join(timeout)
    with state_lock:
        # 호출 스레드가 이 락을 먼저 잡아 끝났다면 결과를 쓴다(포기하지 않는다).
        gave_up_now = not call_state['done']
        if gave_up_now:
            call_state['gave_up'] = True
        finished_error = box.get('error') if call_state['done'] else None
        finished_result = box.get('result') if call_state['done'] else None
    if gave_up_now:
        stats = call_stats()
        kept = partial_text()
        _log('작업 %s 응답 대기를 포기했습니다(%.2fs) — 실제 호출은 계속 진행 중일 수 있습니다 '
             '(callsInFlight=%d, slotsHeld=%d, 부분 결과 %d자).'
             % (job_id, timeout, stats['callsInFlight'], stats['slotsHeld'], len(kept)))
        error_text = '모델 응답이 %g초 안에 오지 않아 작업을 실패로 표시했어요. %s' % (
            timeout, jobs.PROVIDER_TIMEOUT_TEXT)
        if kept:
            error_text += ' 그때까지 받은 응답 %d자는 결과에 남겼습니다.' % len(kept)
        if partial_box is not None:
            partial_box['text'] = kept
        return None, error_text, True
    if finished_error is not None:
        return None, _describe_error(finished_error), False
    result = finished_result
    if not isinstance(result, dict) or not isinstance(result.get('reply'), str):
        return None, '모델이 쓸 만한 응답을 보내지 않아 작업을 실패로 처리했어요.', False
    return result, None, False


def _describe_error(err):
    """화면에 넣을 한국어 실패 사유(예외 원문·키는 서버 로그로만)."""
    if isinstance(err, providers.ProviderError):
        detail = str(err).strip()
        if getattr(err, 'status', None) == 503:
            return '모델을 부를 수 없어 작업을 실행하지 못했어요. %s' % (detail or '사용할 수 있는 모델이 없어요.')
        if getattr(err, 'status', None) == 429:
            return '모델 무료 한도에 걸려 작업을 마치지 못했어요. %s' % (detail or '잠시 뒤 다시 시도해 주세요.')
        return '모델 호출이 실패해 작업을 마치지 못했어요. %s' % (detail or '제공자 오류')
    if isinstance(err, TimeoutError):
        return '모델 응답이 너무 늦어 작업을 실패로 처리했어요.'
    # 예상 못 한 예외: 화면에는 일반 문장만, 원인은 서버 로그로.
    _log('작업 처리 중 예외: %s: %s' % (type(err).__name__, err))
    traceback.print_exception(type(err), err, err.__traceback__, file=sys.stderr)
    return '작업을 처리하다 예상하지 못한 오류가 났어요. 서버 로그를 확인해 주세요.'


def process(job_id, chat=None, timeout=None, stream=None):
    """클레임된 작업 1건을 처리한다. 끝난 상태('done'|'failed'|None)를 돌려준다.

    모델 호출은 기본으로 `providers.runtime_stream_chat`을 쓴다(v0.4.3) — 타임아웃으로 응답 대기를 포기할 때
    그때까지 받은 조각을 `result`에 남기기 위해서다(비스트림 응답은 완료 시점에 한 번에 오므로
    포기하는 순간에 쓸 텍스트가 없다). `chat`을 주면 그 함수로 비스트림 호출을 한다(테스트용 기존 경로).
    `stream`을 주면 그 제너레이터로 스트림 호출을 한다(테스트용).
    """
    try:
        with closing(_connect()) as con, con:
            row = con.execute(
                "SELECT id, title, payload, conversation_id, state, started_at, approved_at, "
                "approval_expires_at, COALESCE(attempt, 0) AS attempt FROM jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
    except sqlite3.Error as err:
        _log('작업 %s 조회 실패: %s' % (job_id, err))
        return None
    if row is None or row['state'] != 'running':
        return None
    # 실행 회차(v0.4.0) — 이 회차의 증거에만 쓴다.
    attempt = int(row['attempt'] or 0)

    # 승인 유효 시간이 지난 작업은 실행하지 않는다 — 승인 창은 실행 자격의 일부다.
    # /run이 running으로 올릴 때 만료 시각을 지우므로 정상 경로에서는 걸리지 않는다.
    # 옛 행이나 다른 기록 경로가 남긴 running 행을 막는 안전망이고, 모델은 부르지 않는다.
    if jobs.approval_window_passed(row['approval_expires_at']):
        _log('작업 %s 승인 유효 시간이 지나 실행하지 않습니다.' % job_id)
        return 'failed' if _finish(job_id, attempt, error=jobs.APPROVAL_EXPIRED_ERROR,
                                   code=jobs.APPROVAL_EXPIRED_ERROR_CODE) else None

    message = job_message(row)
    if not message:
        return 'failed' if _finish(job_id, attempt, error='작업에 실행할 내용(message)이 없어요.') else None

    # A-11: 실행 전에 취소 요청이 와 있으면 모델을 부르지 않는다(비용·부수효과 없음).
    if _cancel_requested(job_id):
        return 'failed' if _finish(job_id, attempt, error=jobs.CANCEL_BEFORE_CALL_ERROR,
                                   code=jobs.CANCEL_ERROR_CODE) else None

    provider, model = job_provider(row)
    try:
        with closing(_connect()) as con, con:
            built = context.build_context(con, message, conversation_id=row['conversation_id'] or '')
    except sqlite3.Error as err:
        _log('작업 %s context 조립 실패: %s' % (job_id, err))
        return 'failed' if _finish(job_id, attempt, error='작업 내용을 준비하다 DB 오류가 났어요.') else None
    except providers.ProviderError as err:
        return 'failed' if _finish(job_id, attempt, error=_describe_error(err)) else None

    # context를 만드는 사이에 취소가 들어올 수 있다 — 호출 직전에 다시 본다.
    if _cancel_requested(job_id):
        return 'failed' if _finish(job_id, attempt, error=jobs.CANCEL_BEFORE_CALL_ERROR,
                                   code=jobs.CANCEL_ERROR_CODE) else None

    # 호출 증거(A-11) — 원문 없이 HMAC·길이·시각만. 호출 전에 status=started를 먼저 기록한다.
    # **기록에 실패하면 모델을 부르지 않는다**(v0.3.0 fail-closed) — 기록 없는 실행은 확인할 수 없다.
    # 키를 읽지 못해도 기록할 수 없으므로 같은 게이트로 끝낸다(모델 미호출).
    try:
        prompt_chars, prompt_hmac = _prompt_digest(built)
        evidence = _new_evidence(provider, model, prompt_chars, prompt_hmac)
    except evidence_store.EvidenceKeyError as err:
        _log('작업 %s HMAC 키를 읽지 못해 모델을 부르지 않습니다: %s' % (job_id, err))
        return 'failed' if _finish(job_id, attempt, error=jobs.EVIDENCE_WRITE_FAILED_ERROR,
                                   code=jobs.EVIDENCE_WRITE_FAILED_CODE) else None

    chat_fn = chat or providers.runtime_chat
    # 기본(주입 없음)은 스트림 — 부분 결과를 모을 수 있는 유일한 경로다. chat을 주입한 테스트는
    # 지금까지처럼 비스트림으로 돌린다(부분 텍스트가 없으므로 타임아웃 result는 NULL).
    if stream is not None:
        stream_fn = stream
    elif chat is not None:
        stream_fn = None
    else:
        stream_fn = providers.runtime_stream_chat
    limit = job_timeout() if timeout is None else timeout
    # 동시 호출 상한(MAX_CONCURRENT_CALLS=1): 슬롯은 실제 호출 스레드가 끝날 때 반납된다(v0.4.0).
    # 대기 상한(HARU_SLOT_WAIT)을 넘기면 모델을 부르지 않고 failed + slot_timeout으로 끝낸다.
    # (증거를 쓰기 전에 슬롯을 잡는다 — 슬롯을 못 잡았는데 "호출이 시작됐다"는 증거를 남기지 않는다.)
    if not acquire_slot():
        _log('작업 %s 동시 호출 슬롯을 %gs 안에 잡지 못해 실행하지 않았습니다(%s).'
             % (job_id, slot_wait(), SLOT_TIMEOUT_CODE))
        return 'failed' if _finish(job_id, attempt, error=SLOT_TIMEOUT_ERROR,
                                   code=SLOT_TIMEOUT_CODE) else None
    # 슬롯을 기다리는 동안(최대 HARU_SLOT_WAIT) 취소가 들어올 수 있다 — 잡은 직후 다시 본다(v0.4.1).
    # v0.4.0은 슬롯 획득 전에만 봐서, 대기 중 취소된 작업이 슬롯이 비는 순간 모델을 불렀다.
    if _cancel_requested(job_id):
        release_slot()   # 호출 스레드가 없으니 슬롯은 여기서 반납한다.
        return 'failed' if _finish(job_id, attempt, error=jobs.CANCEL_BEFORE_CALL_ERROR,
                                   code=jobs.CANCEL_ERROR_CODE) else None
    if not _record_started_evidence(job_id, attempt, evidence):
        release_slot()   # 호출 스레드가 없으니 슬롯은 여기서 반납한다.
        # 0행의 두 사유를 구분한다 — 취소는 started UPDATE에서 원자적으로 판정되므로, 여기서 다시 보면
        # 취소 문구로 정직하게 끝낼 수 있다(호출은 하지 않았다). 그 밖(상태·회차 변경·DB 오류)은 기록 실패다.
        if _cancel_requested(job_id):
            return 'failed' if _finish(job_id, attempt, error=jobs.CANCEL_BEFORE_CALL_ERROR,
                                       code=jobs.CANCEL_ERROR_CODE) else None
        return 'failed' if _finish(job_id, attempt, error=jobs.EVIDENCE_WRITE_FAILED_ERROR,
                                   code=jobs.EVIDENCE_WRITE_FAILED_CODE) else None
    partial_box = {}
    result, error_text, timed_out = _call_with_timeout(
        chat_fn if stream_fn is None else None, built, provider, model, limit,
        job_id=job_id, attempt=attempt, evidence=evidence,
        stream_fn=stream_fn, partial_box=partial_box)
    # 모델 호출이 도는 동안 취소가 들어올 수 있다 — 응답은 버리고 결과를 저장하지 않는다.
    # 증거에는 호출이 끝났다는 사실(returnedAt·응답 HMAC)과 취소 시각만 남긴다(원문 없음).
    cancelled_at = _cancel_signal(job_id)
    if cancelled_at:
        finished = _returned_evidence(evidence, result) if isinstance(result, dict) else evidence
        return 'failed' if _finish(job_id, attempt, error=jobs.CANCEL_AFTER_CALL_ERROR,
                                   code=jobs.CANCEL_ERROR_CODE,
                                   evidence=_cancelled_evidence(finished, cancelled_at)) else None
    if error_text is not None:
        # 응답을 받지 못한 실패 중 타임아웃은 evidence에 timedOutAt을 남기고 code로 구분한다(v0.3.0).
        # (제공자 오류는 status=started 그대로 — "호출은 시작됐고 응답은 돌아오지 않았다".)
        if timed_out:
            # 그때까지 받은 부분 텍스트가 있으면 result에 남긴다(v0.4.3) — state는 failed 그대로다.
            partial_text = partial_box.get('text') or ''
            patch = _timed_out_patch()
            if partial_text:
                # evidence에는 원문 없이 길이만 남긴다(원문은 result 한 곳에만).
                patch['partialChars'] = len(partial_text)
            # lateResultAt·lateResponseHmac 같은 다른 필드를 지우지 않도록 patch로 합친다(v0.4.0).
            timed = _patch_evidence(job_id, patch, attempt=attempt, running_only=True)
            if timed != 'ok':
                _log('작업 %s 타임아웃 증거(timedOutAt) 갱신 실패(%s)' % (job_id, timed))
            return 'failed' if _finish(job_id, attempt, error=error_text,
                                       code=jobs.PROVIDER_TIMEOUT_CODE, partial=partial_text) else None
        return 'failed' if _finish(job_id, attempt, error=error_text, evidence=evidence) else None

    # 정상 완료 — 증거 갱신을 결과 저장과 분리한다(v0.3.0).
    # 갱신이 실패해도 실행은 되돌릴 수 없으므로 결과는 그대로 남기고 evidence_incomplete로 표시만 한다.
    returned = _returned_evidence(evidence, result)
    # PR #5 observation-only port: audit model proposals through the existing
    # server guard. The current job is already approved for generation only;
    # the preview can never stage, approve, or execute the proposed action.
    if action_preview.is_candidate(result.get('reply')):
        try:
            with closing(_connect()) as con, con:
                preview = action_preview.preview_model_reply(result['reply'], message, con)
        except sqlite3.Error:
            preview = action_preview.evidence_unavailable()
        if preview is not None:
            returned['guard'] = preview
    evidence_ok = _update_evidence(job_id, attempt, returned)
    finished = _finish(job_id, attempt, result=result.get('reply'))
    if finished and not evidence_ok:
        _mark_evidence_incomplete(job_id, attempt)
    return 'done' if finished else None


# ---------------------------------------------------------------- 스레드


class Worker:
    """작업 1건씩 집어 처리하는 루프. 스레드 하나.

    poll_interval·timeout을 주지 않으면 환경변수(없으면 기본값)를 쓴다.
    chat을 주면 providers.chat 대신 그것을 부른다(테스트용 · 비스트림이라 타임아웃 부분 결과 없음).
    stream을 주면 providers.stream_chat 대신 그것을 부른다(테스트용 · ('meta'|'delta'|'done', 값) 제너레이터).
    """

    def __init__(self, poll_interval=None, timeout=None, chat=None, stream=None):
        self.poll_interval = _env_seconds('HARU_WORKER_INTERVAL', DEFAULT_POLL_INTERVAL,
                                          MIN_POLL_INTERVAL, MAX_POLL_INTERVAL) \
            if poll_interval is None else max(MIN_POLL_INTERVAL, min(float(poll_interval), MAX_POLL_INTERVAL))
        self.timeout = _env_seconds('HARU_JOB_TIMEOUT', DEFAULT_JOB_TIMEOUT,
                                    MIN_JOB_TIMEOUT, MAX_JOB_TIMEOUT) \
            if timeout is None else max(MIN_JOB_TIMEOUT, min(float(timeout), MAX_JOB_TIMEOUT))
        self.chat = chat
        self.stream = stream
        self._stop = threading.Event()
        self._thread = None
        self.processed = 0

    # -- 상태
    def is_running(self):
        return bool(self._thread and self._thread.is_alive())

    def status(self):
        info = {'running': self.is_running(), 'pollInterval': self.poll_interval,
                'timeout': self.timeout, 'processed': self.processed}
        info.update(call_stats())
        return info

    # -- 실행
    def claim_once(self):
        """작업 1건을 집는다(없으면 None). 스레드 여럿이 동시에 불러도 1건만 집힌다."""
        with closing(_connect()) as con, con:
            return claim(con)

    def run_once(self):
        """집기 → 처리 한 번. 처리했으면 job id, 없으면 None."""
        job_id = self.claim_once()
        if job_id is None:
            return None
        state = process(job_id, chat=self.chat, timeout=self.timeout, stream=self.stream)
        if state in ('done', 'failed'):
            self.processed += 1
        return job_id

    def start(self):
        if self.is_running():
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name=THREAD_NAME, daemon=True)
        self._thread.start()
        return self

    def stop(self, wait=5.0):
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(wait)
        self._thread = None
        return self

    def _loop(self):
        while not self._stop.is_set():
            # 먼저 기다리고, 그다음 한 건. 종료 신호가 오면 대기 중에 바로 빠져나온다.
            if self._stop.wait(self.poll_interval):
                break
            try:
                self.run_once()
            except sqlite3.Error as err:
                _log('DB 오류로 이번 차례를 건너뜁니다: %s' % err)
            except Exception:  # noqa: BLE001 — 루프는 죽지 않는다
                traceback.print_exc(file=sys.stderr)


# ---------------------------------------------------------------- 프로세스 전역


_lock = threading.Lock()
_current = None


def status():
    worker = _current
    info = {
        'enabled': enabled(),
        'running': bool(worker and worker.is_running()),
        'pollInterval': worker.poll_interval if worker else poll_interval(),
        'timeout': worker.timeout if worker else job_timeout(),
        'slotWait': slot_wait(),
    }
    # v0.4.0 관측: "타임아웃으로 실패 처리됐지만 호출은 진행 중"을 health에서 볼 수 있게 한다.
    info.update(call_stats())
    return info


def start(**kwargs):
    """워커를 켠다(이미 돌고 있으면 그대로)."""
    global _current
    with _lock:
        if _current is not None and _current.is_running():
            return _current
        worker = Worker(**kwargs).start()
        _current = worker
        return worker


def stop(wait=5.0):
    global _current
    with _lock:
        worker, _current = _current, None
    if worker is not None:
        worker.stop(wait)
    return worker


def maybe_start():
    """app.main()이 부른다. HARU_WORKER=1일 때만 켜고, 종료할 때 멈추도록 건다."""
    if not enabled():
        return None
    worker = start()
    atexit.register(lambda: worker.stop(2.0))
    _log('작업 실행 워커를 켰습니다(%.2fs 간격, 작업 타임아웃 %gs).' % (worker.poll_interval, worker.timeout))
    return worker
