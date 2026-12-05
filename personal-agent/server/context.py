"""대화 1회에 모델로 보낼 context를 만드는 유일한 지점(build_context).

조립 순서: persona + 최근 대화(클라이언트 history 또는 DB) + 승인된 기억

제공자(ollama/gemini/groq/openrouter)는 이 결과를 그대로 받아 자기 형식으로 옮기기만 한다.
여기서 조립이 한 번만 일어나므로 모델을 바꿔도 프롬프트가 달라지지 않는다.
"""

import json

import memory
import providers

DEFAULT_PERSONA = 'default'
MAX_HISTORY = 20


def load_persona(con, persona_id=None):
    """persona 행(profile id, version, policy). 없으면 기본값."""
    row = None
    if con is not None:
        try:
            row = con.execute(
                'SELECT id, version, policy, body FROM persona WHERE id = ?',
                (persona_id or DEFAULT_PERSONA,),
            ).fetchone()
            if row is None:
                row = con.execute(
                    'SELECT id, version, policy, body FROM persona ORDER BY created_at LIMIT 1'
                ).fetchone()
        except Exception:
            row = None
    if row is None:
        return {'id': persona_id or DEFAULT_PERSONA, 'version': 1, 'policy': {}, 'body': ''}
    try:
        policy = json.loads(row['policy'] or '{}')
    except (TypeError, ValueError):
        policy = {}
    try:
        body = row['body'] or ''
    except (KeyError, IndexError):
        body = ''
    return {
        'id': row['id'],
        'version': int(row['version']),
        'policy': policy if isinstance(policy, dict) else {},
        'body': body,
    }


def recent_messages(con, conversation_id, limit=MAX_HISTORY):
    """DB에 저장된 그 대화의 최근 메시지(다른 대화는 섞지 않는다)."""
    if not conversation_id or con is None:
        return []
    try:
        rows = con.execute(
            'SELECT role, content FROM messages '
            "WHERE conversation_id = ? AND role IN ('user', 'assistant') "
            'ORDER BY id DESC LIMIT ?',
            (conversation_id, max(1, min(int(limit), 50))),
        ).fetchall()
    except Exception:
        return []
    return [{'role': r['role'], 'content': r['content']} for r in reversed(rows)]


def normalize_history(history, limit=MAX_HISTORY, max_chars=4000):
    out = []
    for item in (history or [])[-limit:]:
        if not isinstance(item, dict):
            continue
        role = item.get('role')
        content = item.get('content')
        if role in ('user', 'assistant') and isinstance(content, str) and content.strip():
            out.append({'role': role, 'content': content.strip()[:max_chars]})
    return out


def system_text(persona, memory_bodies):
    """기본 성격 + 사용자가 정한 인격 + persona 정책 한 줄(있으면) + 승인된 기억 블록."""
    text = providers.SYSTEM_PROMPT
    body = (persona or {}).get('body') or ''
    if isinstance(body, str) and body.strip():
        text += '\n[인격] ' + body.strip()[:800]
    policy = (persona or {}).get('policy') or {}
    note = policy.get('system_note')
    if isinstance(note, str) and note.strip():
        text += '\n' + note.strip()[:500]
    return text + memory.prompt_block(memory_bodies)


def build_context(con, message, conversation_id='', history=None, request_memories=None,
                  persona_id=None):
    """모델에 보낼 context.

    반환: {'conversationId', 'persona', 'memories', 'messages', 'system'}
      - messages: [{'role','content'}] — history(또는 DB 최근 대화) + 이번 사용자 메시지
      - memories: 승인된 기억만 [{'id','body','source','consent'}]
    """
    persona = load_persona(con, persona_id)
    approved = memory.collect_items(con, request_memories)

    if isinstance(history, list):
        # 클라이언트가 이력을 직접 보냈다면 그게 그 대화의 이력이다(빈 배열이면 이력 없음).
        past = normalize_history(history)
    else:
        past = recent_messages(con, conversation_id)

    messages = past + [{'role': 'user', 'content': message}]
    return {
        'conversationId': conversation_id,
        'persona': {'id': persona['id'], 'version': persona['version']},
        'memories': approved,
        'messages': messages,
        'system': system_text(persona, [item['body'] for item in approved]),
    }
