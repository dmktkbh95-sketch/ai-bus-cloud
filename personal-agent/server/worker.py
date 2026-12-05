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
  워커는 모델을 부르기 **전**(클레임 직후·context 조립 뒤)과 **후**(응답을 받은 뒤)에 이 값을 확인한다.
    전: provider를 부르지 않고 failed (CANCEL_BEFORE_CALL_ERROR)
    후: 결과를 저장하지 않고 failed (CANCEL_AFTER_CALL_ERROR) — 모델 호출 말고는 반영된 것이 없다
  어느 쪽도 자동 재실행하지 않는다. 취소 확인이 DB 오류로 실패하면 그 사실만 로그에 남기고 계속한다
  (확인하지 못한 것을 취소로 단정해 작업을 버리지 않는다 — 실행을 여는 것은 이미 사용자의 승인이다).

중복 실행 방지(원자적 클레임)
  한 문장의 조건부 UPDATE로만 집는다. 두 스레드·두 프로세스가 동시에 불러도
  SQLite 쓰기 직렬화 + `started_at IS NULL` 조건 때문에 정확히 하나만 rowcount 1을 받는다.

동시 호출 상한 1 (v0.3.0)
  워커는 작업 1건을 집어 1건만 처리하고, 모델 호출은 `MAX_CONCURRENT_CALLS=1` 세마포어로
  한 번에 하나만 **시작**한다. 다만 타임아웃으로 응답 대기를 포기한 호출은 데몬 스레드에서
  계속될 수 있어, 그 뒤에 시작하는 호출과는 겹칠 수 있다 — 이 사실은 evidence의 timedOutAt으로 남는다
  ("중단됐다"고 적지 않는 이유와 같다).

타임아웃의 정직한 표기 (v0.3.0, 닷 지적)
  daemon 스레드 join만 끝난 것이므로 모델 호출은 계속될 수 있다. 그래서
    state=failed · error_code=provider_timeout · result NULL · evidence.status='started' + timedOutAt
  으로 남기고 문구에 "응답 대기가 끝났을 뿐 모델 호출이 실제로 중단됐다고 보장할 수 없습니다.
  자동 재실행하지 않았습니다"를 쓴다. 같은 requestId 재요청은 jobs.create가 409로 막는다(자동 재시도 금지).

증거 기록 실패 (v0.3.0)
  호출 **전** status=started 기록이 실패하면 모델을 부르지 않고 failed + `evidence_write_failed`.
  기록 없는 실행은 나중에 확인할 수 없고, 외부 부작용을 내는 작업에서는 곤 감사 불가가 된다(fail-closed).
  호출 **뒤** 기록 갱신이 실패하면 실행을 되돌릴 수 없으므로 결과는 그대로 두고
  `code=evidence_incomplete`만 남긴다(로그에 원인).

승인 소비 표시(approval_consumed_at)
  정상 running 행은 /run이 approval_consumed_at을 남긴다. 집기 전에 옛 running 행을 구제한 뒤
  `running AND approval_consumed_at IS NULL`(승인 기록 자체가 없는 비정상 행)만 failed +
  `orphan_running_no_approval`로 정리한다(jobs.sweep_orphan_running). 모델은 부르지 않는다.

승인 창 검사
  잡은 작업의 approval_expires_at이 지난 값이면 모델을 부르지 않고 failed로 끝낸다
  (error_code=approval_expired). /run이 running으로 올릴 때 만료 시각을 지우므로 정상 경로에는 없고,
  옛 행·다른 기록 경로가 남긴 running 행을 막는 안전망이다.

실행 증거(evidence) — A-11
  모델을 부른 작업에는 `jobs.evidence`에 **최소 메타데이터만** 남긴다(JSON 문자열, 원문 없음):
    callId(uuid) · status(started|returned|cancelled) · provider · model · startedAt · returnedAt ·
    cancelledAt · requestChars · responseChars · responseSha256(원문 해시만) · promptSha256
  모델 응답은 외부 부작용의 영수증이 아니고, 원문을 따로 보관하면 유출·보존 정책 문제가 생긴다.
  그래서 원문은 `result`(사용자에게 보여 줄 답)에만 남기고, evidence에는 해시·글자수만 남긴다.
  호출 전에 status=started를 먼저 기록하므로, 호출 도중 프로세스가 죽어 재시작 복구가
  `recovery_unknown_result`로 내린 작업도 "호출은 시작됐고 응답은 못 받았다"를 증거로 남긴다.
  결과를 버리는 경로(호출 뒤 취소)도 status=cancelled·returnedAt·응답 해시를 남긴다.
  evidence는 **API로 내보내지 않는다**(jobs._row에 없다 — 내부 관측용).

