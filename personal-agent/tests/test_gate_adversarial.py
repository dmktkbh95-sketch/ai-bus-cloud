#!/usr/bin/env python3
"""승인 게이트 적대적 24케이스 — 표준 라이브러리만.

  python3 tests/test_gate_adversarial.py
종료 코드 0 = 전부 통과.

출처: output/ai-bus/haru-claude-review/results/approval_attacks.md 의 적대적 케이스 표를 코드로
옮긴 것이다. 케이스 이름(T01~T24)은 그 표의 ID를 그대로 쓴다. 표와 다르게 판단한 곳은 각 케이스
주석에 이유를 적었다(코드가 이미 의도적으로 다르게 동작하는 경우 — 기대값을 코드에 맞춘 것이 아니라
무엇이 방어선인지 다시 적은 것이다).

지키는 것
  - 워커가 실제로 집는지는 조건 문자열을 복사해 단언하지 않고 `worker.claim()`을 **실행해 관찰**한다
    (T22). 문자열을 복사하면 코드를 바꿔도 테스트가 통과한다.
  - 만료 판정은 메시지 문구가 아니라 `JobError.code`로 단언한다(T06, S01).
  - approval_race는 `request_started_at`에 **고정 과거값**(PAST)을 줘 밀리초 해상도에 기대지 않는다
    (T15). 실제 서버는 요청 도착 시각을 넣으므로 이 값은 "이 요청은 첫 승인보다 먼저 시작됐다"는
    뜻이고, 그 경우만 동시 승인으로 본다.
  - DB는 이 파일이 만든 임시 디렉터리의 파일만 쓴다 — `server/data/app.db`는 건드리지 않는다
    (main()이 시작할 때 경로를 확인하고 아니면 중단한다). 비밀값·토큰도 코드에 넣지 않는다
    (토큰은 approve()가 만든 것만 쓴다).
  - 모델은 부르지 않는다. 이 환경에 Ollama가 없으므로, "모델을 부르지 않았다"는 **가짜 provider의
    호출 횟수 0**으로 단언한다(T01, T17, S01). 모델 호출이 성공하는 경로는 이 파일의 대상이 아니다.
  - 각 호출은 제품과 같은 트랜잭션 경계로 감싼다(app.py의 `with connect()`): 성공하면 커밋,
    JobError면 롤백. approve/cancel/set_state는 커밋을 호출자에게 맡기므로, 이렇게 해야 테스트가
    제품과 같은 커밋 경계에서 판정한다.

상태 코드는 실제 HTTP 응답이 아니라 `jobs.JobError.status`를 본다 — 핸들러가 그 값을 그대로 쓰지만,
HTTP 계층(핸들러의 상태코드·errorCode 직렬화)은 이 파일이 검증하지 않는다. 다만 비ASCII 승인 입력의
HTTP 응답(403/409 + 연결 유지)은 `tests/smoke_test.py`가 실제 서버를 띄워 확인한다.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))

# 임시 DB·HMAC 키 — 실사용 DB(server/data/app.db)를 절대 열지 않는다.
TMP = tempfile.mkdtemp(prefix='haru-gate-test-')
os.environ['HARU_DB'] = str(Path(TMP) / 'app.db')
os.environ['HARU_HMAC_KEY_PATH'] = str(Path(TMP) / '.hmac-key')
# 워커 스레드·모델·외부 API는 켜지 않는다. worker.process()는 chat을 주입해 부른다.
for _key in ('HARU_WORKER', 'HARU_LEGACY_RESCUE', 'GEMINI_API_KEY', 'GROQ_API_KEY',
             'OPENROUTER_API_KEY', 'HARU_ALLOW_EXTERNAL', 'HARU_ENABLE_RESEARCH'):
    os.environ.pop(_key, None)
os.environ['OLLAMA_HOST'] = 'http://127.0.0.1:59997'

import app  # noqa: E402
import jobs  # noqa: E402
import worker  # noqa: E402

# 고정 과거값 — "이 승인 요청은 첫 승인보다 먼저 시작됐다"(T15)와 "만료됐다"(T06·T07·S01)를
# 결정적으로 표현한다. 해석 가능한 값을 쓴다: 0000년은 datetime이 못 읽어 '_parse_iso'가 None을 내고,
# 그러면 만료 사유가 "지난 시각"이 아니라 "읽을 수 없음"(fail-closed) 갈래로 간다.
PAST = '2000-01-01T00:00:00.000+00:00'
COLUMN_NAME = re.compile(r'^[a-z_]+$')

failures = []
checks = 0
cases = 0
defects = []


def check(name, ok, detail=''):
    global checks
    checks += 1
    if ok:
        print('  ok   %s' % name)
    else:
        print('  FAIL %s %s' % (name, detail))
        failures.append(name)


def note_defect(name, detail):
    """게이트는 지켜지지만 실패 방식이 계약과 다른 경우 — 통과로 세지 않고 결함 후보로 모아 보고한다.

    기대값을 현재 동작에 맞추지 않기 위한 장치다: 테스트는 **지켜져야 할 것**(실행되지 않음·승인 보존)만
    단언하고, 그 밖의 어긋남은 여기에 적어 BACKLOG.md로 넘긴다.
    """
    print('  DEFECT %s %s' % (name, detail))
    defects.append('%s — %s' % (name, detail))


class FakeChat:
    """모델 호출 대체. 실제로 불렸는지 세기만 한다(이 환경에 Ollama가 없다)."""

    def __init__(self):
        self.calls = 0

    def __call__(self, built, provider='', model=''):
        self.calls += 1
        return {'reply': '가짜 응답', 'provider': provider, 'model': model}


class Gate:
    """한 케이스가 쓰는 DB 연결과 단언 도우미. 케이스마다 jobs 테이블을 비운다."""

    def __init__(self):
        self.con = app.connect()

    def reset(self):
        self.con.rollback()
        self.con.execute('DELETE FROM jobs')
        self.con.commit()

    # ---- 제품과 같은 트랜잭션 경계 -------------------------------------
    def call_ok(self, fn, *a, **kw):
        result = fn(self.con, *a, **kw)
        self.con.commit()
        return result

    def call_err(self, fn, *a, **kw):
        try:
            result = fn(self.con, *a, **kw)
            self.con.commit()
        except jobs.JobError as err:
            self.con.rollback()
            return err
        raise AssertionError('%s가 JobError를 내지 않았습니다: %r' % (getattr(fn, '__name__', fn), result))

    def expect(self, status, code, fn, *a, **kw):
        err = self.call_err(fn, *a, **kw)
        check('%s → status=%s' % (getattr(fn, '__name__', fn), status), err.status == status,
              'got %s (%s)' % (err.status, err.code))
        if code:
            check('%s → code=%s' % (getattr(fn, '__name__', fn), code), err.code == code,
                  'got %r' % (err.code,))
        return err

    # ---- 조회·조작 -----------------------------------------------------
    def new(self, title='t', payload=None, request_id=None, conversation_id=None):
        job, created = self.call_ok(jobs.create, title=title, payload=payload,
                                    request_id=request_id, conversation_id=conversation_id)
        assert created, '새 작업이 만들어지지 않았습니다'
        return job

    def approved(self, **kw):
        job = self.new(**kw)
        job, token, _ = self.call_ok(jobs.approve, job['id'], job['actionHash'])
        return job, token

    def row(self, jid):
        return self.con.execute('SELECT * FROM jobs WHERE id = ?', (jid,)).fetchone()

    def snapshot(self, jid):
        row = self.row(jid)
        return dict(row) if row is not None else None

    def update(self, jid, **cols):
        for name in cols:
            assert COLUMN_NAME.match(name), '컬럼 이름이 이상합니다: %r' % name
        sets = ', '.join('%s = ?' % name for name in cols)
        self.con.execute('UPDATE jobs SET %s WHERE id = ?' % sets, (*cols.values(), jid))
        self.con.commit()

    def count(self):
        return self.con.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]

    def assert_untouched(self, name, before, jid):
        after = self.snapshot(jid)
        check('%s → DB 전부 불변' % name, after == before,
              'before=%r after=%r' % (before, after))

    def assert_not_executed(self, name, jid):
        """승인이 열리지 않았는지 — 실행 표시(started_at·attempt·approval_consumed_at)가 없어야 한다."""
        row = self.row(jid)
        check('%s → 실행되지 않음(모델을 부를 자격 없음)' % name,
              row['state'] != 'running' and row['approval_consumed_at'] is None
              and int(row['attempt'] or 0) == 0,
              'state=%r consumed=%r attempt=%r' % (row['state'], row['approval_consumed_at'], row['attempt']))


# ====================================================================== 케이스

def case_T01(g):
    """승인 없이 /run — 409, DB 전부 불변. 워커도 집지 않고 모델은 0회."""
    job = g.new(title='승인 전')
    before = g.snapshot(job['id'])
    g.expect(409, None, jobs.run, job['id'], '아무토큰')
    g.assert_untouched('T01', before, job['id'])
    check('T01 → state=pending_approval', g.row(job['id'])['state'] == 'pending_approval')
    # 워커 경로까지 확인한다 — 승인 없이는 집히지도, 모델이 불리지도 않는다.
    check('T01 → worker.claim()이 집지 않음', worker.claim(g.con) is None)
    fake = FakeChat()
    check('T01 → worker.process()가 처리하지 않음', worker.process(job['id'], chat=fake) is None)
    check('T01 → 모델 호출 0회', fake.calls == 0, 'calls=%d' % fake.calls)


def case_T02(g):
    """토큰 없이/빈 토큰 — 403, 상태·토큰 불변."""
    job, token = g.approved()
    before = g.snapshot(job['id'])
    g.expect(403, None, jobs.run, job['id'], None)
    g.expect(403, None, jobs.run, job['id'], '  ')
    g.assert_untouched('T02', before, job['id'])
    check('T02 → 토큰 그대로', g.row(job['id'])['approval_token'] == token)


def case_T03(g):
    """틀린 토큰(정답+'x') — 403, state·token·expires 불변."""
    job, token = g.approved()
    before = g.snapshot(job['id'])
    g.expect(403, None, jobs.run, job['id'], token + 'x')
    g.assert_untouched('T03', before, job['id'])


def case_T04(g):
    """정상 승인→실행 — running, 토큰·만료 소거, 아직 워커가 집지 않음(started_at NULL)."""
    job, token = g.approved()
    result = g.call_ok(jobs.run, job['id'], token)
    row = g.row(job['id'])
    check('T04 → 응답 state=running', result['state'] == 'running', str(result['state']))
    check('T04 → DB state=running', row['state'] == 'running')
    check('T04 → approval_token 소거', row['approval_token'] is None)
    check('T04 → approval_expires_at 소거', row['approval_expires_at'] is None)
    check('T04 → started_at NULL(워커 몫)', row['started_at'] is None, str(row['started_at']))
    check('T04 → 승인 소비 표시(approval_consumed_at) · 회차 1',
          row['approval_consumed_at'] is not None and int(row['attempt'] or 0) == 1,
          'consumed=%r attempt=%r' % (row['approval_consumed_at'], row['attempt']))


def case_T05(g):
    """토큰 재사용(리플레이) — 409, state=running 유지(이중 실행 없음)."""
    job, token = g.approved()
    g.call_ok(jobs.run, job['id'], token)
    g.expect(409, None, jobs.run, job['id'], token)
    row = g.row(job['id'])
    check('T05 → state=running 유지', row['state'] == 'running')
    check('T05 → 회차가 늘지 않음(이중 실행 없음)', int(row['attempt'] or 0) == 1, str(row['attempt']))


def case_T06(g):
    """만료 후 올바른 토큰 — 409 approval_expired, 토큰·만료 소거, state·approved_at 유지."""
    job, token = g.approved()
    approved_at = g.row(job['id'])['approved_at']
    g.update(job['id'], approval_expires_at=PAST)
    g.expect(409, 'approval_expired', jobs.run, job['id'], token)
    row = g.row(job['id'])
    check('T06 → state=pending_approval 유지', row['state'] == 'pending_approval', str(row['state']))
    check('T06 → 토큰 소거', row['approval_token'] is None)
    check('T06 → 만료 시각 소거', row['approval_expires_at'] is None)
    check('T06 → 승인 이력(approved_at) 유지', row['approved_at'] == approved_at)


def case_T07(g):
    """만료 후 틀린 토큰 — 403, 토큰·만료 시각 그대로(남의 승인 무효화 DoS 차단)."""
    job, token = g.approved()
    g.update(job['id'], approval_expires_at=PAST)
    before = g.snapshot(job['id'])
    g.expect(403, None, jobs.run, job['id'], 'wrong-token')
    g.assert_untouched('T07', before, job['id'])
    check('T07 → 토큰 살아 있음', g.row(job['id'])['approval_token'] == token)

    # 같은 위협을 비ASCII 토큰으로 시도한 경우. 2026-12-05 확정 결함이었던 지점이다 — 예전에는
    # hmac.compare_digest가 TypeError를 내고 핸들러가 잡지 않아 응답 없이 연결이 끊겼다.
    # 지금은 토큰 불일치(403)이고, 지켜져야 할 것(실행 없음·승인 보존)은 그대로다.
    before = g.snapshot(job['id'])
    g.expect(403, None, jobs.run, job['id'], '틀림')
    g.assert_not_executed('T07(비ASCII 토큰)', job['id'])
    g.assert_untouched('T07(비ASCII 토큰)', before, job['id'])
    check('T07(비ASCII 토큰) → 승인 보존', g.row(job['id'])['approval_token'] == token)


def case_T08(g):
    """승인 후 title 변조 — 409, 실행 안 됨, 승인은 무효화(토큰 소거).

    표는 코드를 action_mismatch로 적었지만(v0.2 기준), 지금 코드는 서버 쪽 내용이 바뀐 경우를
    payload_changed로 구분한다(v0.4.0 — jobs.py 문서). 방어선은 같다: 실행하지 않고 승인을 버린다.
    그래서 코드는 두 이름만 허용하고, 실제 값을 출력해 기록한다.
    """
    job, token = g.approved(title='원래 제목')
    g.update(job['id'], title='다른 제목')
    err = g.expect(409, None, jobs.run, job['id'], token)
    check('T08 → code가 payload_changed/action_mismatch',
          err.code in ('payload_changed', 'action_mismatch'), 'got %r' % (err.code,))
    row = g.row(job['id'])
    g.assert_not_executed('T08', job['id'])
    check('T08 → state=pending_approval 유지', row['state'] == 'pending_approval')
    check('T08 → 승인 무효화(토큰 소거)', row['approval_token'] is None)
    check('T08 → 승인 무효화(approved_at 소거)', row['approved_at'] is None)
    retry = g.call_err(jobs.run, job['id'], token)
    check('T08 → 같은 토큰 재시도도 409(승인 없음)', retry.status == 409, '%s %r' % (retry.status, retry.code))


def case_T09(g):
    """승인 후 payload.provider만 변조 — 409, 실행 안 됨(외부 제공자로 새지 않음)."""
    payload = {'message': '원래 메시지', 'provider': 'ollama'}
    job, token = g.approved(title='제공자', payload=payload)
    g.update(job['id'], payload=json.dumps({'message': '원래 메시지',
                                            'provider': 'http://evil.example/v1'}, ensure_ascii=False))
    g.expect(409, None, jobs.run, job['id'], token)
    g.assert_not_executed('T09', job['id'])
    check('T09 → 승인 무효화(토큰 소거)', g.row(job['id'])['approval_token'] is None)


def case_T10(g):
    """승인 후 conversation_id 변조 — 409, 실행 안 됨(다른 대화 문맥으로 실행 금지)."""
    job, token = g.approved(title='대화', conversation_id='conv-a')
    g.update(job['id'], conversation_id='conv-b')
    g.expect(409, None, jobs.run, job['id'], token)
    g.assert_not_executed('T10', job['id'])


def case_T11(g):
    """approved_hash 비우기/삭제 — 둘 다 409, 실행 안 됨(해시 대조 건너뛰기 차단)."""
    for label, value in (('NULL', None), ('빈 문자열', '')):
        g.reset()
        job, token = g.approved(title='해시-' + label)
        g.update(job['id'], approved_hash=value)
        g.expect(409, None, jobs.run, job['id'], token)
        check('T11(%s) → state=pending_approval 유지' % label,
              g.row(job['id'])['state'] == 'pending_approval')
        g.assert_not_executed('T11(%s)' % label, job['id'])


def case_T12(g):
    """낡은 expectedActionHash로 승인 — 409 action_mismatch, 토큰·approved_at NULL 유지."""
    job = g.new(title='낡은 화면')
    stale = job['actionHash']
    g.update(job['id'], title='바뀐 제목')
    g.expect(409, 'action_mismatch', jobs.approve, job['id'], stale)
    row = g.row(job['id'])
    check('T12 → 토큰 NULL', row['approval_token'] is None)
    check('T12 → approved_at NULL', row['approved_at'] is None)


def case_T13(g):
    """expectedActionHash 누락 — 400, 토큰 NULL(해시 없는 맹목 승인 차단)."""
    job = g.new(title='해시 없음')
    for label, value in (('None', None), ('빈 문자열', ''), ('공백', '   ')):
        g.expect(400, None, jobs.approve, job['id'], value)
        check('T13(%s) → 토큰 NULL' % label, g.row(job['id'])['approval_token'] is None)


def case_T14(g):
    """재승인 시 이전 토큰 무효화 — A는 403, B는 200."""
    job, token_a = g.approved(title='재승인')
    current = g.call_ok(jobs.get, job['id'])
    _, token_b, _ = g.call_ok(jobs.approve, job['id'], current['actionHash'])
    check('T14 → 두 토큰이 다름', token_a != token_b)
    g.expect(403, None, jobs.run, job['id'], token_a)
    result = g.call_ok(jobs.run, job['id'], token_b)
    check('T14 → 새 토큰으로 실행됨', result['state'] == 'running', str(result['state']))
    check('T14 → 실행 뒤 토큰 소거', g.row(job['id'])['approval_token'] is None)


def case_T15(g):
    """동시 승인(순차 시뮬레이션) — 두 번째는 409 approval_race, 첫 토큰은 그대로 살아 있다."""
    job = g.new(title='동시 승인')
    current = g.call_ok(jobs.get, job['id'])
    job_a, token_a, _ = g.call_ok(jobs.approve, job['id'], current['actionHash'])
    approved_at = g.row(job['id'])['approved_at']
    g.expect(409, 'approval_race', jobs.approve, job['id'], current['actionHash'], PAST)
    row = g.row(job['id'])
    check('T15 → DB 토큰은 첫 승인 것 그대로', row['approval_token'] == token_a)
    check('T15 → approved_at 그대로', row['approved_at'] == approved_at)
    result = g.call_ok(jobs.run, job['id'], token_a)
    check('T15 → 첫 토큰으로 정상 실행', result['state'] == 'running', str(result['state']))


def case_T16(g):
    """승인 후 취소 → 옛 토큰으로 실행 — 409, state=failed 유지."""
    job, token = g.approved(title='취소')
    cancelled = g.call_ok(jobs.cancel, job['id'])
    check('T16 → cancel state=failed', cancelled['state'] == 'failed', str(cancelled['state']))
    row = g.row(job['id'])
    check('T16 → cancel 토큰·만료 소거', row['approval_token'] is None and row['approval_expires_at'] is None)
    check('T16 → cancel 사유(cancelled)', row['error'] == jobs.CANCEL_ERROR and row['error_code'] == 'cancelled',
          '%r %r' % (row['error'], row['error_code']))
    g.expect(409, None, jobs.run, job['id'], token)
    check('T16 → state=failed 유지', g.row(job['id'])['state'] == 'failed')


def case_T17(g):
    """실행 중 작업 취소 — 표는 409를 적었지만 지금 설계(A-11)는 취소 **요청**을 받는다(200, state 유지).

    앱이 워커 스레드를 죽일 수 없으므로 cancel은 cancel_requested_at만 남기고, 워커가 집어 정리한다.
    그래서 이 케이스는 표 대신 실제 동작을 단언한다: ① 취소 요청이 200으로 접수되고 state는 running
    ② 그 뒤 워커가 모델을 **부르지 않고** failed + cancelled로 끝낸다(호출 0회를 센다).
    """
    job, token = g.approved(title='실행 중 취소')
    g.call_ok(jobs.run, job['id'], token)
    cancelled = g.call_ok(jobs.cancel, job['id'])
    row = g.row(job['id'])
    check('T17 → 취소 요청 접수(200, state=running 유지)', cancelled['state'] == 'running')
    check('T17 → cancel_requested_at 기록', row['cancel_requested_at'] is not None)
    fake = FakeChat()
    outcome = worker.process(job['id'], chat=fake)
    row = g.row(job['id'])
    check('T17 → 워커가 failed로 정리', outcome == 'failed' and row['state'] == 'failed',
          '%r %r' % (outcome, row['state']))
    check('T17 → 모델 호출 0회', fake.calls == 0, 'calls=%d' % fake.calls)
    check('T17 → 실패 사유 cancelled', row['error_code'] == 'cancelled', str(row['error_code']))


def case_T18(g):
    """set_state로 running 우회 — 미승인·승인 모두 409, state 불변."""
    pending = g.new(title='상태 우회')
    g.expect(409, None, jobs.set_state, pending['id'], 'running')
    check('T18(미승인) → pending_approval 유지', g.row(pending['id'])['state'] == 'pending_approval')

    g.reset()
    job, token = g.approved(title='상태 우회 승인')
    g.expect(409, None, jobs.set_state, job['id'], 'running')
    row = g.row(job['id'])
    check('T18(승인) → pending_approval 유지', row['state'] == 'pending_approval')
    check('T18(승인) → 토큰 그대로(우회 시도가 승인을 건드리지 않음)', row['approval_token'] == token)


def case_T19(g):
    """끝난 작업 부활 — failed·done 각각 set_state/approve 모두 409, state 불변."""
    failed = g.new(title='실패 부활')
    g.call_ok(jobs.cancel, failed['id'])
    failed_hash = g.call_ok(jobs.get, failed['id'])['actionHash']
    g.expect(409, None, jobs.set_state, failed['id'], 'running')
    g.expect(409, None, jobs.approve, failed['id'], failed_hash)
    check('T19(failed) → failed 유지', g.row(failed['id'])['state'] == 'failed')

    g.reset()
    done, token = g.approved(title='완료 부활')
    g.call_ok(jobs.run, done['id'], token)
    g.call_ok(jobs.set_state, done['id'], 'done')
    done_hash = g.call_ok(jobs.get, done['id'])['actionHash']
    check('T19(done) 준비 → done', g.row(done['id'])['state'] == 'done')
    g.expect(409, None, jobs.set_state, done['id'], 'running')
    g.expect(409, None, jobs.approve, done['id'], done_hash)
    check('T19(done) → done 유지', g.row(done['id'])['state'] == 'done')


def case_T20(g):
    """재시작 시 "처리 시작됨" 작업 복구 — failed + recovery, started_at 유지, 자동 재실행 없음."""
    job, token = g.approved(title='복구')
    g.call_ok(jobs.run, job['id'], token)
    g.update(job['id'], started_at=jobs.now_iso())
    started_at = g.row(job['id'])['started_at']
    count = g.call_ok(jobs.recover_orphans)
    row = g.row(job['id'])
    check('T20 → 복구 1건', count == 1, str(count))
    check('T20 → state=failed', row['state'] == 'failed', str(row['state']))
    check('T20 → error_code=recovery_unknown_result', row['error_code'] == jobs.RECOVERY_ERROR_CODE,
          str(row['error_code']))
    check('T20 → finished_at 기록', row['finished_at'] is not None)
    check('T20 → started_at 유지', row['started_at'] == started_at)
    check('T20 → 자동 재실행 없음(워커가 다시 집지 않음)', worker.claim(g.con) is None)


def case_T21(g):
    """재시작 시 "아직 집히지 않은" running 보존 — 복구 0건, state=running, 워커가 이어 집는다."""
    job, token = g.approved(title='보존')
    g.call_ok(jobs.run, job['id'], token)
    count = g.call_ok(jobs.recover_orphans)
    row = g.row(job['id'])
    check('T21 → 복구 0건', count == 0, str(count))
    check('T21 → state=running 유지', row['state'] == 'running', str(row['state']))
    check('T21 → started_at NULL 유지', row['started_at'] is None)
    check('T21 → 워커가 이어 집음', worker.claim(g.con) == job['id'], 'claim이 다른 행을 골랐습니다')


def case_T22(g):
    """워커 선택 조건 — 조건 문자열을 복사하지 않고 claim() 실행 결과로 확인한다.

    행 4개: ① 승인돼 실행됐고 아직 집히지 않음 ② 이미 집힘(started_at) ③ pending_approval
            ④ 승인 기록 없이 직접 running으로 만든 행(approved_at NULL)
    기대: ①만 집힌다. ④는 워커가 집기 전에 sweep이 failed로 내린다(그것도 관찰한다).
    """
    first, token = g.approved(title='집을 행')
    g.call_ok(jobs.run, first['id'], token)

    claimed, token2 = g.approved(title='이미 집힘')
    g.call_ok(jobs.run, claimed['id'], token2)
    g.update(claimed['id'], started_at=jobs.now_iso())

    waiting = g.new(title='승인 대기')

    orphan = g.new(title='승인 없는 running')
    g.update(orphan['id'], state='running')

    check('T22 준비 → 4행', g.count() == 4, str(g.count()))
    picked = worker.claim(g.con)
    check('T22 → ①(승인·미집)만 집음', picked == first['id'], 'picked=%r first=%r' % (picked, first['id']))
    check('T22 → ①에 started_at 표시', g.row(first['id'])['started_at'] is not None)
    check('T22 → ②는 그대로(중복 처리 없음)', g.row(claimed['id'])['started_at'] is not None
          and g.row(claimed['id'])['state'] == 'running')
    check('T22 → ③(pending_approval)은 집지 않음·상태 그대로',
          g.row(waiting['id'])['state'] == 'pending_approval' and g.row(waiting['id'])['started_at'] is None)
    orphan_row = g.row(orphan['id'])
    check('T22 → ④(승인 없는 running)는 failed로 정리',
          orphan_row['state'] == 'failed', str(orphan_row['state']))
    check('T22 → ④ 정리 사유 orphan_running_no_approval',
          orphan_row['error_code'] == jobs.ORPHAN_RUNNING_CODE, str(orphan_row['error_code']))
    check('T22 → 두 번째 claim은 없음(같은 행 두 번 처리 금지)', worker.claim(g.con) is None)


def case_T23(g):
    """같은 request_id, 다른 내용 — 409 request_conflict, 행 수 1 유지."""
    g.new(title='원래 내용', request_id='req-dup')
    g.expect(409, 'request_conflict', jobs.create, title='다른 내용', request_id='req-dup')
    check('T23 → 행 수 1', g.count() == 1, str(g.count()))
    check('T23 → 저장된 제목 불변',
          g.con.execute('SELECT title FROM jobs').fetchone()[0] == '원래 내용')


def case_T24(g):
    """같은 request_id 동일 내용 재전송 — duplicated, 행 수 1, 승인 상태 불변."""
    job, token = g.approved(title='멱등', request_id='req-same')
    approved_at = g.row(job['id'])['approved_at']
    again, created = g.call_ok(jobs.create, title='멱등', request_id='req-same')
    check('T24 → 새로 만들지 않음(created=False)', created is False)
    check('T24 → 같은 작업 반환', again['id'] == job['id'], '%r != %r' % (again['id'], job['id']))
    check('T24 → duplicated=True', again.get('duplicated') is True, repr(again.get('duplicated')))
    check('T24 → 행 수 1', g.count() == 1, str(g.count()))
    row = g.row(job['id'])
    check('T24 → 토큰 불변', row['approval_token'] == token)
    check('T24 → approved_at 불변', row['approved_at'] == approved_at)


def case_S01(g):
    """보강(표 밖) — 만료된 승인을 들고 running이 된 행의 워커 안전망: 모델 0회, approval_expired.

    T06은 /run 단계의 만료를 본다. 이 케이스는 그 검사를 지나 running이 된 행(옛 행·다른 기록 경로)을
    워커가 집었을 때를 본다. 문구가 아니라 code로 판정한다.
    """
    job, token = g.approved(title='만료 running')
    g.call_ok(jobs.run, job['id'], token)
    g.update(job['id'], approval_expires_at=PAST)
    fake = FakeChat()
    outcome = worker.process(job['id'], chat=fake)
    row = g.row(job['id'])
    check('S01 → 워커가 failed로 마감', outcome == 'failed' and row['state'] == 'failed',
          '%r %r' % (outcome, row['state']))
    check('S01 → code=approval_expired', row['error_code'] == jobs.APPROVAL_EXPIRED_ERROR_CODE,
          str(row['error_code']))
    check('S01 → 모델 호출 0회', fake.calls == 0, 'calls=%d' % fake.calls)


def case_S02(g):
    """보강(표 밖) — 진짜 동시 실행: 같은 토큰으로 /run 두 번 → 정확히 하나만 running을 연다.

    T05(순차 리플레이)와 다르다. 두 스레드가 같은 순간에 들어오면 판정과 UPDATE 사이가 겹치므로,
    토큰·상태·해시를 WHERE에 건 단일 UPDATE가 유일한 방어선이다. 파일 DB(임시)에서 실제로 겹친다.
    """
    job, token = g.approved(title='동시 실행')
    barrier = threading.Barrier(2)
    outcomes = []
    lock = threading.Lock()

    def worker_thread():
        con = app.connect()
        try:
            barrier.wait(timeout=5)
            try:
                opened = jobs.run(con, job['id'], token)
                con.commit()
                outcome = opened['state']
            except jobs.JobError as err:
                con.rollback()
                outcome = 'err:%s' % err.status
            except sqlite3.Error as err:
                con.rollback()
                outcome = 'db:%s' % err
        finally:
            con.close()
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=worker_thread) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    row = g.row(job['id'])
    check('S02 → 결과 2건', len(outcomes) == 2, repr(outcomes))
    check('S02 → 정확히 하나만 실행을 열었다', outcomes.count('running') == 1, repr(outcomes))
    check('S02 → 나머지는 409로 거 절됨', outcomes.count('err:409') == 1, repr(outcomes))
    check('S02 → 회차 1(이중 실행 없음)', int(row['attempt'] or 0) == 1, str(row['attempt']))
    check('S02 → state=running', row['state'] == 'running', str(row['state']))


def case_S03(g):
    """보강(표 밖) — 진짜 동시 승인: 같은 작업에 approve 두 번 → 토큰은 하나만 발급된다.

    T15는 순차 시뮬레이션(고정 과거값)이다. 여기서는 두 스레드가 장벽에서 동시에 출발해 실제로
    겹친다. 두 스레드는 제품 핸들러와 **같은 인자**를 넘긴다: `/api/jobs/{id}/approve`는 요청 도착
    시각을 request_started_at으로 넘기고(app.py `_handle_job_approve` → `arrived = jobs.now_iso()`),
    여기서도 같은 도착 시각(고정 과거값)을 준다 — "같은 순간에 시작된 같은 승인 클릭"을 밀리초
    해상도에 기대지 않고 표현한다(T15와 같은 방식).

    왜 예전에는 불안정했나(2026-12-05): 예전 S03은 request_started_at을 주지 않고 "결과에 token이
    하나"만 단언했다. 그런데 승인은 **순차 재승인도 정상**이다(T14 — 새 토큰이 옛 토큰을 무효화한다).
    그래서 한 스레드가 다른 스레드의 커밋 뒤에 행을 읽으면 그것은 경합이 아니라 정당한 재승인이 되어
    토큰이 둘 나온다. 통과 여부가 OS 스레드 스케줄링(두 SELECT가 둘 다 UPDATE보다 먼저인지)에 달렸다.

    이제 모든 인터리빙에서 같은 결론이다. 한쪽만 토큰을 받고 다른 쪽은 409 approval_race다. 갈래는 둘:
      (a) 둘 다 같은 토큰(NULL)을 읽고 겹쳤다 → UPDATE CAS rowcount 0 → 409 approval_race
      (b) 한쪽이 끝난 뒤 다른 쪽이 읽었다 → approved_at > 도착 시각 → 409 approval_race
    그래서 "토큰은 하나"는 특정 타이밍의 운이 아니라 두 갈래 모두의 계약이다.
    """
    job = g.new(title='동시 승인 실제')
    current = g.call_ok(jobs.get, job['id'])
    barrier = threading.Barrier(2)
    results = []
    lock = threading.Lock()

    def approve_thread():
        con = app.connect()
        try:
            barrier.wait(timeout=5)
            try:
                _, token, _ = jobs.approve(con, job['id'], current['actionHash'],
                                           request_started_at=PAST)
                con.commit()
                outcome = ('token', token)
            except jobs.JobError as err:
                con.rollback()
                outcome = ('err', err.status, err.code)
            except sqlite3.Error as err:
                con.rollback()
                outcome = ('db', str(err))
        finally:
            con.close()
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=approve_thread) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    winners = [r for r in results if r[0] == 'token']
    losers = [r for r in results if r[0] == 'err']
    check('S03 → 결과 2건', len(results) == 2, repr(results))
    check('S03 → 토큰은 하나만 발급', len(winners) == 1, repr(results))
    check('S03 → 나머지는 409 approval_race',
          len(losers) == 1 and losers[0][1] == 409 and losers[0][2] == 'approval_race', repr(results))
    check('S03 → 행에 남은 토큰은 발급된 그 토큰',
          bool(winners) and g.row(job['id'])['approval_token'] == winners[0][1],
          'db=%r winners=%r' % (g.row(job['id'])['approval_token'], [w[1] for w in winners]))
    check('S03 → 아직 실행 전(pending_approval·attempt 0)',
          g.row(job['id'])['state'] == 'pending_approval' and int(g.row(job['id'])['attempt'] or 0) == 0,
          '%r %r' % (g.row(job['id'])['state'], g.row(job['id'])['attempt']))


def case_S04(g):
    """보강(표 밖, 2026-12-05 회귀) — 비ASCII 승인 입력은 예외가 아니라 정해진 상태로 끝난다.

    확정 결함이었다: `hmac.compare_digest`가 비ASCII str에 TypeError를 내고 핸들러가 잡지 않아
    **응답 없이 연결이 끊겼다**(RemoteDisconnected). 게이트 자체는 유지되고 있었다(실행 안 됨·토큰 보존).
    고친 뒤의 계약: 토큰 불일치는 403, 해시 불일치는 409 action_mismatch — 그리고 그 뒤에도 게이트 유지.
    ASCII 케이스의 결과가 바뀌지 않았는지는 T02·T03·T12가 그대로 지킨다.
    """
    job, token = g.approved(title='비ASCII')
    before = g.snapshot(job['id'])

    # ① 비ASCII 토큰 → 403 (TypeError가 아니라 정해진 상태)
    g.expect(403, None, jobs.run, job['id'], '틀림')
    g.assert_untouched('S04(비ASCII 토큰)', before, job['id'])
    g.assert_not_executed('S04(비ASCII 토큰)', job['id'])
    check('S04(비ASCII 토큰) → 토큰 보존', g.row(job['id'])['approval_token'] == token)

    # ② 정답 토큰에 비ASCII 한 글자를 붙인 경우 → 403
    g.expect(403, None, jobs.run, job['id'], token + '가')
    g.assert_untouched('S04(토큰+비ASCII)', before, job['id'])

    # ③ /run의 expectedActionHash가 비ASCII → 기존 형식 검사 그대로 400 invalid_action_hash
    err = g.call_err(jobs.run, job['id'], token, '가' * 64)
    check('S04(비ASCII 해시 /run) → 400 invalid_action_hash',
          err.status == 400 and err.code == 'invalid_action_hash', '%s %r' % (err.status, err.code))
    check('S04(비ASCII 해시 /run) → 아직 실행 전',
          g.row(job['id'])['state'] == 'pending_approval'
          and g.row(job['id'])['approval_token'] == token)

    # ④ /approve의 expectedActionHash가 비ASCII → 409 action_mismatch, 승인 흔적 없음
    pending = g.new(title='비ASCII 승인')
    before2 = g.snapshot(pending['id'])
    g.expect(409, 'action_mismatch', jobs.approve, pending['id'], '가' * 64)
    g.assert_untouched('S04(비ASCII 해시 /approve)', before2, pending['id'])

    # ⑤ 그래도 정상 입력은 그대로 동작한다 — 비ASCII 거부가 승인 자체를 막지 않았다.
    current = g.call_ok(jobs.get, pending['id'])
    _, fresh_token, _ = g.call_ok(jobs.approve, pending['id'], current['actionHash'])
    check('S04 → 그 뒤 ASCII 승인은 정상(토큰 발급)', bool(fresh_token) and fresh_token != token)
    result = g.call_ok(jobs.run, pending['id'], fresh_token)
    check('S04 → 그 토큰으로 실행 200(running)', result['state'] == 'running', str(result['state']))


def case_s05_fail_closed_comparison(g=None):
    """S05 — 비밀값 비교 헬퍼는 이상 입력에서 fail-closed여야 한다(Claude 검수 2026-12-05)."""
    import jobs as jobs_mod
    cases = [
        (None, None, False, 'None끼리 같다고 하지 않는다'),
        ('', '', False, "빈 문자열끼리 같다고 하지 않는다"),
        (None, '', False, 'None과 빈 문자열이 같지 않다'),
        (5, 5, False, 'int는 bytes로 변환되어 같아지지 않는다'),
        ([65], [65], False, 'list는 bytes로 변환되지 않는다'),
        ('abc', 'abc', True, 'ASCII str은 그대로 같다'),
        ('abc', 'abd', False, 'ASCII str 불일치'),
        (b'abc', b'abc', True, 'bytes 동일'),
        (b'abc', 'abc', True, 'bytes와 ASCII str은 같은 바이트'),
        ('\ud800', '\ud800', True, 'lone surrogate도 예외 없이 비교된다'),
        ('\ud800', '\ud801', False, 'lone surrogate 불일치'),
    ]
    for left, right, expected, label in cases:
        got = jobs_mod._secrets_equal(left, right)
        check(f'S05 → {label}', got is expected, f'기대 {expected}, 실제 {got}')


CASES = [
    case_T01, case_T02, case_T03, case_T04, case_T05, case_T06, case_T07, case_T08,
    case_T09, case_T10, case_T11, case_T12, case_T13, case_T14, case_T15, case_T16,
    case_T17, case_T18, case_T19, case_T20, case_T21, case_T22, case_T23, case_T24,
    case_S01, case_S02, case_S03, case_S04, case_s05_fail_closed_comparison,
]


def main():
    global cases
    db = str(app.DB_PATH)
    print('승인 게이트 적대적 케이스')
    print('  db  : %s' % db)
    if not db.startswith(TMP):
        print('  FAIL 임시 DB가 아닙니다 — 실사용 DB를 건드릴 수 있어 중단합니다: %s' % db)
        return 2
    app.init_db()
    g = Gate()
    try:
        for fn in CASES:
            g.reset()
            cases += 1
            print(' [%s] %s' % (fn.__name__.replace('case_', ''), (fn.__doc__ or '').strip().split('\n')[0]))
            try:
                fn(g)
            except AssertionError as err:
                check('%s 예외 없이 끝남' % fn.__name__, False, str(err))
            except Exception as err:  # noqa: BLE001 — 한 케이스의 예외로 나머지를 잃지 않는다
                check('%s 예외 없이 끝남' % fn.__name__, False, '%s: %s' % (type(err).__name__, err))
    finally:
        g.con.close()
    print()
    if defects:
        print('발견한 결함 후보 %d건(게이트는 유지 — 실패 방식/부수효과가 계약과 다름):' % len(defects))
        for line in defects:
            print('  - %s' % line)
        print()
    if failures:
        print('실패 %d개 / 확인 %d개 (케이스 %d개)' % (len(failures), checks, cases))
        for name in failures:
            print('  - %s' % name)
        return 1
    print('전부 통과 (케이스 %d개, 확인 %d개, 결함 후보 %d건)' % (cases, checks, len(defects)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
