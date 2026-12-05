#!/usr/bin/env python3
"""하루 v0.1 — 개인 에이전트 앱의 로컬 API 서버.

표준 라이브러리만 쓴다(pip 설치 없이 바로 실행).
  python3 server/app.py                          # http://127.0.0.1:8000 (기본, 토큰 없음)
  HARU_HOST=0.0.0.0 HARU_TOKEN=... python3 server/app.py   # 같은 와이파이의 폰에서 접근(토큰 필수)
  python3 server/app.py --check                  # DB 초기화·상태만 확인하고 종료

보안 기본값
  - 바인딩은 127.0.0.1. 외부 인터페이스(HARU_HOST=0.0.0.0 등)는 HARU_TOKEN이 없으면 기동을 거부한다.
  - HARU_TOKEN이 있으면 모든 /api/* 요청에 Authorization: Bearer <token> 또는 X-Haru-Token 헤더가 필요하다.
  - CORS는 HARU_ORIGINS(쉼표 구분) + 동일 출처 + Capacitor 앱 오리진만 허용한다(전체 허용 없음).
  - 외부 AI API는 런타임에서 항상 차단한다. 연구용 로컬 모델은 HARU_ENABLE_RESEARCH=1일 때만 명시 호출한다.

계약(닷과 문서로 확정, docs/API.md)
  GET  /api/health
  GET  /api/memories            POST /api/memories        DELETE /api/memories/{id}
  POST /api/chat                (응답에 항상 conversationId)
  GET  /api/conversations/{id}/messages
  GET  /api/jobs                POST /api/jobs            GET /api/jobs/{id}
  POST /api/jobs/{id}/state
  단수 /api/memory 는 예전 클라이언트용 하위호환 별칭이다.
"""

import hmac
import json
import mimetypes
import os
import re
import sqlite3
import sys
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlparse

import context
import jobs
import memory
import providers
import approvals

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT.parent / 'app'
SCHEMA_PATH = ROOT / 'schema.sql'
DB_PATH = Path(os.environ.get('HARU_DB', str(ROOT / 'data' / 'app.db'))).resolve()

VERSION = '0.1.1'
MAX_BODY = 1_000_000
MAX_MESSAGE = 4000
MAX_CONVERSATION_ID = 64

# 토큰 없이 열어도 되는 바인딩(이 컴퓨터 안에서만).
LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1'}
# Capacitor 앱(WebView)의 오리진. HARU_ORIGINS와 함께 기본 허용.
DEFAULT_ORIGINS = ('capacitor://localhost', 'http://localhost')

MEMORY_ID_PATH = re.compile(r'^/api/memories/(\d+)$')
JOB_ID_PATH = re.compile(r'^/api/jobs/(\d+)$')
JOB_PREVIEW_PATH = re.compile(r'^/api/jobs/(\d+)/approval-preview$')
JOB_STATE_PATH = re.compile(r'^/api/jobs/(\d+)/state$')
JOB_APPROVE_PATH = re.compile(r'^/api/jobs/(\d+)/approve$')
JOB_RUN_PATH = re.compile(r'^/api/jobs/(\d+)/run$')
CONVERSATION_MESSAGES_PATH = re.compile(r'^/api/conversations/([^/]+)/messages$')

# 예전 DB에 없을 수 있는 컬럼 — 시작할 때 안전하게 붙인다.
MIGRATION_COLUMNS = {
    'conversations': {'persona_id': "TEXT NOT NULL DEFAULT 'default'"},
    'memories': {'source': "TEXT NOT NULL DEFAULT 'user'", 'consent': 'INTEGER NOT NULL DEFAULT 1'},
    'jobs': {'request_id': 'TEXT', 'conversation_id': 'TEXT', 'error': 'TEXT'},
}


# ---------------------------------------------------------------- 설정

def env_text(*names, default=''):
    for name in names:
        value = (os.environ.get(name) or '').strip()
        if value:
            return value
    return default


def configured_host():
    return env_text('HARU_HOST', 'HOST', default='127.0.0.1').strip()


def configured_port():
    raw = env_text('HARU_PORT', 'PORT', default='8000')
    try:
        port = int(raw)
    except ValueError:
        return 8000
    return port if 1 <= port <= 65535 else 8000


