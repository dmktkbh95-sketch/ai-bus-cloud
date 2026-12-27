"""Bound Telegram inline buttons for review handoffs, not approvals or execution.

No HTTP, Bot API, Telegram token, credential discovery, or production DB path.
A trusted transport must verify Telegram ingress and owner binding BEFORE calling.
The canonical HARU authenticated preview/approve/run rules remain mandatory.
"""
import hashlib
import hmac
import re
import secrets
import sqlite3
from dataclasses import dataclass

import jobs

OWNER = re.compile(r'token_[0-9a-f]{16}\Z')
ACTION_HASH = re.compile(r'[0-9a-f]{64}\Z')
CALLBACK = re.compile(r'ha1:([0-9a-f]{32})\Z')
MAX_ID = 2**52 - 1
MAX_JOB = 2**63 - 1
MAX_TTL = 1800
CHOICES = (
    ('approve', '승인 검토', 'approval_review_required'),
    ('edit', '수정 요청', 'edit_requested'),
    ('resume', '재개 검토', 'resume_review_required'),
    ('review', '검토 요청', 'review_requested'),
    ('dismiss', '닫기', 'dismissed'),
)
STATUSES = {action: status for action, _, status in CHOICES}
FORWARD_OR_BUSINESS = frozenset(('forward_origin', 'forward_date', 'forward_from',
    'forward_sender_name', 'forward_from_chat', 'forward_from_message_id', 'forward_signature',
    'is_automatic_forward', 'via_bot', 'sender_chat', 'sender_business_bot', 'business_connection_id',
    'is_topic_message', 'message_thread_id'))


@dataclass(frozen=True)
class OwnerBinding:
    haru_owner: str
    telegram_user_id: int
    telegram_bot_id: int


def _positive(value, maximum=MAX_ID):
    return type(value) is int and 0 < value <= maximum


def _valid_binding(value):
    return (type(value) is OwnerBinding and type(value.haru_owner) is str and
            bool(OWNER.fullmatch(value.haru_owner)) and _positive(value.telegram_user_id) and
            _positive(value.telegram_bot_id) and value.telegram_bot_id != value.telegram_user_id)


def _valid_hash(value):
    return type(value) is str and bool(ACTION_HASH.fullmatch(value))


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _response(status, **fields):
    return {'status': status, 'approval_granted': False, 'execution_authorized': False,
            'requires_authenticated_haru_review': True, **fields}


def initialize(con):
    """Explicit schema setup for an isolated caller-owned database; no path opened here."""
    if con.in_transaction:
        raise ValueError('ambient_transaction')
    con.executescript('''
        CREATE TABLE IF NOT EXISTS telegram_review_bundles (
            bundle_id TEXT PRIMARY KEY,
            haru_owner TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            bot_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL,
            message_date INTEGER NOT NULL,
            preview_hash TEXT NOT NULL,
            job_id INTEGER NOT NULL,
            action_hash TEXT NOT NULL,
            issued_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            consumed_at INTEGER,
            decision TEXT,
            UNIQUE(bot_id,user_id,message_id)
        );
        CREATE TABLE IF NOT EXISTS telegram_review_choices (
            token_hash TEXT PRIMARY KEY,
            bundle_id TEXT NOT NULL REFERENCES telegram_review_bundles(bundle_id),
            action TEXT NOT NULL,
            UNIQUE(bundle_id, action)
        );
    ''')


def _strict_job(con, binding, job_id):
    """Reuse canonical jobs.get hash. Never adopt absent/local/mismatched owners."""
    owner = con.execute('SELECT c.owner FROM jobs j JOIN conversations c ON c.id=j.conversation_id WHERE j.id=?',
                        (job_id,)).fetchone()
    if owner is None or owner[0] != binding.haru_owner:
        return None
    try:
        result = jobs.get(con, job_id)
    except jobs.JobError:
        return None
    if (type(result) is not dict or result.get('id') != job_id or
            result.get('state') != 'pending_approval' or not _valid_hash(result.get('actionHash'))):
        return None
    return result


def prepare_preview(con, *, binding, job_id, expected_action_hash):
    """Safe metadata only. Show actual action in authenticated HARU, never Telegram payload."""
    if not _valid_binding(binding) or not _positive(job_id, MAX_JOB) or not _valid_hash(expected_action_hash):
        raise ValueError('invalid_binding_or_job')
    job = _strict_job(con, binding, job_id)
    if job is None or not hmac.compare_digest(job['actionHash'], expected_action_hash):
        raise ValueError('review_unavailable_or_stale')
    text = (f'HARU 작업 #{job_id} · 검토 대기\n작업 해시: {expected_action_hash}\n'
            '버튼은 검토 요청만 기록합니다. 원문 확인, 실제 승인 및 실행은 인증된 HARU 앱에서만 진행하세요.')
    return _response('preview_required', job_id=job_id, action_hash=expected_action_hash, text=text)


def _direct_message(message, binding, now):
    if type(message) is not dict or FORWARD_OR_BUSINESS.intersection(message):
        return False
    sender, chat = message.get('from'), message.get('chat')
    return (_positive(message.get('message_id')) and _positive(message.get('date'), MAX_JOB)
            and message['date'] <= now and type(sender) is dict and type(chat) is dict
            and _positive(sender.get('id')) and sender['id'] == binding.telegram_bot_id
            and sender.get('is_bot') is True and chat.get('type') == 'private'
            and _positive(chat.get('id')) and chat['id'] == binding.telegram_user_id
            and type(message.get('text')) is str and len(message['text']) <= 1024)


