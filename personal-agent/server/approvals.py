"""Single-use approval for guarded *local* schedule actions.

The future worker may call stage_action after collecting its own TrustedContext.
There is intentionally no HTTP endpoint for staging a model proposal, and no
external sender, browser automation, or arbitrary shell handler here.
"""
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import sys
import time

# server/app.py runs as a script; import the shared guard from the repo root.
PARENT = str(Path(__file__).resolve().parent.parent)
if PARENT not in sys.path:
    sys.path.insert(0, PARENT)
from guard.guarded_dispatch import GuardError, parse_and_guard, route  # noqa: E402

import jobs

APPROVAL_SECONDS = 300
LOCAL_ACTIONS = {'schedule_create', 'schedule_cancel'}


def _hash(data):
    return hashlib.sha256(data.encode('utf-8')).hexdigest()


def _canonical(job_id, intent, slots):
    return json.dumps({'jobId': job_id, 'intent': intent, 'slots': slots},
                      ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _action_details(action, job_id):
    try:
        payload = json.loads(action['action_json'])
        intent, slots = payload['intent'], payload['slots']
        expected = {'schedule_create': {'title', 'datetime'}, 'schedule_cancel': {'target'}}
        if (payload['jobId'] != job_id or intent not in expected or type(slots) is not dict
                or set(slots) != expected[intent] or any(type(v) is not str for v in slots.values())
                or not hmac.compare_digest(_hash(_canonical(job_id, intent, slots)), action['action_hash'])):
            raise ValueError
    except (ValueError, KeyError, TypeError) as exc:
        raise jobs.JobError('저장된 일정 내용을 확인할 수 없습니다.', status=409) from exc
    return intent, slots


def preview(con, job_id):
    row = con.execute(
        "SELECT a.*, j.conversation_id FROM job_actions a JOIN jobs j ON j.id=a.job_id "
        "WHERE j.id=? AND j.state='queued'", (job_id,)
    ).fetchone()
    if row is None:
        raise jobs.JobError('승인 대기 중인 내부 일정이 없습니다.', status=409)
    intent, slots = _action_details(row, job_id)
    return {'jobId': job_id, 'conversationId': row['conversation_id'], 'scope': 'haru_local_only',
            'intent': intent, 'schedule': slots, 'actionHash': row['action_hash']}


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
                'VALUES (?, ?, ?, ?, ?, NULL) ON CONFLICT(job_id) DO UPDATE SET '
                'action_hash=excluded.action_hash, actor_hash=excluded.actor_hash, '
                'token_hash=excluded.token_hash, expires_at=excluded.expires_at, consumed_at=NULL',
                (job['id'], job['actionHash'], _hash(actor), _hash(token), at + APPROVAL_SECONDS))
    return {'actionHash': job['actionHash'], 'approvalToken': token, 'expiresAt': at + APPROVAL_SECONDS}


def run_local(con, job_id, token, actor, now=None):
    """Atomic single execution of the two local SQLite schedule actions."""
    if not actor or type(token) is not str or not 10 <= len(token) <= 2048:
        raise jobs.JobError('승인 토큰이 올바르지 않습니다.', status=403)
    at = int(time.time() if now is None else now)
    con.execute('BEGIN IMMEDIATE')
    job = jobs.get(con, job_id)
    if job['state'] != 'pending_approval':
        raise jobs.JobError('승인 대기 작업이 아닙니다.', status=409)
    approval = con.execute('SELECT * FROM job_approvals WHERE job_id=?', (job['id'],)).fetchone()
    action = con.execute('SELECT * FROM job_actions WHERE job_id=?', (job['id'],)).fetchone()
    if (not approval or not action or approval['consumed_at'] is not None or
            approval['expires_at'] <= at or not hmac.compare_digest(approval['token_hash'], _hash(token)) or
            not hmac.compare_digest(approval['actor_hash'], _hash(actor)) or
            not hmac.compare_digest(approval['action_hash'], action['action_hash']) or
            not hmac.compare_digest(job['actionHash'], action['action_hash'])):
        raise jobs.JobError('승인이 만료되었거나 내용이 다릅니다.', status=403)
    intent, args = _action_details(action, job['id'])
    if intent == 'schedule_create':
        con.execute('INSERT INTO local_schedules (title, starts_at) VALUES (?, ?)',
                    (args['title'], args['datetime']))
    else:
        matches = con.execute('SELECT id FROM local_schedules WHERE title=? AND active=1 LIMIT 2',
                              (args['target'],)).fetchall()
        if len(matches) != 1:
            raise jobs.JobError('취소 대상이 없거나 하나로 특정되지 않습니다.', status=409)
        con.execute('UPDATE local_schedules SET active=0 WHERE id=? AND active=1', (matches[0]['id'],))
    con.execute('UPDATE job_approvals SET consumed_at=? WHERE job_id=? AND consumed_at IS NULL', (at, job['id']))
    changed = con.execute("UPDATE jobs SET state='done', updated_at=? WHERE id=? AND state='queued'",
                          (jobs._now(), job['id']))
    if changed.rowcount != 1:
        raise jobs.JobError('작업 상태가 변경됐습니다.', status=409)
    return jobs.get(con, job['id'])