def auth_token():
    return env_text('HARU_TOKEN')


def is_external_bind(host):
    return (host or '').strip().strip('[]').lower() not in LOOPBACK_HOSTS


def resolve_bind(host=None, token=None):
    """(host, token, 문제설명 or None). 외부 바인딩인데 토큰이 없으면 문제를 돌려준다."""
    host = (configured_host() if host is None else host or '').strip() or '127.0.0.1'
    token = auth_token() if token is None else token
    if is_external_bind(host) and not token:
        return host, token, (
            '기동을 멈췄어요: %s처럼 외부 인터페이스에 열려면 HARU_TOKEN 환경변수가 필요합니다.\n'
            '  예) HARU_TOKEN=$(python3 -c "import secrets;print(secrets.token_urlsafe(24))") HARU_HOST=%s python3 server/app.py\n'
            '  이 컴퓨터 안에서만 쓰려면 HARU_HOST를 비우거나 127.0.0.1로 두세요.' % (host, host)
        )
    return host, token, None


def configured_origins():
    out = list(DEFAULT_ORIGINS)
    for item in (os.environ.get('HARU_ORIGINS') or '').split(','):
        origin = item.strip().rstrip('/')
        if origin and origin not in out:
            out.append(origin)
    return out


def origin_allowed(origin, host_header=''):
    """허용목록 + 요청 자신의 출처(동일 출처)만 통과."""
    origin = (origin or '').strip().rstrip('/')
    if not origin:
        return False
    if origin in configured_origins():
        return True
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        return False
    return bool(host_header) and parts.netloc.lower() == host_header.strip().lower()


def token_matches(headers):
    """헤더의 토큰이 HARU_TOKEN과 같은지(시간 비교). 토큰이 설정돼 있지 않으면 검사하지 않는다."""
    token = auth_token()
    if not token:
        return True
    given = (headers.get('x-haru-token') or '').strip()
    if not given:
        auth = (headers.get('authorization') or '').strip()
        if auth.lower().startswith('bearer '):
            given = auth[7:].strip()
    if not given:
        return False
    return hmac.compare_digest(given, token)


# ---------------------------------------------------------------- DB

def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH), timeout=5)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    return con


def migrate(con):
    """이미 있는 DB에 빠진 컬럼·인덱스·기본 persona를 채운다. 여러 번 실행해도 안전."""
    for table, columns in MIGRATION_COLUMNS.items():
        existing = {row['name'] for row in con.execute('PRAGMA table_info(%s)' % table)}
        for name, ddl in columns.items():
            if name not in existing:
                con.execute('ALTER TABLE %s ADD COLUMN %s %s' % (table, name, ddl))
    # requestId 멱등: 같은 request_id는 한 행만.
    con.execute(
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_request ON jobs (request_id) '
        'WHERE request_id IS NOT NULL'
    )
    con.execute(
        "INSERT INTO persona (id, version, policy) VALUES ('default', 1, '{}') "
        "ON CONFLICT(id) DO NOTHING"
    )


def init_db():
    """schema.sql을 그대로 실행하고 빠진 컬럼을 메운다(이미 있는 DB도 안전)."""
    schema = SCHEMA_PATH.read_text(encoding='utf-8')
    with connect() as con:
        con.executescript(schema)
        migrate(con)
    return DB_PATH


def save_exchange(conversation_id, user_text, reply, provider, model, persona_id='default'):
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    title = user_text.strip().replace('\n', ' ')[:40] or '새 대화'
    with connect() as con:
        con.execute(
            'INSERT INTO conversations (id, persona_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?) '
            'ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at',
            (conversation_id, persona_id, title, now, now),
        )
        con.execute(
            'INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?, ?, ?, ?)',
            (conversation_id, 'user', user_text, now),
        )
        con.execute(
            'INSERT INTO messages (conversation_id, role, content, provider, model, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            (conversation_id, 'assistant', reply, provider, model, now),
        )
    return conversation_id


def save_memories(items):
    if not items:
        return []
    with connect() as con:
        return memory.add_many(con, items)


def list_memories(limit=50, only_approved=False):
    with connect() as con:
        return memory.list_recent(con, limit, only_approved=only_approved)