def issue_buttons(con, *, binding, sent_message, job_id, expected_action_hash, now, ttl_seconds=300):
    """Call only after a verified private Bot API send returns the preview message ID.

    Bind that exact message; attaching markup is a separate, authorized transport step.
    Each action gets an opaque token; a bundle may be consumed once, across processes.
    """
    if (not _valid_binding(binding) or not _positive(now, MAX_JOB - MAX_TTL) or
            type(ttl_seconds) is not int or not 1 <= ttl_seconds <= MAX_TTL or
            not _direct_message(sent_message, binding, now) or now - sent_message['date'] > ttl_seconds
            or con.in_transaction):
        raise ValueError('invalid_preview_binding')
    try:
        con.execute('BEGIN IMMEDIATE')
        preview = prepare_preview(con, binding=binding, job_id=job_id, expected_action_hash=expected_action_hash)
        if sent_message['text'] != preview['text']:
            raise ValueError('preview_text_mismatch')
        bundle = secrets.token_hex(16)
        con.execute('''INSERT INTO telegram_review_bundles
            (bundle_id,haru_owner,user_id,bot_id,message_id,message_date,preview_hash,job_id,action_hash,issued_at,expires_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
            (bundle,binding.haru_owner,binding.telegram_user_id,binding.telegram_bot_id,
             sent_message['message_id'],sent_message['date'],_digest(preview['text']),job_id,
             expected_action_hash,now,now+ttl_seconds))
        buttons=[]
        for action,label,_ in CHOICES:
            token=secrets.token_hex(16)
            con.execute('INSERT INTO telegram_review_choices VALUES (?,?,?)', (_digest(token),bundle,action))
            buttons.append({'text':label,'callback_data':'ha1:'+token})
        con.commit()
    except sqlite3.IntegrityError as exc:
        con.rollback()
        raise ValueError('preview_message_already_bound') from exc
    except BaseException:
        con.rollback()
        raise
    return _response('review_buttons_issued', job_id=job_id, action_hash=expected_action_hash,
                     expires_at=now+ttl_seconds, inline_keyboard=[buttons[:2],buttons[2:4],buttons[4:]])


def handle_update(con, update, *, binding, now, verified_ingress=False):
    """Accept only a trusted Telegram transport's direct, owner-bound callback.

    `verified_ingress` is a trusted server-side assertion, never an update field.
    This module intentionally does not authenticate a webhook; the adapter must
    authenticate the transport before invoking this function. Reconfirm the current
    owner mapping on each invocation. No approvalToken or execution is generated.
    """
    reject = _response('rejected')
    if (verified_ingress is not True or not _valid_binding(binding) or not _positive(now, MAX_JOB)
            or type(update) is not dict or not _positive(update.get('update_id'),MAX_JOB)
            or con.in_transaction):
        return reject
    query = update.get('callback_query')
    if type(query) is not dict or 'inline_message_id' in query:
        return reject
    actor, message, data = query.get('from'), query.get('message'), query.get('data')
    if (type(query.get('id')) is not str or not 0 < len(query['id']) <= 128 or
            type(actor) is not dict or actor.get('is_bot') is not False
            or not _positive(actor.get('id')) or actor['id'] != binding.telegram_user_id
            or not _direct_message(message,binding,now) or type(data) is not str):
        return reject
    match=CALLBACK.fullmatch(data)
    if match is None:
        return reject
    try:
        con.execute('BEGIN IMMEDIATE')
        row=con.execute('''SELECT b.bundle_id,b.haru_owner,b.user_id,b.bot_id,b.message_id,b.message_date,
            b.preview_hash,b.job_id,b.action_hash,b.issued_at,b.expires_at,b.consumed_at,c.action
            FROM telegram_review_choices c JOIN telegram_review_bundles b ON b.bundle_id=c.bundle_id
            WHERE c.token_hash=?''',(_digest(match.group(1)),)).fetchone()
        if row is None:
            con.rollback(); return reject
        (bundle,owner,user,bot,message_id,message_date,preview_hash,job_id,action_hash,issued,expires,consumed,action)=row
        if (owner!=binding.haru_owner or user!=binding.telegram_user_id or bot!=binding.telegram_bot_id
                or message_id!=message['message_id'] or message_date!=message['date']
                or not hmac.compare_digest(preview_hash,_digest(message['text'])) or action not in STATUSES):
            con.rollback(); return reject
        if consumed is not None:
            con.rollback(); return _response('already_consumed')
        if now < issued or now >= expires:
            con.rollback(); return _response('expired')
        job=_strict_job(con,binding,job_id)
        same=job is not None and hmac.compare_digest(job['actionHash'],action_hash)
        decision=STATUSES[action] if same else 'stale_review_required'
        cursor=con.execute('UPDATE telegram_review_bundles SET consumed_at=?,decision=? WHERE bundle_id=? AND consumed_at IS NULL',
                           (now,decision,bundle))
        if cursor.rowcount!=1:
            con.rollback(); return _response('already_consumed')
        con.commit()
        if not same:
            return _response(decision)
        return _response(decision,job_id=job_id,action_hash=action_hash)
    except (sqlite3.Error,ValueError,TypeError,UnicodeError):
        con.rollback(); return _response('review_unavailable')