금지 사항(이 파일이 지키는 계약)
  - subprocess·os.system·shell 없음.
  - 파일 쓰기 없음(DB의 jobs 행 갱신만).
  - 모델 호출 외의 외부 네트워크 없음(직접 HTTP를 만들지 않고 providers.chat만 쓴다).
  - payload의 문자열을 명령·인자로 해석하지 않는다. 모델에 넘길 메시지 텍스트일 뿐이다.
"""

import atexit
import hashlib
import json
import os
import sqlite3
import sys
import threading
import traceback
import uuid
from datetime import datetime, timezone

import context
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

# 동시 모델 호출 상한(v0.3.0) — 상수로 고정한다. 타임아웃으로 포기한 호출은 계속될 수 있으므로
# "시작을 직렬화한다"는 뜻이다(모듈 docstring 참고).
MAX_CONCURRENT_CALLS = 1
_call_slots = threading.Semaphore(MAX_CONCURRENT_CALLS)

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
        with _connect() as con:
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

def _sha256(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _prompt_digest(built):
    """모델에 보낸 프롬프트의 (글자수, sha256). 원문이 아니라 해시·길이만 남긴다."""
    system = built.get('system') if isinstance(built.get('system'), str) else ''
    messages = built.get('messages') or []
    chars = len(system)
    for item in messages:
        if isinstance(item, dict) and isinstance(item.get('content'), str):
            chars += len(item['content'])
    canonical = json.dumps({'system': system, 'messages': messages},
                           ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return chars, _sha256(canonical)


def _evidence_json(evidence):
    """jobs.evidence에 넣을 JSON 문자열. None이면 NULL(기존 값 유지 — _finish의 COALESCE)."""
    if evidence is None:
        return None
    return json.dumps(evidence, ensure_ascii=False, sort_keys=True)


def _new_evidence(provider, model, request_chars, prompt_sha256):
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
        'requestChars': request_chars,
        'responseChars': 0,
        'responseSha256': None,
        'promptSha256': prompt_sha256,
    }


def _timed_out_evidence(evidence, timed_out_at=None):
    """응답 대기를 포기한 호출의 증거.

    status는 **started 그대로** 둔다 — 호출은 시작됐고 응답은 돌아오지 않았다. 그 호출이 실제로
    계속되고 있을 수 있으므로 returned/cancelled 어느 쪽으로도 적지 않는다.
    """
    if evidence is None:
        return None
    updated = dict(evidence)
    updated['status'] = 'started'
    updated['timedOutAt'] = timed_out_at or _now()
    return updated


def _returned_evidence(evidence, result):
    """호출이 응답을 돌려준 경우. 해시는 **원문 문자열**의 sha256이다(원문은 저장하지 않는다)."""
    reply = result.get('reply') if isinstance(result, dict) else None
    text = reply if isinstance(reply, str) else ''
    updated = dict(evidence)
    updated.update({
        'status': 'returned',
        'returnedAt': _now(),
        'provider': (result or {}).get('provider') or evidence['provider'],
        'model': (result or {}).get('model') or evidence['model'],
        'responseChars': len(text),
        'responseSha256': _sha256(text),
    })
    return updated


def _cancelled_evidence(evidence, cancelled_at):
    """결과를 버린 경우(호출 뒤 취소). 응답 해시·길이는 남기고 상태만 cancelled로 바꾼다."""
    if evidence is None:
        return None
    updated = dict(evidence)
    updated['status'] = 'cancelled'
    updated['cancelledAt'] = cancelled_at or _now()
    return updated


def _record_started_evidence(job_id, evidence):
    """호출 **전에** status=started를 기록한다. 반환: 기록됐는가(v0.3.0).

    그래야 호출 도중 프로세스가 죽어도 "모델 호출은 시작됐다"는 사실이 남는다
    (재시작 복구는 이 작업을 recovery_unknown_result로 내린다).
    **이 기록이 실패하면 호출자는 모델을 부르면 안 된다** — 기록 없는 실행은 나중에 확인할 수 없다
    (fail-closed). 그래서 성공 여부를 돌려준다.
    """
    try:
        with _connect() as con:
            con.execute(
                "UPDATE jobs SET evidence = ? WHERE id = ? AND state = 'running'",
                (_evidence_json(evidence), job_id),
            )
        return True
    except sqlite3.Error as err:
        _log('작업 %s 증거 기록 실패(모델을 부르지 않습니다): %s' % (job_id, err))
        return False


def _update_evidence(job_id, evidence):
    """호출 **뒤** 증거 갱신(응답 해시·시각·status=returned/cancelled). 실패하면 False.

    실패해도 실행(모델 호출)은 되돌릴 수 없으므로 결과 저장을 막지 않는다. 호출자가
    `code=evidence_incomplete`로 표시한다.
    """
    try:
        with _connect() as con:
            con.execute(
                "UPDATE jobs SET evidence = ?, updated_at = ? WHERE id = ? AND state = 'running'",
                (_evidence_json(evidence), _now(), job_id),
            )
        return True
    except sqlite3.Error as err:
        _log('작업 %s 증거 갱신 실패(결과는 저장하고 evidence_incomplete로 표시): %s' % (job_id, err))
        return False


def _mark_evidence_incomplete(job_id):
    """호출 뒤 증거 갱신에 실패한 작업을 표시한다. result·state는 건드리지 않는다.

    error 미쓰기.
    """
    try:
        with _connect() as con:
            con.execute(
                "UPDATE jobs SET error_code = ?, updated_at = ? WHERE id = ? AND state = 'done'",
                (jobs.EVIDENCE_INCOMPLETE_CODE, _now(), job_id),
            )
    except sqlite3.Error as err:
        _log('작업 %s evidence_incomplete 표시 실패: %s' % (job_id, err))


def _finish(job_id, result=None, error=None, code=None, evidence=None):
    """클레임한 작업을 done 또는 failed로 끝낸다(running일 때만). `code`는 실패 사유의 기계용 이름.

    `evidence`는 모델 호출 메타데이터 dict다. None이면 기존 값을 건드리지 않는다(COALESCE) —
    모델을 부르지 않은 종료(만료·취소·DB 오류)가 남아 있는 증거를 지우지 않게.
    """
    now = _now()
    try:
        with _connect() as con:
            if error is not None:
                cur = con.execute(
                    "UPDATE jobs SET state = 'failed', error = ?, error_code = ?, result = NULL, finished_at = ?, "
                    "updated_at = ?, evidence = COALESCE(?, evidence) WHERE id = ? AND state = 'running'",
                    (str(error).strip()[:ERROR_MAX], code, now, now, _evidence_json(evidence), job_id),
                )
            else:
                text = result if isinstance(result, str) else ''
                cur = con.execute(
                    "UPDATE jobs SET state = 'done', result = ?, error = NULL, error_code = NULL, finished_at = ?, "
                    "updated_at = ?, evidence = COALESCE(?, evidence) "
                    "WHERE id = ? AND state = 'running' AND cancel_requested_at IS NULL",
                    (text[:RESULT_MAX], now, now, _evidence_json(evidence), job_id),
                )
                if cur.rowcount != 1:
                    # 확인과 저장 사이(마이크로초)에 취소가 들어왔다 — 결과를 쓰지 않고 취소 문구로 끝낸다.
                    # 증거도 cancelled로 바꾼다(응답 해시·길이는 그대로 — 호출은 끝났다는 사실이 남는다).
                    cur = con.execute(
                        "UPDATE jobs SET state = 'failed', error = ?, error_code = ?, result = NULL, finished_at = ?, "
                        "updated_at = ?, evidence = COALESCE(?, evidence) "
                        "WHERE id = ? AND state = 'running' AND cancel_requested_at IS NOT NULL",
                        (jobs.CANCEL_AFTER_CALL_ERROR, jobs.CANCEL_ERROR_CODE, now, now,
                         _evidence_json(_cancelled_evidence(evidence, now)), job_id),
                    )
            return cur.rowcount == 1
    except sqlite3.Error as err:
        _log('작업 %s 결과 저장 실패: %s' % (job_id, err))
        return False


def _call_with_timeout(chat_fn, built, provider, model, timeout):
    """모델 호출 1회에 시간 상한을 건다. (결과, 오류문장, 시간초과여부).

    anthropic·gemini SDK 없이 표준 라이브러리만 쓰므로, 호출을 데몬 스레드에서 돌리고
    join(timeout)으로 기다린다. **join이 끝난 것은 응답 대기를 그만둔 것이지 모델 호출을 중단한
    것이 아니다** — 늦게 끝난 호출은 계속될 수 있고 결과만 버린다. 그래서 문구도 "중단"이라고 쓰지 않는다.
    동시 호출은 `MAX_CONCURRENT_CALLS`(=1) 세마포어로 시작을 직렬화한다.
    """
    box = {}

    def target():
        try:
            box['result'] = chat_fn(built, provider=provider, model=model)
        except BaseException as err:  # noqa: BLE001 — 워커가 죽지 않게 전부 받는다
            box['error'] = err

    thread = threading.Thread(target=target, name='haru-job-call', daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        error_text = '모델 응답이 %g초 안에 오지 않아 작업을 실패로 표시했어요. %s' % (
            timeout, jobs.PROVIDER_TIMEOUT_TEXT)
        return None, error_text, True
    if 'error' in box:
        return None, _describe_error(box['error']), False
    result = box.get('result')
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


def process(job_id, chat=None, timeout=None):
    """클레임된 작업 1건을 처리한다. 끝난 상태('done'|'failed'|None)를 돌려준다."""
    try:
        with _connect() as con:
            row = con.execute(
                "SELECT id, title, payload, conversation_id, state, started_at, approved_at, "
                "approval_expires_at FROM jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
    except sqlite3.Error as err:
        _log('작업 %s 조회 실패: %s' % (job_id, err))
        return None
    if row is None or row['state'] != 'running':
        return None

    # 승인 유효 시간이 지난 작업은 실행하지 않는다 — 승인 창은 실행 자격의 일부다.
    # /run이 running으로 올릴 때 만료 시각을 지우므로 정상 경로에서는 걸리지 않는다.
    # 옛 행이나 다른 기록 경로가 남긴 running 행을 막는 안전망이고, 모델은 부르지 않는다.
    if jobs.approval_window_passed(row['approval_expires_at']):
        _log('작업 %s 승인 유효 시간이 지나 실행하지 않습니다.' % job_id)
        return 'failed' if _finish(job_id, error=jobs.APPROVAL_EXPIRED_ERROR,
                                   code=jobs.APPROVAL_EXPIRED_ERROR_CODE) else None

    message = job_message(row)
    if not message:
        return 'failed' if _finish(job_id, error='작업에 실행할 내용(message)이 없어요.') else None

    # A-11: 실행 전에 취소 요청이 와 있으면 모델을 부르지 않는다(비용·부수효과 없음).
    if _cancel_requested(job_id):
        return 'failed' if _finish(job_id, error=jobs.CANCEL_BEFORE_CALL_ERROR,
                                   code=jobs.CANCEL_ERROR_CODE) else None

    provider, model = job_provider(row)
    try:
        with _connect() as con:
            built = context.build_context(con, message, conversation_id=row['conversation_id'] or '')
    except sqlite3.Error as err:
        _log('작업 %s context 조립 실패: %s' % (job_id, err))
        return 'failed' if _finish(job_id, error='작업 내용을 준비하다 DB 오류가 났어요.') else None
    except providers.ProviderError as err:
        return 'failed' if _finish(job_id, error=_describe_error(err)) else None

    # context를 만드는 사이에 취소가 들어올 수 있다 — 호출 직전에 다시 본다.
    if _cancel_requested(job_id):
        return 'failed' if _finish(job_id, error=jobs.CANCEL_BEFORE_CALL_ERROR,
                                   code=jobs.CANCEL_ERROR_CODE) else None

    # 호출 증거(A-11) — 원문 없이 해시·길이·시각만. 호출 전에 status=started를 먼저 기록한다.
    # **기록에 실패하면 모델을 부르지 않는다**(v0.3.0 fail-closed) — 기록 없는 실행은 확인할 수 없다.
    prompt_chars, prompt_sha = _prompt_digest(built)
    evidence = _new_evidence(provider, model, prompt_chars, prompt_sha)
    if not _record_started_evidence(job_id, evidence):
        return 'failed' if _finish(job_id, error=jobs.EVIDENCE_WRITE_FAILED_ERROR,
                                   code=jobs.EVIDENCE_WRITE_FAILED_CODE) else None

    chat_fn = chat or providers.chat
    limit = job_timeout() if timeout is None else timeout
    with _call_slots:   # 동시 모델 호출 상한(MAX_CONCURRENT_CALLS=1) — 시작을 직렬화한다
        result, error_text, timed_out = _call_with_timeout(chat_fn, built, provider, model, limit)
    # 모델 호출이 도는 동안 취소가 들어올 수 있다 — 응답은 버리고 결과를 저장하지 않는다.
    # 증거에는 호출이 끝났다는 사실(returnedAt·응답 해시)과 취소 시각만 남긴다(원문 없음).
    cancelled_at = _cancel_signal(job_id)
    if cancelled_at:
        finished = _returned_evidence(evidence, result) if isinstance(result, dict) else evidence
        return 'failed' if _finish(job_id, error=jobs.CANCEL_AFTER_CALL_ERROR,
                                   code=jobs.CANCEL_ERROR_CODE,
                                   evidence=_cancelled_evidence(finished, cancelled_at)) else None
    if error_text is not None:
        # 응답을 받지 못한 실패 중 타임아웃은 evidence에 timedOutAt을 남기고 code로 구분한다(v0.3.0).
        # (제공자 오류는 status=started 그대로 — "호출은 시작됐고 응답은 돌아오지 않았다".)
        if timed_out:
            timed = _update_evidence(job_id, _timed_out_evidence(evidence))
            if not timed:
                _log('작업 %s 타임아웃 증거(timedOutAt) 갱신 실패' % job_id)
            return 'failed' if _finish(job_id, error=error_text, code=jobs.PROVIDER_TIMEOUT_CODE) else None
        return 'failed' if _finish(job_id, error=error_text, evidence=evidence) else None

    # 정상 완료 — 증거 갱신을 결과 저장과 분리한다(v0.3.0).
    # 갱신이 실패해도 실행은 되돌릴 수 없으므로 결과는 그대로 남기고 evidence_incomplete로 표시만 한다.
    returned = _returned_evidence(evidence, result)
    evidence_ok = _update_evidence(job_id, returned)
    finished = _finish(job_id, result=result.get('reply'))
    if finished and not evidence_ok:
        _mark_evidence_incomplete(job_id)
    return 'done' if finished else None


# ---------------------------------------------------------------- 스레드


class Worker:
    """작업 1건씩 집어 처리하는 루프. 스레드 하나.

    poll_interval·timeout을 주지 않으면 환경변수(없으면 기본값)를 쓴다.
    chat을 주면 providers.chat 대신 그것을 부른다(테스트용).
    """

    def __init__(self, poll_interval=None, timeout=None, chat=None):
        self.poll_interval = _env_seconds('HARU_WORKER_INTERVAL', DEFAULT_POLL_INTERVAL,
                                          MIN_POLL_INTERVAL, MAX_POLL_INTERVAL) \
            if poll_interval is None else max(MIN_POLL_INTERVAL, min(float(poll_interval), MAX_POLL_INTERVAL))
        self.timeout = _env_seconds('HARU_JOB_TIMEOUT', DEFAULT_JOB_TIMEOUT,
                                    MIN_JOB_TIMEOUT, MAX_JOB_TIMEOUT) \
            if timeout is None else max(MIN_JOB_TIMEOUT, min(float(timeout), MAX_JOB_TIMEOUT))
        self.chat = chat
        self._stop = threading.Event()
        self._thread = None
        self.processed = 0

    # -- 상태
    def is_running(self):
        return bool(self._thread and self._thread.is_alive())

    def status(self):
        return {'running': self.is_running(), 'pollInterval': self.poll_interval,
                'timeout': self.timeout, 'processed': self.processed}

    # -- 실행
    def claim_once(self):
        """작업 1건을 집는다(없으면 None). 스레드 여럿이 동시에 불러도 1건만 집힌다."""
        with _connect() as con:
            return claim(con)

    def run_once(self):
        """집기 → 처리 한 번. 처리했으면 job id, 없으면 None."""
        job_id = self.claim_once()
        if job_id is None:
            return None
        state = process(job_id, chat=self.chat, timeout=self.timeout)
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
    return {
        'enabled': enabled(),
        'running': bool(worker and worker.is_running()),
        'pollInterval': worker.poll_interval if worker else poll_interval(),
        'timeout': worker.timeout if worker else job_timeout(),
    }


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