def add_memory(body, source='user', consent=1):
    with connect() as con:
        return memory.add(con, body, source=source, consent=consent)


def delete_memory(memory_id):
    with connect() as con:
        return memory.delete(con, memory_id)


def conversation_messages(conversation_id, limit=200):
    limit = max(1, min(int(limit), 500))
    with connect() as con:
        conversation = con.execute(
            'SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?',
            (conversation_id,),
        ).fetchone()
        rows = con.execute(
            'SELECT id, role, content, provider, model, created_at FROM messages '
            'WHERE conversation_id = ? ORDER BY id LIMIT ?',
            (conversation_id, limit),
        ).fetchall()
    return (dict(conversation) if conversation else None), [dict(r) for r in rows]


def db_summary():
    with connect() as con:
        messages = con.execute('SELECT COUNT(*) FROM messages').fetchone()[0]
        memories = con.execute('SELECT COUNT(*) FROM memories').fetchone()[0]
        jobs_count = con.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
    return {'ok': True, 'messages': messages, 'memories': memories,
            'jobs': jobs_count, 'path': str(DB_PATH)}


# ---------------------------------------------------------------- static

def content_type(path):
    guess, _ = mimetypes.guess_type(str(path))
    if path.suffix == '.js':
        return 'text/javascript; charset=utf-8'
    if path.suffix == '.css':
        return 'text/css; charset=utf-8'
    if path.suffix == '.html':
        return 'text/html; charset=utf-8'
    if path.suffix == '.json':
        return 'application/json; charset=utf-8'
    if path.suffix == '.svg':
        return 'image/svg+xml'
    return (guess or 'application/octet-stream') + ('; charset=utf-8' if guess and guess.startswith('text/') else '')


def resolve_static(url_path):
    rel = url_path.lstrip('/')
    if not rel:
        rel = 'index.html'
    target = (APP_DIR / rel).resolve()
    app_root = APP_DIR.resolve()
    if target != app_root and app_root not in target.parents:
        return None
    if target.is_dir():
        target = target / 'index.html'
    if not target.is_file():
        return None
    return target


# ---------------------------------------------------------------- handler

