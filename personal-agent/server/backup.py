"""내보내기/백업 — 대화·메시지·기억·페르소나·작업·첨부 메타를 JSON 하나로.

왜 서버가 만드나: 서버 DB가 원본이다(README). 앱 캐시(localStorage)만 백업하면 원본을 놓친다.

내보내지 않는 것(**민감정보**)
  - 승인 토큰(`jobs.approval_token`)·승인 만료 시각: 실행 자격이다. 백업 파일이 새면 남이 실행을 열 수 있다.
  - 실행 증거(`jobs.evidence`): 내부 관측용이고 원문·해시가 섞인다.
  - API 키·환경변수·HMAC 키: 서버 프로세스 밖으로 나가는 계약이 없다(이 파일에 넣지 않는다).
  - 첨부 파일 본문: 메타데이터(이름·크기·글자 수)만 넣는다. 원본은 `data/attachments/`에 있다.

작업(jobs)은 `jobs._row`와 같은 공개 모양을 쓰되, 여기서 한 번 더 걸러 승인 토큰·증거가 없는
필드만 담는다(내보내기 쪽에서 실수로 토큰을 싣지 않게 하는 두 번째 겹).
"""

import json
from datetime import datetime, timezone

import attachments
import memory

EXPORT_FORMAT = 'haru-export'
EXPORT_VERSION = 1

# jobs에서 내보내도 되는 컬럼만. approval_token·evidence는 **일부러 없다**.
JOB_COLUMNS = ('id, request_id, conversation_id, title, state, payload, error, error_code, '
               'approved_at, approval_expires_at, approval_consumed_at, attempt, '
               'invalidated_reason, invalidated_at, result, started_at, finished_at, '
               'cancel_requested_at, created_at, updated_at')


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _job(row):
    """작업 1건의 공개 모양. 토큰·증거 키가 들어가지 않는 것을 이름으로 확인한다."""
    try:
        payload = json.loads(row['payload'] or '{}')
    except (TypeError, ValueError):
        payload = {}
    return {
        'id': row['id'],
        'requestId': row['request_id'],
        'conversationId': row['conversation_id'],
        'title': row['title'],
        'state': row['state'],
        'payload': payload,
        'error': row['error'],
        'errorCode': row['error_code'],
        'approved': bool(row['approved_at']),
        'approvedAt': row['approved_at'],
        'approvalExpiresAt': row['approval_expires_at'],
        'approvalConsumedAt': row['approval_consumed_at'],
        'attempt': row['attempt'],
        'invalidatedReason': row['invalidated_reason'],
        'invalidatedAt': row['invalidated_at'],
        'result': row['result'],
        'startedAt': row['started_at'],
        'finishedAt': row['finished_at'],
        'cancelRequestedAt': row['cancel_requested_at'],
        'createdAt': row['created_at'],
        'updatedAt': row['updated_at'],
    }


def build(con, owner, version=''):
    """내보낼 JSON 한 덩어리. owner는 지금 인증 주체(대화방·첨부 소유권 규칙 그대로)."""
    owner = owner or attachments.LOCAL_OWNER
    owned = "COALESCE(owner, '') IN ('', ?, ?)"
    owned_args = (attachments.LOCAL_OWNER, owner)

    conversation_rows = con.execute(
        'SELECT id, persona_id, title, created_at, updated_at FROM conversations '
        'WHERE ' + owned + ' ORDER BY created_at, id', owned_args
    ).fetchall()
    conversations = [dict(row) for row in conversation_rows]
    ids = [row['id'] for row in conversation_rows]

    messages = []
    if ids:
        placeholders = ','.join('?' for _ in ids)
        rows = con.execute(
            'SELECT id, conversation_id, role, content, provider, model, created_at FROM messages '
            'WHERE conversation_id IN (%s) ORDER BY id' % placeholders, ids
        ).fetchall()
        messages = [dict(row) for row in rows]

    persona = con.execute(
        'SELECT id, version, policy, body, theme, created_at, updated_at FROM persona '
        'ORDER BY created_at LIMIT 1'
    ).fetchone()
    persona_out = None
    if persona is not None:
        try:
            policy = json.loads(persona['policy'] or '{}')
        except (TypeError, ValueError):
            policy = {}
        persona_out = {'id': persona['id'], 'version': persona['version'], 'body': persona['body'] or '',
                       'policy': policy if isinstance(policy, dict) else {},
                       'theme': persona['theme'] or 'system',
                       'createdAt': persona['created_at'], 'updatedAt': persona['updated_at']}

    memories = memory.list_recent(con, limit=200)
    jobs = [_job(row) for row in con.execute(
        'SELECT %s FROM jobs ORDER BY id' % JOB_COLUMNS).fetchall()]

    attachment_rows = con.execute(
        'SELECT %s FROM attachments WHERE COALESCE(owner, \'\') IN (\'\', ?, ?) '
        'ORDER BY created_at, id' % attachments._ROW_COLUMNS,
        owned_args,
    ).fetchall()
    attachment_items = [attachments._row_to_meta(row, include_text=False) for row in attachment_rows]

    return {
        'ok': True,
        'format': EXPORT_FORMAT,
        'formatVersion': EXPORT_VERSION,
        'exportedAt': _now(),
        'app': {'name': 'haru', 'version': version},
        'persona': persona_out,
        'conversations': conversations,
        'messages': messages,
        'memories': memories,
        'jobs': jobs,
        'attachments': attachment_items,
        'counts': {
            'conversations': len(conversations),
            'messages': len(messages),
            'memories': len(memories),
            'jobs': len(jobs),
            'attachments': len(attachment_items),
        },
        'notes': [
            '승인 토큰·실행 증거·API 키는 내보내지 않습니다.',
            '첨부 파일은 메타데이터만 들어갑니다(원본은 서버 data/attachments/에 있습니다).',
            '다른 사용자(다른 토큰)의 대화방·첨부는 들어가지 않습니다.',
        ],
    }
