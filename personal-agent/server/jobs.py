"""작업 큐(jobs) — SQLite 테이블 하나.

서버가 재시작돼도 남는다(파일 DB). 상태는 정해진 전이만 허용한다.

  queued → running | failed
  running → done | failed
  done, failed → 없음(끝난 상태)

같은 request_id로 다시 만들면 새 행을 만들지 않고 기존 작업을 돌려준다(멱등).
DB 연결은 호출자가 넘긴다(app.py의 connect()). 화면은 닷 담당이 이 API를 읽도록 바꾼다.
"""

import json
import sqlite3
from datetime import datetime, timezone

STATES = ('queued', 'pending_approval', 'running', 'done', 'failed')
TRANSITIONS = {
    'queued': ('running', 'failed'),
    'pending_approval': (),  # /state cannot authorize action execution.
    'running': ('done', 'failed'),
    'done': (),
    'failed': (),
}
MAX_TITLE = 200
MAX_REQUEST_ID = 200
LIST_DEFAULT = 50


class JobError(Exception):
    """API로 그대로 돌려줄 오류(status + 한국어 메시지)."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _now():
    # 초 단위로는 전이가 같은 초에 일어나면 updated_at이 안 보이므로 밀리초까지 쓴다.
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def valid_state(state):
    return state in STATES


def _decode_payload(raw):
    try:
        return json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return raw or ''


def _row(row):
    result = {
        'id': row['id'],
        'requestId': row['request_id'],
        'conversationId': row['conversation_id'],
        'title': row['title'],
        'state': 'pending_approval' if row['state'] == 'queued' and row['action_hash'] else row['state'],
        'payload': _decode_payload(row['payload']),
        'error': row['error'],
        'created_at': row['created_at'],
        'updated_at': row['updated_at'],
    }
    if result['state'] == 'pending_approval':
        result['summary'] = row['summary']
        result['actionHash'] = row['action_hash']
    return result


_COLUMNS = ('id, request_id, conversation_id, title, state, payload, error, created_at, updated_at, '
            '(SELECT summary FROM job_actions WHERE job_id=jobs.id) AS summary, '
            '(SELECT action_hash FROM job_actions WHERE job_id=jobs.id) AS action_hash')


def get(con, job_id):
    try:
        job_id = int(job_id)
    except (TypeError, ValueError):
        raise JobError('작업 id가 올바르지 않아요.', status=400)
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


def create(con, title=None, payload=None, request_id=None, conversation_id=None, message=None):
    """작업 1건 등록(queued).

    - title이 없으면 message 앞부분을 제목으로 쓴다. 둘 다 없으면 400.
    - request_id가 이미 있으면 새로 만들지 않고 그 작업을 돌려준다(created=False).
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

    if request_id:
        existing = get_by_request(con, request_id)
        if existing:
            if (existing['conversationId'] != (conversation_id or None) or
                    existing['title'] != title_text or existing['payload'] != body):
                raise JobError('같은 requestId의 내용이 다릅니다.', status=409)
            existing['duplicated'] = True
            return existing, False

    now = _now()
    try:
        cur = con.execute(
            'INSERT INTO jobs (request_id, conversation_id, title, state, payload, created_at, updated_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?)',
            (request_id, (conversation_id or None), title_text, 'queued',
             json.dumps(body, ensure_ascii=False), now, now),
        )
    except sqlite3.IntegrityError:
        # 같은 request_id가 동시에 들어온 경우 — 먼저 들어간 것을 돌려준다.
        existing = get_by_request(con, request_id) if request_id else None
        if existing:
            if (existing['conversationId'] != (conversation_id or None) or
                    existing['title'] != title_text or existing['payload'] != body):
                raise JobError('같은 requestId의 내용이 다릅니다.', status=409)
            existing['duplicated'] = True
            return existing, False
        raise
    job = get(con, cur.lastrowid)
    job['duplicated'] = False
    return job, True


def list_jobs(con, state=None, limit=LIST_DEFAULT, conversation_id=None):
    limit = max(1, min(int(limit), 200))
    sql = 'SELECT %s FROM jobs' % _COLUMNS
    where = []
    args = []
    if state:
        if not valid_state(state):
            raise JobError('state는 %s 중 하나여야 해요.' % '|'.join(STATES), status=400)
        if state == 'pending_approval':
            where.append("state = 'queued' AND EXISTS (SELECT 1 FROM job_actions WHERE job_id=jobs.id)")
        elif state == 'queued':
            where.append("state = 'queued' AND NOT EXISTS (SELECT 1 FROM job_actions WHERE job_id=jobs.id)")
        else:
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


def set_state(con, job_id, state, error=None):
    """상태 전이. 허용되지 않는 전이는 409."""
    if not valid_state(state):
        raise JobError('state는 %s 중 하나여야 해요.' % '|'.join(STATES), status=400)
    current = get(con, job_id)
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
        'UPDATE jobs SET state = ?, error = ?, updated_at = ? WHERE id = ? AND state = ?',
        (state, error_text, _now(), current['id'], current['state']),
    )
    if cur.rowcount != 1:
        raise JobError('작업 상태가 그 사이에 바뀌었어요. 다시 조회해 주세요.', status=409)
    return get(con, current['id'])