class Handler(BaseHTTPRequestHandler):
    server_version = 'Haru/' + VERSION
    protocol_version = 'HTTP/1.1'

    # -- 공통 ----------------------------------------------------

    def _allowed_origin(self):
        origin = (self.headers.get('origin') or '').strip()
        if not origin:
            return ''
        return origin.rstrip('/') if origin_allowed(origin, self.headers.get('host') or '') else ''

    def _cors(self):
        """허용된 오리진일 때만 CORS 헤더를 붙인다. 그 외에는 아무것도 붙이지 않는다."""
        origin = self._allowed_origin()
        if not origin:
            return
        self.send_header('Access-Control-Allow-Origin', origin)
        self.send_header('Vary', 'Origin')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers',
                         'authorization, content-type, accept, x-haru-token')
        self.send_header('Access-Control-Max-Age', '600')

    def _json(self, status, payload, headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self._cors()
        self.end_headers()
        self.wfile.write(body)
        self._log(status, len(body))

    def _error(self, status, message, headers=None):
        self._json(status, {'error': message}, headers)

    def _db_error(self, err, action):
        # DB 오류는 숨은 200이 아니라 5xx로 알린다.
        sys.stderr.write('DB 오류(%s): %s\n' % (action, err))
        self._error(500, '%s 중 DB 오류가 났어요.' % action)

    def _require_auth(self):
        """토큰이 설정돼 있으면 /api/* 는 토큰이 맞아야 한다."""
        if token_matches(self.headers):
            return True
        self._error(
            401,
            '인증이 필요해요. 서버에 설정된 토큰을 X-Haru-Token 헤더(또는 '
            'Authorization: Bearer <토큰>)로 보내 주세요.',
            {'WWW-Authenticate': 'Bearer realm="haru"'},
        )
        return False

    def _log(self, status, size):
        self._started = getattr(self, '_started', time.time())
        took = time.time() - self._started
        sys.stderr.write('%s %s -> %s %dB %.2fs\n' % (self.command, self.path, status, size, took))

    def log_message(self, fmt, *args):
        # 기본 로그(본문·헤더 포함 가능)는 끈다. 키·토큰은 어디에도 남기지 않는다.
        return

    def _read_json(self, limit=MAX_BODY):
        """(payload, (status, message) or None)"""
        try:
            length = int(self.headers.get('content-length') or 0)
        except ValueError:
            return None, (400, 'Content-Length가 올바르지 않아요.')
        if length <= 0:
            return None, (400, '본문이 비어 있어요.')
        if length > limit:
            return None, (413, '요청이 너무 커요.')
        try:
            raw = self.rfile.read(length).decode('utf-8')
        except UnicodeDecodeError:
            return None, (400, '본문을 UTF-8로 읽지 못했어요.')
        try:
            payload = json.loads(raw or '{}')
        except ValueError:
            return None, (400, 'JSON을 해석하지 못했어요.')
        if not isinstance(payload, dict):
            return None, (400, '요청 형식이 올바르지 않아요.')
        return payload, None

    # -- verbs ---------------------------------------------------

    def do_OPTIONS(self):
        self._started = time.time()
        path = urlparse(self.path).path
        origin = (self.headers.get('origin') or '').strip()
        if path.startswith('/api/') and origin and not origin_allowed(origin, self.headers.get('host') or ''):
            self._error(403, '허용되지 않은 오리진입니다.')
            return
        self.send_response(204)
        self._cors()
        self.send_header('Content-Length', '0')
        self.end_headers()
        self._log(204, 0)

    def do_GET(self):
        self._started = time.time()
        url = urlparse(self.path)
        path = url.path

        if path.startswith('/api/'):
            if not self._require_auth():
                return
            if path == '/api/health':
                self._handle_health()
                return
            if path in ('/api/memories', '/api/memory'):
                self._handle_memory_list(url)
                return
            if path == '/api/jobs':
                self._handle_job_list(url)
                return
            if path == '/api/schedules':
                self._handle_local_schedule_list()
                return
            preview = JOB_PREVIEW_PATH.fullmatch(path)
            if preview:
                self._handle_approval_preview(int(preview.group(1)))
                return
            job_id = JOB_ID_PATH.match(path)
            if job_id:
                self._handle_job_get(int(job_id.group(1)))
                return
            conversation = CONVERSATION_MESSAGES_PATH.match(path)
            if conversation:
                self._handle_conversation_messages(conversation.group(1), url)
                return
            self._error(404, '없는 API 경로입니다.')
            return

        target = resolve_static(path)
        if target is None:
            self._error(404, '파일을 찾지 못했어요: %s' % path)
            return

        body = target.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', content_type(target))
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store' if target.suffix == '.html' else 'max-age=60')
        self._cors()
        self.end_headers()
        self.wfile.write(body)
        self._log(200, len(body))

    def do_POST(self):
        self._started = time.time()
        path = urlparse(self.path).path

        if not path.startswith('/api/'):
            self._error(404, '없는 API 경로입니다.')
            return
        if not self._require_auth():
            return

        if path in ('/api/memories', '/api/memory'):
            self._handle_memory_add()
            return
        if path == '/api/jobs':
            self._handle_job_create()
            return
        job_state = JOB_STATE_PATH.match(path)
        if job_state:
            self._handle_job_state(int(job_state.group(1)))
            return
        job_approve = JOB_APPROVE_PATH.match(path)
        if job_approve:
            self._handle_job_approve(int(job_approve.group(1)))
            return
        job_run = JOB_RUN_PATH.match(path)
        if job_run:
            self._handle_job_run(int(job_run.group(1)))
            return
        if path == '/api/chat':
            self._handle_chat()
            return
        self._error(404, '없는 API 경로입니다.')

    def do_DELETE(self):
        self._started = time.time()
        path = urlparse(self.path).path
        if not path.startswith('/api/'):
            self._error(404, '없는 API 경로입니다.')
            return
        if not self._require_auth():
            return
        memory_id = MEMORY_ID_PATH.match(path)
        if memory_id:
            self._handle_memory_delete(int(memory_id.group(1)))
            return
        self._error(404, '없는 API 경로입니다.')

    # -- API -----------------------------------------------------

    def _handle_health(self):
        try:
            db = db_summary()
        except sqlite3.Error as err:
            self._db_error(err, '상태 확인')
            return
        self._json(200, {
            'ok': True,
            'app': 'haru',
            'version': VERSION,
            'time': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'providers': providers.status(),
            'policy': {
                'externalAllowed': providers.external_allowed(),
                'researchEnabled': providers.research_enabled(),
                'tokenRequired': bool(auth_token()),
                'origins': configured_origins(),
            },
            'db': db,
        })

    def _handle_memory_list(self, url):
        query = parse_qs(url.query)
        try:
            limit = int((query.get('limit') or ['50'])[0])
        except ValueError:
            limit = 50
        only_approved = (query.get('consent') or [''])[0] in ('1', 'true', 'yes')
        try:
            items = list_memories(limit, only_approved=only_approved)
        except sqlite3.Error as err:
            self._db_error(err, '기억 조회')
            return
        self._json(200, {'ok': True, 'memories': items})

    def _handle_memory_add(self):
        payload, problem = self._read_json()
        if problem:
            self._error(*problem)
            return
        text = payload.get('text')
        if not isinstance(text, str) or not text.strip():
            self._error(400, 'text가 필요해요.')
            return
        source = payload.get('source') if isinstance(payload.get('source'), str) else 'user'
        if source not in ('user', 'model'):
            self._error(400, 'source는 user 또는 model이어야 해요.')
            return
        # 모델이 제안한 기억은 승인 전까지 주입하지 않는다. 사용자가 넣은 기억은 바로 승인.
        default_consent = 1 if source == 'user' else 0
        consent = payload.get('consent') if isinstance(payload.get('consent'), bool) else bool(default_consent)
        try:
            saved = add_memory(text, source=source, consent=1 if consent else 0)
        except sqlite3.Error as err:
            self._db_error(err, '기억 저장')
            return
        self._json(200, {'ok': True, 'memory': saved})

    def _handle_memory_delete(self, memory_id):
        try:
            removed = delete_memory(memory_id)
        except sqlite3.Error as err:
            self._db_error(err, '기억 삭제')
            return
        if not removed:
            self._error(404, '그 기억을 찾지 못했어요: %s' % memory_id)
            return
        self._json(200, {'ok': True, 'deleted': memory_id})

    def _handle_job_list(self, url):
        query = parse_qs(url.query)
        state = (query.get('state') or [''])[0].strip() or None
        conversation_id = (query.get('conversationId') or [''])[0].strip() or None
        try:
            limit = int((query.get('limit') or [str(jobs.LIST_DEFAULT)])[0])
        except ValueError:
            limit = jobs.LIST_DEFAULT
        try:
            with connect() as con:
                items = jobs.list_jobs(con, state=state, limit=limit, conversation_id=conversation_id)
        except jobs.JobError as err:
            self._error(err.status, str(err))
            return
        except sqlite3.Error as err:
            self._db_error(err, '작업 목록 조회')
            return
        self._json(200, {'ok': True, 'jobs': items})

    def _handle_local_schedule_list(self):
        """Only schedules saved inside HARU; this is not a device calendar."""
        try:
            with connect() as con:
                rows = con.execute('SELECT id, title, starts_at FROM local_schedules '
                                   'WHERE active=1 ORDER BY starts_at, id LIMIT 200').fetchall()
        except sqlite3.Error as err:
            self._db_error(err, '내부 일정 조회')
            return
        self._json(200, {'ok': True, 'schedules': [dict(row) for row in rows],
                         'scope': 'haru_local_only'})

    def _handle_job_get(self, job_id):
        try:
            with connect() as con:
                job = jobs.get(con, job_id)
        except jobs.JobError as err:
            self._error(err.status, str(err))
            return
        except sqlite3.Error as err:
            self._db_error(err, '작업 조회')
            return
        self._json(200, {'ok': True, 'job': job})

    def _handle_job_create(self):
        payload, problem = self._read_json()
        if problem:
            self._error(*problem)
            return
        for field in ('requestId', 'conversationId', 'message', 'title'):
            if field in payload and payload[field] is not None and not isinstance(payload[field], str):
                self._error(400, '%s는 문자열이어야 해요.' % field)
                return
        try:
            with connect() as con:
                job, created = jobs.create(
                    con,
                    title=payload.get('title'),
                    payload=payload.get('payload'),
                    request_id=payload.get('requestId'),
                    conversation_id=payload.get('conversationId'),
                    message=payload.get('message'),
                )
        except jobs.JobError as err:
            self._error(err.status, str(err))
            return
        except sqlite3.Error as err:
            self._db_error(err, '작업 생성')
            return
        self._json(201 if created else 200, {
            'ok': True,
            'created': created,
            'job': job,
            # 화면이 바로 쓰는 최소 필드도 위에 둔다.
            'id': job['id'],
            'state': job['state'],
        })

    def _handle_job_state(self, job_id):
        payload, problem = self._read_json()
        if problem:
            self._error(*problem)
            return
        state = payload.get('state')
        if not isinstance(state, str) or not state.strip():
            self._error(400, 'state가 필요해요.')
            return
        error_text = payload.get('error') if isinstance(payload.get('error'), str) else None
        try:
            with connect() as con:
                job = jobs.set_state(con, job_id, state.strip(), error=error_text)
        except jobs.JobError as err:
            self._error(err.status, str(err))
            return
        except sqlite3.Error as err:
            self._db_error(err, '작업 상태 변경')
            return
        self._json(200, {'ok': True, 'job': job})

    def _handle_approval_preview(self, job_id):
        if not auth_token():
            self._error(403, '승인 내용을 보려면 서버 토큰이 필요합니다.')
            return
        try:
            with connect() as con:
                result = approvals.preview(con, job_id)
        except jobs.JobError as err:
            self._error(err.status, str(err))
            return
        except sqlite3.Error as err:
            self._db_error(err, '승인 내용 조회')
            return
        self._json(200, result)

    def _handle_job_approve(self, job_id):
        # Local no-token mode has no stable actor to bind a one-use approval to.
        if not auth_token():
            self._error(403, '승인에는 서버 토큰이 필요합니다.')
            return
        payload, problem = self._read_json(limit=4096)
        if problem:
            self._error(*problem)
            return
        try:
            with connect() as con:
                result = approvals.approve(con, job_id, payload.get('expectedActionHash'), auth_token())
        except jobs.JobError as err:
            self._error(err.status, str(err))
            return
        except sqlite3.Error as err:
            self._db_error(err, '승인 저장')
            return
        self._json(200, {'ok': True, **result})

    def _handle_job_run(self, job_id):
        if not auth_token():
            self._error(403, '승인 실행에는 서버 토큰이 필요합니다.')
            return
        payload, problem = self._read_json(limit=4096)
        if problem:
            self._error(*problem)
            return
        try:
            with connect() as con:
                job = approvals.run_local(con, job_id, payload.get('approvalToken'), auth_token())
        except jobs.JobError as err:
            self._error(err.status, str(err))
            return
        except sqlite3.Error as err:
            self._db_error(err, '승인 실행')
            return
        except (ValueError, KeyError, TypeError):
            self._error(500, '승인 작업의 저장 형식이 올바르지 않습니다.')
            return
        self._json(200, {'ok': True, 'job': job})

    def _handle_conversation_messages(self, conversation_id, url):
        query = parse_qs(url.query)
        try:
            limit = int((query.get('limit') or ['200'])[0])
        except ValueError:
            limit = 200
        try:
            conversation, items = conversation_messages(conversation_id, limit)
        except sqlite3.Error as err:
            self._db_error(err, '대화 조회')
            return
        self._json(200, {
            'ok': True,
            'conversationId': conversation_id,
            'exists': conversation is not None,
            'conversation': conversation,
            'messages': items,
        })

    def _handle_chat(self):
        payload, problem = self._read_json()
        if problem:
            self._error(*problem)
            return

        message = payload.get('message')
        if not isinstance(message, str) or not message.strip():
            self._error(400, 'message가 필요해요.')
            return
        message = message.strip()
        if len(message) > MAX_MESSAGE:
            self._error(400, '메시지가 너무 길어요(최대 %d자).' % MAX_MESSAGE)
            return

        provider = payload.get('provider') or ''
        model = payload.get('model') or ''
        if not isinstance(provider, str) or not isinstance(model, str):
            self._error(400, 'provider/model 형식이 올바르지 않아요.')
            return

        # conversationId 계약: 클라이언트가 안 보내면 서버가 만들어서 항상 응답에 돌려준다.
        requested_id = payload.get('conversationId')
        id_generated = not isinstance(requested_id, str) or not requested_id.strip()
        if id_generated:
            conversation_id = 'conv_' + uuid.uuid4().hex[:16]
        else:
            conversation_id = requested_id.strip()[:MAX_CONVERSATION_ID]

        # context 조립은 build_context 한 곳에서만: persona + 최근 대화 + 승인된 기억.
        try:
            with connect() as con:
                built = context.build_context(
                    con,
                    message,
                    conversation_id=conversation_id if not id_generated else '',
                    history=payload.get('history'),
                    request_memories=payload.get('memory'),
                )
        except sqlite3.Error as err:
            self._db_error(err, '대화 준비')
            return

        try:
            result = providers.chat(built, provider=provider, model=model)
        except providers.ProviderError as err:
            self._error(err.status, str(err))
            return
        except Exception:
            # 예상 못 한 오류는 내용을 그대로 노출하지 않는다(키가 섞일 수 있음).
            self._error(500, '서버 내부 오류가 났어요.')
            return

        try:
            save_exchange(conversation_id, message, result['reply'], result['provider'],
                          result['model'], built['persona']['id'])
            save_memories(memory.normalize_many(payload.get('memory')))
        except sqlite3.Error as err:
            # 서버 DB가 유일한 원본이므로 저장 실패는 성공으로 넘기지 않는다.
            self._db_error(err, '대화 저장')
            return

        self._json(200, {
            'ok': True,
            'conversationId': conversation_id,
            'conversationIdGenerated': id_generated,
            'reply': result['reply'],
            'provider': result['provider'],
            'model': result['model'],
            'usage': result.get('usage'),
            'memoryUsed': len(built['memories']),
            'persona': built['persona'],
        })


# ---------------------------------------------------------------- main

def main(argv):
    if '--check' in argv:
        path = init_db()
        host, token, problem = resolve_bind()
        print(json.dumps({
            'ok': True,
            'app': 'haru',
            'version': VERSION,
            'db': str(path),
            'bind': {'host': host, 'tokenRequired': bool(token), 'warning': problem},
            'providers': providers.status(),
            'policy': {'externalAllowed': providers.external_allowed(),
                       'researchEnabled': providers.research_enabled(),
                       'origins': configured_origins()},
        }, ensure_ascii=False, indent=2))
        return 0

    host, token, problem = resolve_bind()
    if problem:
        sys.stderr.write(problem + '\n')
        return 2
    port = configured_port()

    init_db()

    print('하루 v%s' % VERSION)
    print('  web : http://%s:%d/' % ('localhost' if host == '0.0.0.0' else host, port))
    print('  db  : %s' % DB_PATH)
    print('  bind: %s (%s)' % (host, '외부 인터페이스' if is_external_bind(host) else '이 컴퓨터 안에서만'))
    print('  auth: %s' % ('토큰 필요 (X-Haru-Token 또는 Authorization: Bearer)' if token else '없음 (127.0.0.1 전용)'))
    print('  cors: %s' % ', '.join(configured_origins()))
    info = providers.status()
    parts = []
    local = info.get('ollama') or {}
    if local.get('reachable'):
        parts.append('로컬(ollama) %d개 모델' % len(local.get('models') or []))
    keys = [name for name in providers.API_PROVIDERS if info.get(name)]
    if keys and providers.external_allowed():
        parts.append('외부 API 허용: ' + ', '.join(keys))
    elif keys:
        parts.append('외부 API 키 있음(꺼짐 — HARU_ALLOW_EXTERNAL=1이면 사용)')
    if providers.research_enabled():
        parts.append('연구용 로컬 모델 켜짐(%s, 직접 선택할 때만)' % providers.research_url())
    print('  model: %s' % (' · '.join(parts) if parts else '없음 (오프라인 데모로만 동작)'))
    print('  stop: Ctrl+C')

    server = ThreadingHTTPServer((host, port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n종료합니다.')
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
