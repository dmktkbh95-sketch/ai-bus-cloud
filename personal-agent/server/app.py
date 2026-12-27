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
  - 외부 AI API는 HARU_ALLOW_EXTERNAL=1, 연구용 로컬 모델은 HARU_ENABLE_RESEARCH=1일 때만 호출된다.

계약(닷과 문서로 확정, docs/API.md)
  GET  /api/health
  GET  /api/memories            POST /api/memories        DELETE /api/memories/{id}
  POST /api/chat                (응답에 항상 conversationId)
  GET  /api/conversations/{id}/messages
  GET  /api/jobs                POST /api/jobs           GET /api/jobs/{id}
  POST /api/jobs/{id}/approve   ({"expectedActionHash": "..."} 필요 → approvalToken 1회 발급, 만료는 기본 30분)
  POST /api/jobs/{id}/run       ({"approvalToken": "..."} 필요, pending_approval → running; 3자 해시 판정 —
                                 승인 뒤 서버 내용이 바뀌면 409 payload_changed(승인 무효),
                                 앱 해시만 낡았으면 409 action_mismatch(토큰 보존, 현재 actionHash 반환),
                                 셋이 같으면 실행. 만료·내용 변경은 409)
  POST /api/jobs/{id}/state     (pending_approval → running 은 막힘: 실행은 /run 으로만)
  POST /api/jobs/{id}/cancel    (사용자 취소 — 실행 전: pending_approval → failed + 토큰 소거,
                                 실행 중: cancel_requested_at만 기록하고 state=running 유지, 응답 200 접수)
  단수 /api/memory 는 예전 클라이언트용 하위호환 별칭이다.

v0.4.3 — 개인비서의 보편 기능 중 서버 쪽(앱 화면과 별개)
  POST /api/attachments                   (base64 JSON 또는 multipart/form-data, 파일당 10MB)
  GET·DELETE /api/attachments/{id}         (메타+추출 글자 / 삭제)
  GET  /api/conversations                 (대화 목록: 제목·메시지 수·최근 시각)
  GET  /api/conversations/search?q=       (메시지 본문 LIKE, 최대 50건; role=user|assistant 선택 가능)
  DELETE /api/conversations/{id}          (대화와 메시지 삭제)
  GET  /api/export?format=json            (대화·메시지·기억·페르소나·작업·첨부 메타 — 토큰·증거 제외)
  GET  /manifest.webmanifest · /sw.js · /icon.svg   (PWA 최소 지원 — 서버가 문자열로 제공)
  /api/persona 에 theme(light|dark|system) 저장·조회
  /api/health 에 tools 배열 · /api/chat 의 attachments·toolCalls
tools.py 의 도구 호출은 글에서 꺼내며, 상태를 바꾸는 호출은 승인 경로의 작업 하나가 될 뿐이다.

승인 만료·재시작 복구(server/jobs.py)
  approve()는 approval_expires_at(HARU_APPROVAL_TTL_SEC, 기본 1800초)을 남기고, 만료 뒤 /run은 409로 거부하며
  토큰·만료 시각을 지운다(state는 pending_approval 그대로 — 새 state를 만들지 않는다).
  만료 검사는 fail-closed다 — 만료 시각이 NULL·빈 값·손상이면 "유효함을 증명할 수 없다"로 보고 실행하지 않는다.
  (running 행의 안전망은 다르다: /run이 만료 시각을 지우므로 NULL은 정상이고, 값이 있을 때만 판정한다.)
  기동 시 migrate()가 recover_orphans()를 한 번 돌려, 처리 시작된 채 남은 running 작업을 failed로 내린다
  (자동 재실행 없음). started_at IS NULL인 running은 워커가 이어 집는다.

OpenAI 호환(docs/OPEN-WEBUI.md, docs/API.md §7) — Open WebUI 같은 화면이 붙는 입구
  GET  /v1/models               → {"object":"list","data":[{"id":"haru", ...}]}
  POST /v1/chat/completions     → OpenAI 형식(비스트림 JSON / stream=true면 SSE)
  인증은 /api와 같은 규칙(X-Haru-Token 또는 Bearer)이고, 오류는 OpenAI 모양({"error":{...}})이다.
  대화방: X-Haru-Conversation 헤더 → 클라이언트 대화 헤더(X-OpenWebUI-Chat-Id) → 서버가 새 id 발급(source=server_new).
  첫 user 발화 해시로 방을 만들지 않는다(같은 첫 발화로 시작한 두 대화가 섞이던 원인).
  정해진 id는 응답 헤더 X-Haru-Conversation과 본문 conversationId로 돌려준다. 이력은 우리 DB에서 다시 조립한다.
  방 id는 소유자(인증 주체)와 묶는다 — 다른 소유자가 같은 id로 오면 400 conversation_owner_mismatch(v0.3.0).
  이 서버는 단일 사용자 토큰 하나만 지원하고, 다중 사용자·세션별 분리는 범위 밖이다(docs/API.md §7).
  이 경로도 job을 만들거나 실행하지 않는다(모델 출력은 대화로만 남는다).

실행 게이트: 모델 출력은 /api/chat 응답까지만이고 job 을 만들거나 실행하지 않는다.
실행은 사용자가 앱에서 approve → run 순서로 연다.

워커(worker.py): HARU_WORKER=1일 때 서버 안에서 한 스레드가 돈다. /run으로 running이 된
작업 중 아직 집히지 않은 것(started_at IS NULL) 1건을 원자적으로 집어 모델을 부르고,
결과를 jobs.result에 남긴다(state=done, finished_at). 실패는 state=failed + error.
타임아웃은 응답 대기만 끝낸 것이라 중단으로 적지 않는다(status=started + timedOutAt, code=provider_timeout).
pending_approval은 집지 않는다 — 집으면 모델이 만든 작업이 승인 없이 실행되어 게이트가 무너진다.
"""

import hashlib
import hmac
import json
import mimetypes
import os
import re
import sqlite3
import sys
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlparse

import action_preview
import context
import jobs
import memory
import providers
import worker

import attachments
import backup
import pwa
import tools
import web_search
import oss_public_reader
import oss_web_research

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT.parent / 'app'
SCHEMA_PATH = ROOT / 'schema.sql'
DB_PATH = Path(os.environ.get('HARU_DB', str(ROOT / 'data' / 'app.db'))).resolve()

VERSION = '0.4.3'
MAX_BODY = 1_000_000
MAX_MESSAGE = 4000
MAX_CONVERSATION_ID = 64
CONVERSATION_ID_OK = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
# /v1 대화방 계약 헤더. 클라이언트는 응답으로 받은 값을 다음 요청에 그대로 넣어 같은 방을 이어간다.
V1_CONVERSATION_HEADER = 'X-Haru-Conversation'
# OpenAI 호환 클라이언트가 '지금 이 대화'를 알려 주는 헤더(우리 계약 밖, 있으면 쓴다).
# Open WebUI: backend/open_webui/routers/openai.py 의 get_headers_and_cookies()가
#   `if ENABLE_FORWARD_USER_INFO_HEADERS and user: ... if metadata and metadata.get('chat_id'):
#      headers['X-OpenWebUI-Chat-Id'] = metadata.get('chat_id')`
# 로 **설정을 켰을 때만** 보낸다(대화마다 다른 UUID). 기본값이면 오지 않으므로,
# Open WebUI에 붙일 때는 ENABLE_FORWARD_USER_INFO_HEADERS=true를 켜는 것이 좋다(문서 §7).
# 근거: open-webui 저장소 openai.py(a7271532) 141~142행, 실제 수신 헤더 예 — GitHub 토론 #23384.
V1_CLIENT_CHAT_HEADERS = ('X-OpenWebUI-Chat-Id',)

# OpenAI 호환(/v1) — Open WebUI가 화면으로 붙는 입구. 모델 id는 하나("haru")만 내보낸다.
V1_MODEL_ID = 'haru'
V1_CHAT_PATH = '/v1/chat/completions'
SERVER_STARTED = int(time.time())   # /v1/models 의 created(프로세스 시작 시각, 고정)

# 토큰 없이 열어도 되는 바인딩(이 컴퓨터 안에서만).
LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1'}
# Capacitor 앱(WebView)의 오리진. HARU_ORIGINS와 함께 기본 허용.
DEFAULT_ORIGINS = ('capacitor://localhost', 'http://localhost')

MEMORY_ID_PATH = re.compile(r'^/api/memories/(\d+)$')
PERSONA_PATH = '/api/persona'
# 화면 테마 — persona에 저장한다(기기별 설정이 아니라 서버가 기억하는 사용자 설정).
THEMES = ('light', 'dark', 'system')
DEFAULT_THEME = 'system'

DEFAULT_PERSONA_BODY = (
    '이름은 하루. 사용자 곁에 있는 개인 비서다. '
    '일이 주된 것이고, 시키지 않아도 챙길 일을 먼저 찾아 제안한다. '
    '말은 예의 바르되 살아 있게, 짧게. 모르는 것은 모른다고 말하고 추측을 사실처럼 말하지 않는다.'
)
JOB_ID_PATH = re.compile(r'^/api/jobs/(\d+)$')
JOB_STATE_PATH = re.compile(r'^/api/jobs/(\d+)/state$')
JOB_APPROVE_PATH = re.compile(r'^/api/jobs/(\d+)/approve$')
JOB_RUN_PATH = re.compile(r'^/api/jobs/(\d+)/run$')
JOB_CANCEL_PATH = re.compile(r'^/api/jobs/(\d+)/cancel$')
CONVERSATION_MESSAGES_PATH = re.compile(r'^/api/conversations/([^/]+)/messages$')
CONVERSATION_ID_PATH = re.compile(r'^/api/conversations/([^/]+)$')
ATTACHMENT_ID_PATH = re.compile(r'^/api/attachments/([0-9a-f]{32})$')
CONVERSATION_SEARCH_PATH = '/api/conversations/search'
EXPORT_PATH = '/api/export'
CONVERSATIONS_PATH = '/api/conversations'
ATTACHMENTS_PATH = '/api/attachments'

# 예전 DB에 없을 수 있는 컬럼 — 시작할 때 안전하게 붙인다.
MIGRATION_COLUMNS = {
    # owner: 대화방을 소유자(인증 주체)와 묶는다(v0.3.0). 없던 방은 비어 있고, 첫 접근 때 채운다.
    'conversations': {'persona_id': "TEXT NOT NULL DEFAULT 'default'", 'owner': 'TEXT'},
    # theme: 화면 테마(v0.4.3). 값은 light|dark|system만 인정하고, 그 밖의 값은 migrate가 system으로 맞춘다.
    'persona': {'theme': "TEXT NOT NULL DEFAULT 'system'"},
    'memories': {'source': "TEXT NOT NULL DEFAULT 'user'", 'consent': 'INTEGER NOT NULL DEFAULT 1'},
    'jobs': {'request_id': 'TEXT', 'conversation_id': 'TEXT', 'error': 'TEXT',
             # 승인 게이트: 토큰은 승인 시 발급, approved_at은 승인 시각(실행 가능 표시),
             # approved_hash는 승인 화면이 본 actionHash(실행 직전에 현재 해시와 다시 대조).
             'approval_token': 'TEXT', 'approved_at': 'TEXT', 'approved_hash': 'TEXT',
             # 승인 유효 시각(UTC ISO). NULL이면 만료 없음(이 컬럼이 없던 예전 승인 — 하위 호환).
             'approval_expires_at': 'TEXT',
             # 승인을 실제로 소비해 실행을 열었다는 시각(v0.3.0). running인데 NULL이면 비정상 행.
             'approval_consumed_at': 'TEXT',
             # 실행 회차(v0.4.0). /run이 running으로 올릴 때 +1 — 늦게 도착한 1회차 결과가
             # 재승인된 2회차 행의 증거를 덮어쓰지 않게 evidence UPDATE가 이 값을 조건으로 건다.
             'attempt': 'INTEGER NOT NULL DEFAULT 0',
             # 승인이 무효가 된 이유·시각(v0.4.0). 무효화 COMMIT 뒤 응답이 유실되어 클라이언트가
             # 409를 못 받아도, /run의 미승인 응답이 이 값으로 원인을 알려 줄 수 있다.
             'invalidated_reason': 'TEXT', 'invalidated_at': 'TEXT',
             # 워커: result=응답 본문, started_at=처리 시작(클레임 표시), finished_at=끝난 시각.
             'result': 'TEXT', 'started_at': 'TEXT', 'finished_at': 'TEXT',
             # 실행 중 취소(A-11): 취소 요청 시각. running이면 워커가 집어 failed로 정리한다.
             'cancel_requested_at': 'TEXT',
             # 실행 증거(A-11): 모델 호출의 최소 메타데이터 JSON(원문 없음). 내부 관측용 — API로 내보내지 않는다.
             'evidence': 'TEXT',
             # 실패 사유의 기계용 이름(recovery_unknown_result·approval_expired·cancelled 등).
             'error_code': 'TEXT'},
}

# 예전 jobs 테이블(state DEFAULT 'queued' · CHECK에 queued)을 새 계약으로 옮길 때 쓰는 임시 테이블.
# SQLite는 CHECK 제약을 ALTER로 바꿀 수 없어 테이블을 새로 만들어 복사한다.
JOBS_REBUILD_SQL = """
CREATE TABLE jobs_migrating (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  request_id       TEXT,
  conversation_id  TEXT,
  title            TEXT NOT NULL,
  state            TEXT NOT NULL DEFAULT 'pending_approval'
                   CHECK (state IN ('pending_approval', 'running', 'done', 'failed')),
  payload          TEXT NOT NULL DEFAULT '{}',
  error            TEXT,
  error_code       TEXT,
  approval_token   TEXT,
  approved_at      TEXT,
  approved_hash    TEXT,
  approval_expires_at TEXT,
  approval_consumed_at TEXT,
  attempt          INTEGER NOT NULL DEFAULT 0,
  invalidated_reason TEXT,
  invalidated_at   TEXT,
  result           TEXT,
  started_at       TEXT,
  finished_at      TEXT,
  cancel_requested_at TEXT,
  evidence         TEXT,
  created_at       TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
)
"""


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


def local_host_header(host_header):
    """토큰 없는 루프백 서버에는 명시적인 로컬 Host 헤더만 허용한다."""
    host_header = (host_header or '').strip()
    if not host_header:
        return False
    try:
        parts = urlsplit('http://' + host_header)
        _ = parts.port  # malformed ports fail closed
        return (parts.hostname or '').lower() in LOOPBACK_HOSTS and (
            parts.username is None and parts.password is None and
            not parts.path and not parts.query and not parts.fragment
        )
    except ValueError:
        return False


def origin_allowed(origin, host_header=''):
    """허용목록 + 안전한 요청 자신의 출처(동일 출처)만 통과."""
    origin = (origin or '').strip().rstrip('/')
    if not origin:
        return False
    if origin in configured_origins():
        return True
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    if (parts.scheme not in ('http', 'https') or not parts.netloc or
            parts.username is not None or parts.password is not None or
            parts.path or parts.query or parts.fragment):
        return False
    return (bool(host_header) and
            (auth_token() or local_host_header(host_header)) and
            parts.netloc.lower() == host_header.strip().lower())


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
    return con


def migrate(con):
    """이미 있는 DB에 빠진 컬럼·인덱스·기본 persona를 채운다. 여러 번 실행해도 안전."""
    for table, columns in MIGRATION_COLUMNS.items():
        existing = {row['name'] for row in con.execute('PRAGMA table_info(%s)' % table)}
        for name, ddl in columns.items():
            if name not in existing:
                con.execute('ALTER TABLE %s ADD COLUMN %s %s' % (table, name, ddl))
    # 상태 이름 개명(queued → pending_approval): 예전 CHECK 제약은 ALTER로 못 바꾼다.
    # 테이블을 새로 만들어 행을 옮기고(queued → pending_approval), 이름을 바꾼다. 새 스키마면 그대로 둔다.
    row = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone()
    if row is not None and 'pending_approval' not in (row['sql'] or ''):
        con.execute('DROP TABLE IF EXISTS jobs_migrating')
        con.execute(JOBS_REBUILD_SQL)
        con.execute(
            'INSERT INTO jobs_migrating (id, request_id, conversation_id, title, state, payload, error, error_code, '
            'approval_token, approved_at, approved_hash, approval_expires_at, approval_consumed_at, attempt, '
            'invalidated_reason, invalidated_at, result, started_at, finished_at, cancel_requested_at, evidence, created_at, updated_at) '
            'SELECT id, request_id, conversation_id, title, '
            "CASE WHEN state = 'queued' THEN 'pending_approval' ELSE state END, "
            "COALESCE(payload, '{}'), error, error_code, approval_token, approved_at, approved_hash, approval_expires_at, "
            'approval_consumed_at, COALESCE(attempt, 0), invalidated_reason, invalidated_at, result, '
            'started_at, finished_at, cancel_requested_at, evidence, COALESCE(created_at, datetime(\'now\')), '
            "COALESCE(updated_at, datetime('now')) FROM jobs"
        )
        con.execute('DROP TABLE jobs')
        con.execute('ALTER TABLE jobs_migrating RENAME TO jobs')
    # 이미 새 이름인 DB에 남은 표기가 있으면 함께 맞춘다(여러 번 실행해도 안전).
    con.execute("UPDATE jobs SET state = 'pending_approval' WHERE state = 'queued'")
    # requestId 멱등: 같은 request_id는 한 행만.
    con.execute(
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_request ON jobs (request_id) '
        'WHERE request_id IS NOT NULL'
    )
    con.execute('CREATE INDEX IF NOT EXISTS idx_jobs_state ON jobs (state, id DESC)')
    body_cols = {row['name'] for row in con.execute('PRAGMA table_info(persona)')}
    if 'body' not in body_cols:
        con.execute("ALTER TABLE persona ADD COLUMN body TEXT NOT NULL DEFAULT ''")
    # 테마(v0.4.3): 허용 값만 남긴다. 여러 번 돌려도 같은 결과다(멱등).
    con.execute(
        "UPDATE persona SET theme = '%s' WHERE theme IS NULL OR theme NOT IN ('light', 'dark', 'system')"
        % DEFAULT_THEME
    )
    con.execute(
        "INSERT INTO persona (id, version, policy, body) VALUES ('default', 1, '{}', ?) "
        "ON CONFLICT(id) DO NOTHING",
        (DEFAULT_PERSONA_BODY,),
    )
    # 토큰을 교체했을 때 기존 대화가 잠기지 않게 옛 소유자를 새 토큰 소유자로 옮긴다(HARU_TOKEN_PREVIOUS).
    moved_owners = migrate_conversation_owners(con)
    if moved_owners:
        sys.stderr.write('[conversations] 옛 토큰 소유자로 묶인 대화방 %d건을 지금 토큰 소유자로 옮겼습니다.\n'
                         % moved_owners)
    # 재시작 복구: 결과를 알 수 없는 running(처리 시작됨) 작업을 failed로 내린다(자동 재실행 없음).
    # started_at IS NULL인 running(승인만 되고 워커가 아직 안 집은 것)은 그대로 둔다 — 워커가 이어 집는다.
    orphans = jobs.recover_orphans(con)
    sys.stderr.write('[jobs] 재시작 복구: 실행 중이던 작업 %d건을 failed로 정리했습니다(자동 재실행 안 함).\n'
                     % orphans)
    # 승인 없이 running이 된 비정상 행은 기동 때 지우지 않고 워커가 집기 전에 정리한다
    # (jobs.sweep_orphan_running — 옛 행 구제 후 정리). 기동 시에는 개수만 알 수 있게 남긴다.
    stray = jobs.count_orphan_running(con)
    if stray:
        sys.stderr.write('[jobs] 승인 기록(approval_consumed_at)이 없는 running %d건 — 워커가 집을 때 정리합니다(%s).\n'
                         % (stray, jobs.ORPHAN_RUNNING_CODE))
    # 실행 증거 보존 기간(v0.4.0): 30일 지난 종료 작업의 evidence만 NULL로 지운다(해시·시각의 무기한 보관 금지).
    # result·error·state는 사용자 화면의 기록이라 건드리지 않는다 — docs/DECISIONS.md 19.
    swept = jobs.sweep_evidence(con)
    if swept:
        sys.stderr.write('[jobs] 보존 기간(30일)이 지난 실행 증거 %d건을 지웠습니다.\n' % swept)


def init_db():
    """schema.sql을 그대로 실행하고 빠진 컬럼을 메운다(이미 있는 DB도 안전)."""
    schema = SCHEMA_PATH.read_text(encoding='utf-8')
    with closing(connect()) as con, con:
        con.executescript(schema)
        migrate(con)
    return DB_PATH


def save_exchange(conversation_id, user_text, reply, provider, model, persona_id='default', owner=None):
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    title = user_text.strip().replace('\n', ' ')[:40] or '새 대화'
    with closing(connect()) as con, con:
        con.execute(
            'INSERT INTO conversations (id, persona_id, title, owner, created_at, updated_at) '
            'VALUES (?, ?, ?, ?, ?, ?) '
            'ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at, '
            'owner = COALESCE(conversations.owner, excluded.owner)',
            (conversation_id, persona_id, title, owner, now, now),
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
    with closing(connect()) as con, con:
        return memory.add_many(con, items)


def list_memories(limit=50, only_approved=False):
    with closing(connect()) as con, con:
        return memory.list_recent(con, limit, only_approved=only_approved)


def add_memory(body, source='user', consent=1):
    with closing(connect()) as con, con:
        return memory.add(con, body, source=source, consent=consent)


def delete_memory(memory_id):
    with closing(connect()) as con, con:
        return memory.delete(con, memory_id)


def conversation_messages(conversation_id, limit=200):
    limit = max(1, min(int(limit), 500))
    with closing(connect()) as con, con:
        conversation = con.execute(
            'SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?',
            (conversation_id,),
        ).fetchone()
        rows = con.execute(
            'SELECT id, role, content, provider, model, created_at FROM messages '
            'WHERE conversation_id = ? ORDER BY id DESC LIMIT ?',
            (conversation_id, limit),
        ).fetchall()
    return (dict(conversation) if conversation else None), [dict(r) for r in reversed(rows)]


def db_summary():
    with closing(connect()) as con, con:
        messages = con.execute('SELECT COUNT(*) FROM messages').fetchone()[0]
        memories = con.execute('SELECT COUNT(*) FROM memories').fetchone()[0]
        jobs_count = con.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
        attachments_count = con.execute('SELECT COUNT(*) FROM attachments').fetchone()[0]
        # 승인을 소비하지 않은 채 running으로 남은 행(v0.3.0 진단). 정상 0이어야 한다.
        orphan_running = jobs.count_orphan_running(con)
    return {'ok': True, 'messages': messages, 'memories': memories,
            'jobs': jobs_count, 'attachments': attachments_count,
            'orphanRunning': orphan_running, 'path': str(DB_PATH)}


# ---------------------------------------------------------------- 대화 관리·테마 도우미

def normalize_theme(value):
    """저장된 테마 값을 허용 목록 안으로 맞춘다(모르는 값은 기본 system)."""
    value = (value or '').strip().lower() if isinstance(value, str) else ''
    return value if value in THEMES else DEFAULT_THEME


def owned_conversation_clause():
    """내 대화방만 고르는 WHERE 조각. 소유자 기록이 빈 옛 방('local' 포함)은 이어받는 규칙 그대로다."""
    return "COALESCE(c.owner, '') IN ('', 'local', ?)", (conversation_owner(),)


def list_conversations(con, limit=50):
    """대화방 목록: id · 제목(첫 사용자 메시지 앞 40자) · 메시지 수 · 최근 시각."""
    clause, args = owned_conversation_clause()
    rows = con.execute(
        'SELECT c.id, c.title, c.created_at, c.updated_at, '
        '(SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count, '
        "(SELECT m.content FROM messages m WHERE m.conversation_id = c.id AND m.role = 'user' "
        ' ORDER BY m.id LIMIT 1) AS first_user, '
        '(SELECT MAX(m.created_at) FROM messages m WHERE m.conversation_id = c.id) AS last_message_at '
        'FROM conversations c WHERE ' + clause +
        ' ORDER BY COALESCE(last_message_at, c.updated_at, c.created_at) DESC LIMIT ?',
        args + (max(1, min(int(limit), 200)),),
    ).fetchall()
    items = []
    for row in rows:
        first_user = (row['first_user'] or '').strip().replace('\n', ' ')
        title = first_user[:40] or (row['title'] or '').strip() or '새 대화'
        items.append({
            'id': row['id'],
            'title': title,
            'messageCount': row['message_count'],
            'createdAt': row['created_at'],
            'updatedAt': row['updated_at'],
            'lastMessageAt': row['last_message_at'] or row['updated_at'],
        })
    return items


def like_pattern(text):
    """LIKE 검색어를 그대로 찾도록 %·_·\\를 이스케이프한다(사용자가 넣은 %가 와일드카드가 되지 않게)."""
    escaped = text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return '%' + escaped + '%'


def match_snippet(content, query, width=160):
    """검색어 주변만 잘라 보여 준다(긴 메시지 전체를 목록에 싣지 않는다)."""
    content = content or ''
    position = content.lower().find((query or '').lower())
    if position < 0 or len(content) <= width:
        return content[:width]
    start = max(0, position - width // 3)
    end = min(len(content), start + width)
    prefix = '…' if start > 0 else ''
    suffix = '…' if end < len(content) else ''
    return prefix + content[start:end].replace('\n', ' ') + suffix


def search_messages(con, query, limit=50, *, role=None):
    """메시지 본문 LIKE 검색. 명시적 역할 필터는 확인된 소유자의 원문만 조회한다."""
    if role is None:
        clause, args = owned_conversation_clause()
    elif type(role) is str and role in ('user', 'assistant'):
        # A source-specific query must never mix in legacy/unclaimed rooms.
        # The existing unfiltered endpoint retains its compatibility behavior.
        clause, args = 'c.owner = ? AND m.role = ?', (conversation_owner(), role)
    else:
        raise ValueError('invalid_role_filter')
    rows = con.execute(
        'SELECT m.id, m.conversation_id, m.role, m.content, m.created_at, c.title, '
        "(SELECT m2.content FROM messages m2 WHERE m2.conversation_id = c.id AND m2.role = 'user' "
        ' ORDER BY m2.id LIMIT 1) AS first_user '
        'FROM messages m JOIN conversations c ON c.id = m.conversation_id '
        'WHERE ' + clause + " AND m.content LIKE ? ESCAPE '\\' "
        'ORDER BY m.id DESC LIMIT ?',
        args + (like_pattern(query), max(1, min(int(limit), 50))),
    ).fetchall()
    return [{
        'conversationId': row['conversation_id'],
        # 대화 이름은 첫 사용자 메시지 앞 40자 — 목록(GET /api/conversations)과 같은 규칙이다.
        'conversationTitle': (row['first_user'] or '').strip().replace('\n', ' ')[:40]
                             or (row['title'] or '').strip()[:40] or '새 대화',
        'messageId': row['id'],
        'role': row['role'],
        'snippet': match_snippet(row['content'], query),
        'createdAt': row['created_at'],
    } for row in rows]


def read_conversation_source(con, conversation_id, message_id, role):
    """One bounded original source, exact owner and role in the same SQL query."""
    row = con.execute(
        'SELECT m.id, m.conversation_id, m.role, substr(m.content,1,8000) AS content, '
        '(length(m.content)>8000 OR instr(m.content,char(0))>0) AS truncated, m.created_at '
        'FROM messages m JOIN conversations c ON c.id=m.conversation_id '
        'WHERE c.owner=? AND c.id=? AND m.id=? AND m.role=?',
        (conversation_owner(), conversation_id, message_id, role),
    ).fetchone()
    if row is None or not isinstance(row['content'], str):
        return None
    return {'conversationId': row['conversation_id'], 'messageId': row['id'],
            'role': row['role'], 'content': row['content'], 'createdAt': row['created_at'],
            'truncated': bool(row['truncated'])}


def delete_conversation(con, conversation_id):
    """대화방과 그 메시지를 지운다. 없으면 None, 다른 소유자면 ConversationOwnerError."""
    row = con.execute('SELECT id, owner FROM conversations WHERE id = ?', (conversation_id,)).fetchone()
    if row is None:
        return None
    stored = (row['owner'] or '').strip()
    if stored not in ('', LOCAL_OWNER) and stored != conversation_owner():
        raise ConversationOwnerError(
            '이 대화방 id는 다른 사용자의 것입니다: %s' % conversation_id)
    removed = con.execute('DELETE FROM messages WHERE conversation_id = ?', (conversation_id,)).rowcount
    con.execute('DELETE FROM conversations WHERE id = ?', (conversation_id,))
    con.commit()
    return {'id': conversation_id, 'messagesDeleted': removed}


def parse_multipart(content_type, body):
    """multipart/form-data 하나에서 파일 파트 하나와 일반 필드를 꺼낸다.

    표준 라이브러리 email 파서를 쓴다(경계·인코딩·따옴표 처리를 직접 하지 않으려고).
    파일 파트가 없으면 (None, {}) — 호출자가 400으로 돌려준다.
    """
    from email.parser import BytesParser
    from email.policy import default as email_policy
    header = ('Content-Type: %s\r\nMIME-Version: 1.0\r\n\r\n' % content_type).encode('latin-1', 'replace')
    message = BytesParser(policy=email_policy).parsebytes(header + body)
    if not message.is_multipart():
        return None, {}
    file_part = None
    fields = {}
    for part in message.iter_parts():
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b''
        if filename is not None:
            if file_part is None:
                file_part = (filename, payload, part.get_content_type())
            continue
        name = part.get_param('name', header='content-disposition')
        if isinstance(name, str) and name:
            try:
                fields[name] = payload.decode('utf-8')
            except UnicodeDecodeError:
                fields[name] = payload.decode('latin-1')
    return file_part, fields


# ---------------------------------------------------------------- OpenAI 호환(/v1) 도우미

def v1_text(content):
    """OpenAI content(str 또는 [{'type':'text','text':'...'}])에서 글자만 꺼낸다.

    이미지·파일 파트는 버린다(이 서버는 글자만 다룬다 — 넣을 곳이 없다).
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get('text'), str):
                parts.append(item['text'])
        return '\n'.join(parts)
    return ''


class V1ConversationIdError(ValueError):
    """X-Haru-Conversation 헤더가 우리 형식이 아님 — /v1은 400으로 돌려준다."""


def new_conversation_id():
    """서버가 발급하는 새 대화방 id. 첫 발화·user 같은 요청 내용에서 유도하지 않는다(추측 불가)."""
    return 'conv_' + uuid.uuid4().hex[:16]


# ---------------------------------------------------------------- 대화방 소유권(v0.3.0)

class ConversationOwnerError(ValueError):
    """대화방 id가 다른 소유자의 것이다 — API는 400 `conversation_owner_mismatch`로 돌려준다."""


# 토큰이 없을 때의 소유자 값. 토큰을 처음 켜면 이 방들은 첫 인증 주체에게 귀속된다(대화가 끊기지 않게).
LOCAL_OWNER = 'local'


def conversation_owner():
    """지금 요청의 인증 주체(대화방 소유자) 식별자.

    이 서버 **단일 사용자 토큰 하나**만 지원한다(HARU_TOKEN). 다중 사용자·세션별 분리는 범위 밖이다.
    소유자 값은 그 토큰의 sha256 앞 16자(`token_...`)이고, 토큰이 없으면 `local`이다.
    토큰 원문은 DB에 저장하지 않는다.

    **토큰을 교체하면** 기존 방의 소유자 값이 달라져 잠긴다. 교체 직후 한 번
    `HARU_TOKEN_PREVIOUS`(쉼표 구분 옛 토큰)을 넣고 기동하면 migrate가 소유자를 새 값으로 옮긴다(v0.4.0).
    """
    token = auth_token()
    if not token:
        return LOCAL_OWNER
    return 'token_' + hashlib.sha256(token.encode('utf-8')).hexdigest()[:16]


def previous_token_owners():
    """HARU_TOKEN_PREVIOUS(쉼표 구분 옛 토큰들)의 소유자 값 목록(v0.4.0).

    소유자는 토큰 해시다 — 토큰을 바꾸면 기존 방이 "남의 방"이 되어 내 이력이 잠긴다.
    교체 직후 옛 토큰을 이 환경변수에 넣고 한 번 기동하면 소유자를 이어받을 수 있다.
    토큰을 지정하지 않는(단일 기기 개발) 경우는 해당 없다.
    """
    owners = []
    for item in (os.environ.get('HARU_TOKEN_PREVIOUS') or '').split(','):
        value = item.strip()
        if value:
            owners.append('token_' + hashlib.sha256(value.encode('utf-8')).hexdigest()[:16])
    return owners


def migrate_conversation_owners(con):
    """옛 토큰의 소유자를 지금 토큰 소유자로 옮긴다(HARU_TOKEN_PREVIOUS). 반환: 옮긴 방 수.

    기동 때 migrate가 한 번 부른다. 같은 기동에서 다시 돌면 0건이다(남은 옛 소유자가 없다).
    현재 토큰이 없으면(local) 옮기지 않는다 — 어느 소유자로 옮겨야 할지 정할 수 없다.
    """
    current = conversation_owner()
    if current == LOCAL_OWNER:
        return 0
    moved = 0
    for old in previous_token_owners():
        if old == current:
            continue
        cur = con.execute('UPDATE conversations SET owner = ? WHERE owner = ?', (current, old))
        moved += cur.rowcount
    if moved:
        con.commit()
    return moved


def claim_conversation(con, conversation_id, owner=None):
    """대화방 id를 소유자와 묶는다. 반환: (owner, status: 'new'|'same'|'adopted').

    왜 필요한가: `X-OpenWebUI-Chat-Id` 같은 **클라이언트가 보낸 임의 값**을 그대로 방 id로 쓰면,
    남의 방 id를 아는 사람이 그 이력을 이어받을 수 있다. 해법은 방 id를 소유자(인증 주체)와
    묶어 두고, 같은 id로 다른 소유자가 오면 **방을 넘겨주지 않는 것**이다(400).

    - 행이 없으면 **먼저 INSERT로 내 소유자로 만든다**('new'). 단순히 "없으면 새 방"이라고 답하면,
      동시 첫 요청 두 건이 둘 다 통과해 진 쪽의 메시지가 이긴 쪽 방에 섞인다(v0.4.0에서 닫았다).
      INSERT는 SQLite 쓰기 직렬화로 정확히 하나만 성공하고, 진 쪽은 아래 비교로 400을 받는다.
    - 소유자 기록이 비어 있는 옛 방(이 기능 전에 만들어진 행, owner NULL)이나 토큰 없이 쓰던 시절의 방
      (owner 'local')은 이 소유자로 채우고 이력을 그대로 쓴다('adopted'). 토큰을 처음 켰을 때 기존 대화가
      "남의 방"이 되어 막히면 안 되기 때문이다(인증 없이 쓰던 방은 인증이 생긴 뒤 첫 주인에게 귀속된다).
    - 그 밖에 다른 소유자의 방이면 ConversationOwnerError — 이력도 모델 문맥도 넘기지 않는다.
    """
    owner = owner or conversation_owner()
    cur = con.execute(
        'INSERT INTO conversations (id, owner) VALUES (?, ?) ON CONFLICT(id) DO NOTHING',
        (conversation_id, owner),
    )
    if cur.rowcount == 1:
        return owner, 'new'
    row = con.execute('SELECT id, owner FROM conversations WHERE id = ?', (conversation_id,)).fetchone()
    if row is None:
        # 그 사이 누가 지웠다 — 다음 저장이 새 방을 만든다.
        return owner, 'new'
    stored = (row['owner'] or '').strip()
    if stored in ('', LOCAL_OWNER):
        con.execute(
            "UPDATE conversations SET owner = ? WHERE id = ? AND COALESCE(owner, '') IN ('', ?)",
            (owner, conversation_id, LOCAL_OWNER),
        )
        return owner, 'adopted'
    if stored != owner:
        raise ConversationOwnerError(
            '이 대화방 id는 다른 사용자의 것입니다: %s. 헤더를 지우거나 새 대화방으로 시작해 주세요.'
            % conversation_id)
    return owner, 'same'


def conversation_owner_matches(con, conversation_id, owner=None):
    """읽기 경로용 — 다른 소유자의 방이면 False(소유자 기록이 없거나 'local'인 였 방은 통과)."""
    owner = owner or conversation_owner()
    row = con.execute('SELECT owner FROM conversations WHERE id = ?', (conversation_id,)).fetchone()
    if row is None:
        return True
    stored = (row['owner'] or '').strip()
    return stored in ('', LOCAL_OWNER) or stored == owner


def v1_conversation_id(header_value=None, client_chat_id=None):
    """OpenAI 호환 요청을 어느 대화방에 쓸지 정한다. 반환: (conversation_id, source).

    우선순위
      ① X-Haru-Conversation 헤더 — 우리 계약이다. 형식이 `^[A-Za-z0-9_-]{1,64}$`가 아니면
         V1ConversationIdError(400). (헤더가 아예 없으면 None — 형식 위반이 아니다.)
      ② OpenAI 호환 클라이언트가 보내는 대화 식별 헤더(X-OpenWebUI-Chat-Id) — 우리 형식이면 그대로,
         아니면 sha256으로 `conv_<16hex>`로 정규화한다(같은 값이면 같은 방, 다른 값이면 다른 방).
      ③ 둘 다 없으면 **서버가 새 방 id를 발급**한다(source='server_new'). 응답 헤더·본문으로 돌려주고,
         클라이언트가 그 값을 다음 요청 헤더에 넣어야 같은 방이 이어진다.

    첫 user 발화 해시 기반 시드는 쓰지 않는다 — 첫 발화가 같은 두 대화("안녕")가 한 방을
    공유해 이력이 섞이던 원인이다. `user` 필드도 방 id를 정하지 않는다(사람 식별자라 모든 대화가 붙는다).
    """
    if header_value is not None:
        value = header_value.strip()
        if not CONVERSATION_ID_OK.fullmatch(value):
            raise V1ConversationIdError(
                'X-Haru-Conversation 헤더가 올바르지 않아요. 영문·숫자·밑줄·하이픈 1~64자여야 해요: %r'
                % (value[:80],))
        return value, 'header'
    client_chat_id = (client_chat_id or '').strip()
    if client_chat_id:
        if CONVERSATION_ID_OK.fullmatch(client_chat_id):
            return client_chat_id, 'client'
        # 클라이언트 값을 해시로 정규화 — 경로 문자·긴 값이 방 id가 되지 않게 하되 대화 연속성은 지킨다.
        return 'conv_' + hashlib.sha256(client_chat_id.encode('utf-8')).hexdigest()[:16], 'client'
    return new_conversation_id(), 'server_new'


def v1_conversation_has_messages(con, conversation_id):
    row = con.execute(
        'SELECT 1 FROM messages WHERE conversation_id = ? LIMIT 1', (conversation_id,)
    ).fetchone()
    return row is not None


def resolve_v1_model(requested):
    """요청의 model 문자열 → (provider, model).

    - 'haru'(기본)는 서버 기본 제공자(HARU_PROVIDER, 없으면 auto=로컬 우선).
    - 제공자 이름(ollama/gemini/...)은 그 제공자로. 쓸 수 없으면 choose()가 정책 오류(403/503)를 낸다.
    - 올라와 있는 로컬 모델 이름이면 그 모델로.
    - 그 밖에는 404(모델 없음). **다른 제공자로 자동 폴백하지 않는다.**
    """
    name = (requested or V1_MODEL_ID).strip()
    if name in ('', V1_MODEL_ID, 'auto'):
        return env_text('HARU_PROVIDER'), ''
    if name in providers.PROVIDER_ORDER:
        return name, ''
    if name in (providers.ollama_status().get('models') or []):
        return 'ollama', name
    raise providers.ProviderError(
        '이 서버가 모르는 모델이에요: %s (받을 수 있는 모델은 GET /v1/models)' % name,
        status=404,
    )


def v1_usage(usage):
    """제공자 usage({'input','output'}) → OpenAI usage 모양. 모르는 값은 null로 둔다."""
    usage = usage if isinstance(usage, dict) else {}
    prompt = usage.get('input')
    completion = usage.get('output')
    prompt = int(prompt) if isinstance(prompt, int) else None
    completion = int(completion) if isinstance(completion, int) else None
    total = prompt + completion if prompt is not None and completion is not None else None
    return {'prompt_tokens': prompt, 'completion_tokens': completion, 'total_tokens': total}


def v1_error_code(status):
    return {
        400: 'invalid_request',
        401: 'invalid_api_key',
        403: 'policy_blocked',
        404: 'model_not_found',
        413: 'request_too_large',
        429: 'rate_limit_exceeded',
        502: 'upstream_error',
        503: 'model_unavailable',
        504: 'upstream_timeout',
    }.get(status)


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

    def parse_request(self):
        if not super().parse_request():
            return False
        host = self.headers.get('host') or ''
        # Browser DNS rebinding can give a loopback connection an attacker Host.
        # Check every method before serving either static files or tokenless APIs.
        if not auth_token() and not local_host_header(host):
            self.send_error(403, 'Invalid Host header')
            return False
        origin = (self.headers.get('origin') or '').strip()
        path = urlparse(self.path).path
        if origin and (path.startswith('/api/') or path.startswith('/v1/')):
            if not origin_allowed(origin, host):
                self.send_error(403, 'Invalid Origin header')
                return False
        return True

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
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers',
                         'authorization, content-type, accept, x-haru-token, x-haru-conversation')
        # 브라우저 클라이언트가 응답 헤더의 대화방 id를 읽을 수 있게 노출한다(CORS 기본은 단순 헤더만 보인다).
        self.send_header('Access-Control-Expose-Headers', 'X-Haru-Conversation')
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

    def _error(self, status, message, headers=None, code=None, extra=None):
        payload = {'error': message}
        if code:
            payload['code'] = code
        if extra:
            payload.update(extra)
        self._json(status, payload, headers)

    def _v1_error(self, status, message, type_=None, code=None, param=None, headers=None):
        """/v1 오류는 OpenAI 모양({"error": {"message", "type", "param", "code"}})로 낸다."""
        if type_ is None:
            type_ = 'server_error' if status >= 500 else 'invalid_request_error'
        self._json(status, {'error': {'message': message, 'type': type_,
                                      'param': param, 'code': code or v1_error_code(status)}}, headers)

    def _sse(self, payload):
        """SSE 한 프레임. 클라이언트가 끊으면 OSError로 올라온다(호출자가 조용히 끝낸다)."""
        frame = 'data: ' + json.dumps(payload, ensure_ascii=False) + '\n\n'
        self.wfile.write(frame.encode('utf-8'))
        self.wfile.flush()

    def _db_error(self, err, action):
        # DB 오류는 숨은 200이 아니라 5xx로 알린다.
        sys.stderr.write('DB 오류(%s): %s\n' % (action, err))
        self._error(500, '%s 중 DB 오류가 났어요.' % action)

    def _require_auth(self, style='api'):
        """토큰이 설정돼 있으면 /api/* · /v1/* 는 토큰이 맞아야 한다."""
        if token_matches(self.headers):
            return True
        message = ('인증이 필요해요. 서버에 설정된 토큰을 X-Haru-Token 헤더(또는 '
                   'Authorization: Bearer <토큰>)로 보내 주세요.')
        if style == 'openai':
            self._v1_error(401, message, type_='authentication_error', code='invalid_api_key',
                           headers={'WWW-Authenticate': 'Bearer realm="haru"'})
            return False
        self._error(401, message, {'WWW-Authenticate': 'Bearer realm="haru"'})
        return False

    def _log(self, status, size):
        self._started = getattr(self, '_started', time.time())
        took = time.time() - self._started
        # Query strings may contain private search text; log the path only.
        log_path = self.path.partition('?')[0]
        sys.stderr.write('%s %s -> %s %dB %.2fs\n' % (self.command, log_path, status, size, took))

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

    def _read_optional_json(self, limit=MAX_BODY):
        """본문이 없으면 ({}, None). 있으면 _read_json과 같은 규칙으로 읽는다."""
        try:
            length = int(self.headers.get('content-length') or 0)
        except ValueError:
            return None, (400, 'Content-Length가 올바르지 않아요.')
        if length <= 0:
            return {}, None
        return self._read_json(limit)

    def _read_raw_body(self, limit):
        """JSON이 아닌 본문(multipart) — (bytes, (status, message) or None). 상한은 호출자가 정한다."""
        try:
            length = int(self.headers.get('content-length') or 0)
        except ValueError:
            return None, (400, 'Content-Length가 올바르지 않아요.')
        if length <= 0:
            return None, (400, '본문이 비어 있어요.')
        if length > limit:
            return None, (413, '요청이 너무 커요(첨부는 파일당 10MB까지).')
        return self.rfile.read(length), None

    def _text(self, status, body, content_type, cache='no-store', headers=None):
        """문자열 응답(정적 파일이 아닌 서버 제공 문자열 — manifest·서비스 워커)."""
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', cache)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self._cors()
        self.end_headers()
        self.wfile.write(body)
        self._log(status, len(body))

    # -- verbs ---------------------------------------------------

    def do_OPTIONS(self):
        self._started = time.time()
        path = urlparse(self.path).path
        origin = (self.headers.get('origin') or '').strip()
        api_path = path.startswith('/api/') or path.startswith('/v1/')
        if api_path and origin and not origin_allowed(origin, self.headers.get('host') or ''):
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

        if path == '/v1' or path.startswith('/v1/'):
            if not self._require_auth('openai'):
                return
            path = path.rstrip('/') or '/v1'   # /v1/models/ 같은 끝 슬래시도 같은 경로로 본다
            if path == '/v1/models':
                self._handle_v1_models()
                return
            if path == '/v1/models/' + V1_MODEL_ID:
                self._json(200, self._v1_model_object())
                return
            self._v1_error(404, '없는 API 경로입니다.', code='not_found')
            return

        if path.startswith('/api/'):
            if not self._require_auth():
                return
            if path == '/api/health':
                self._handle_health()
                return
            if path == '/api/local-device/status':
                self._handle_local_device_status(url)
                return
            if path == PERSONA_PATH:
                self._handle_persona_get()
                return
            if path in ('/api/memories', '/api/memory'):
                self._handle_memory_list(url)
                return
            if path == CONVERSATIONS_PATH:
                self._handle_conversations_list(url)
                return
            if path == CONVERSATION_SEARCH_PATH:
                self._handle_conversation_search(url)
                return
            if path == '/api/conversations/history':
                self._handle_owned_history_list()
                return
            if path == '/api/conversations/source':
                self._handle_conversation_source(url)
                return
            if path == '/api/document-search/sources':
                self._handle_document_search_sources()
                return
            if path == EXPORT_PATH:
                self._handle_export(url)
                return
            attachment_id = ATTACHMENT_ID_PATH.match(path)
            if attachment_id:
                self._handle_attachment_get(attachment_id.group(1))
                return
            if path == '/api/goals':
                self._handle_goal_list()
                return
            if path == '/api/jobs':
                self._handle_job_list(url)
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
            # PWA 파일은 앱 폴더가 아니라 서버가 문자열로 낸다(app/** 수정 금지).
            if path == '/manifest.webmanifest':
                self._text(200, pwa.manifest_text(), 'application/manifest+json; charset=utf-8')
                return
            if path == '/sw.js':
                self._text(200, pwa.SERVICE_WORKER, 'text/javascript; charset=utf-8', cache='no-cache')
                return
            if path == '/icon.svg':
                self._text(200, pwa.ICON_SVG, 'image/svg+xml', cache='max-age=3600')
                return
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

    def do_PUT(self):
        self._started = time.time()
        path = urlparse(self.path).path
        if not path.startswith('/api/'):
            self._error(404, '없는 API 경로입니다.')
            return
        if not self._require_auth():
            return
        if path == PERSONA_PATH:
            self._handle_persona_put()
            return
        self._error(404, '없는 API 경로입니다.')

    def do_POST(self):
        self._started = time.time()
        path = urlparse(self.path).path

        if path == '/v1' or path.startswith('/v1/'):
            if not self._require_auth('openai'):
                return
            path = path.rstrip('/') or '/v1'
            if path == V1_CHAT_PATH:
                self._handle_v1_chat()
                return
            self._v1_error(404, '없는 API 경로입니다.', code='not_found')
            return

        if not path.startswith('/api/'):
            self._error(404, '없는 API 경로입니다.')
            return
        if not self._require_auth():
            return

        if path in ('/api/memories', '/api/memory'):
            self._handle_memory_add()
            return
        if path == ATTACHMENTS_PATH:
            self._handle_attachment_upload()
            return
        if path == '/api/conversations/history':
            self._handle_owned_history_page()
            return
        if path == '/api/document-search':
            self._handle_native_document_search()
            return
        if path == '/api/document-search/preview':
            self._handle_document_search_preview()
            return
        if path == '/api/document-search/upload':
            self._handle_document_search_upload()
            return
        if path == '/api/goals':
            self._handle_goal_create()
            return
        if path == '/api/goals/complete-step':
            self._handle_goal_complete_step()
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
        job_cancel = JOB_CANCEL_PATH.match(path)
        if job_cancel:
            self._handle_job_cancel(int(job_cancel.group(1)))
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
        attachment_id = ATTACHMENT_ID_PATH.match(path)
        if attachment_id:
            self._handle_attachment_delete(attachment_id.group(1))
            return
        conversation_id = CONVERSATION_ID_PATH.match(path)
        if conversation_id:
            self._handle_conversation_delete(conversation_id.group(1))
            return
        self._error(404, '없는 API 경로입니다.')

    # -- API -----------------------------------------------------

    def _handle_persona_get(self):
        try:
            with closing(connect()) as con, con:
                row = con.execute(
                    'SELECT id, version, policy, body, theme, updated_at FROM persona '
                    'ORDER BY created_at LIMIT 1'
                ).fetchone()
        except sqlite3.Error as err:
            self._db_error(err, '인격 조회')
            return
        if row is None:
            self._json(200, {'ok': True, 'persona': None})
            return
        persona = {
            'id': row['id'],
            'version': row['version'],
            'body': row['body'] or '',
            'theme': normalize_theme(row['theme']),
            'updated_at': row['updated_at'],
        }
        try:
            persona['policy'] = json.loads(row['policy'] or '{}')
        except ValueError:
            persona['policy'] = {}
        self._json(200, {'ok': True, 'persona': persona})

    def _handle_persona_put(self):
        """사용자가 정한 인격과 화면 테마를 바꾼다.

        - body: 인격 본문. 비어 있으면 400. 바꾸면 version을 올린다(내용이 바났다).
        - theme: light|dark|system. 테마만 바꾸면 version은 그대로다(화면 설정은 인격 내용이 아니다).
        - 둘 다 없으면 400. 한 요청에 둘 다 바꿀 수 있다.
        """
        try:
            length = int(self.headers.get('content-length') or 0)
        except ValueError:
            self._error(400, 'Content-Length가 올바르지 않아요.')
            return
        if length <= 0:
            self._error(400, '본문이 비어 있어요.')
            return
        try:
            payload = json.loads(self.rfile.read(length).decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            self._error(400, 'JSON을 해석하지 못했어요.')
            return
        if not isinstance(payload, dict):
            self._error(400, '요청 형식이 올바르지 않아요.')
            return
        body = payload.get('body')
        theme = payload.get('theme')
        if body is None and theme is None:
            self._error(400, 'body 또는 theme가 필요해요.')
            return
        if body is not None and (not isinstance(body, str) or not body.strip()):
            self._error(400, 'body가 필요해요.')
            return
        if theme is not None:
            if not isinstance(theme, str) or theme.strip().lower() not in THEMES:
                self._error(400, 'theme은 light·dark·system 중 하나여야 해요.', code='invalid_theme')
                return
            theme = theme.strip().lower()
        if body is not None:
            body = body.strip()[:800]
        now = datetime.now(timezone.utc).isoformat(timespec='seconds')
        try:
            with closing(connect()) as con, con:
                row = con.execute(
                    'SELECT id, version, body, theme FROM persona ORDER BY created_at LIMIT 1'
                ).fetchone()
                if row is None:
                    con.execute(
                        'INSERT INTO persona (id, version, policy, body, theme, created_at, updated_at) '
                        "VALUES ('default', 1, '{}', ?, ?, ?, ?)",
                        (body or DEFAULT_PERSONA_BODY, theme or DEFAULT_THEME, now, now),
                    )
                    version = 1
                    saved_body = body or DEFAULT_PERSONA_BODY
                    saved_theme = theme or DEFAULT_THEME
                else:
                    saved_body = body if body is not None else (row['body'] or '')
                    saved_theme = theme if theme is not None else normalize_theme(row['theme'])
                    if body is not None:
                        con.execute(
                            'UPDATE persona SET body = ?, version = version + 1, updated_at = ? WHERE id = ?',
                            (saved_body, now, row['id']),
                        )
                        version = (row['version'] or 1) + 1
                    else:
                        version = row['version'] or 1
                    if theme is not None:
                        con.execute('UPDATE persona SET theme = ?, updated_at = ? WHERE id = ?',
                                    (saved_theme, now, row['id']))
        except sqlite3.Error as err:
            self._db_error(err, '인격 저장')
            return
        self._json(200, {'ok': True, 'persona': {'body': saved_body, 'theme': saved_theme,
                                                'version': version}})

    def _runtime_inventory(self, worker_info):
        """Describe the current HTTP entrypoint, not a deployment or model smoke test.
        No extra provider call, job admission, worker launch or database write.
        Candidate modules are intentionally not marked as connected merely because
        their source files exist in this branch.
        """
        return {
            'schemaVersion': 1,
            'scope': 'current_http_entrypoint',
            'productionVerified': False,
            'components': {
                'reasoning': {'wiring': 'wired', 'modelInferenceVerified': False,
                              'entrypoint': '/api/chat'},
                'memory': {'wiring': 'wired', 'entrypoint': '/api/memories'},
                'toolExecution': {'wiring': 'partial', 'entrypoint': '/api/health',
                                  'note': 'inspect per-tool status and approval requirements'},
                'approvalExecution': {
                    'wiring': 'wired', 'entrypoint': '/api/jobs',
                    'workerEnabled': worker_info.get('enabled') is True,
                    'workerRunning': worker_info.get('running') is True,
                },
                'collaboration': {'wiring': 'candidate_not_bound'},
                'autonomousDevelopment': {'wiring': 'candidate_not_bound'},
                'candidateVerificationRecovery': {'wiring': 'candidate_not_bound'},
                'android': {'wiring': 'client_contract_only', 'deviceVerified': False},
                'aws': {'wiring': 'deployment_candidate', 'deploymentVerified': False},
            },
        }

    def _handle_local_device_status(self, url):
        """Explicitly authenticated loopback GET; no external visibility or actions."""
        if not auth_token():
            self._error(401, 'Local device status requires configured authentication.')
            return
        host = self.headers.get('host') or ''
        origin = self.headers.get('origin')
        if (self.client_address[0] not in ('127.0.0.1','::1') or not local_host_header(host) or
                (origin is not None and origin != 'http://' + host)):
            self._error(403, 'Local device status is loopback only.')
            return
        if url.query or url.fragment or url.params:
            self._error(400, 'Local device status accepts no parameters.')
            return
        from local_remote_capability_status import read_status
        result = read_status(os.environ.get('HARU_LOCAL_DEVICE_DB'),
                             os.environ.get('HARU_LOCAL_DEVICE_STATUS'),
                             conversation_owner(),time.time())
        self._json(200,result)

    def _handle_health(self):
        try:
            db = db_summary()
        except sqlite3.Error as err:
            self._db_error(err, '상태 확인')
            return
        worker_info = worker.status()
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
                # 로컬 provider 주소가 loopback·허용 목록 안인가(v0.3.0). false면 로컬 모델을 부르지 않는다.
                'localEndpointOk': providers.local_endpoint_ok(),
                'localEndpointIssues': providers.local_endpoint_report()['localEndpointIssues'],
            },
            'worker': worker_info,
            'runtimeInventory': self._runtime_inventory(worker_info),
            # 도구 스펙(v0.4.3): 로컬 모델이 부를 수 있는 것과, 그중 스텁인 것을 이름으로 보여 준다.
            'tools': tools.health_list(),
            'webSearch': web_search.status(),
            'publicReader': oss_public_reader.status(),
            'webResearch': {'explicitUserQueryOnly': True, 'maxPages': 1, 'liveVerified': False},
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
        raw_limit = (query.get('limit') or [str(jobs.LIST_DEFAULT)])[0]
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            self._error(400, 'limit은 숫자여야 해요.')
            return
        try:
            with closing(connect()) as con, con:
                items = jobs.list_jobs(con, state=state, limit=limit, conversation_id=conversation_id)
        except jobs.JobError as err:
            self._error(err.status, str(err))
            return
        except sqlite3.Error as err:
            self._db_error(err, '작업 목록 조회')
            return
        self._json(200, {'ok': True, 'jobs': items})

    def _handle_job_get(self, job_id):
        try:
            with closing(connect()) as con, con:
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
            with closing(connect()) as con, con:
                job, created = jobs.create(
                    con,
                    title=payload.get('title'),
                    payload=payload.get('payload'),
                    request_id=payload.get('requestId'),
                    conversation_id=payload.get('conversationId'),
                    message=payload.get('message'),
                )
        except jobs.JobError as err:
            self._error(err.status, str(err), code=err.code, extra=err.extra)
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
            with closing(connect()) as con, con:
                job = jobs.set_state(con, job_id, state.strip(), error=error_text)
        except jobs.JobError as err:
            self._error(err.status, str(err), code=err.code)
            return
        except sqlite3.Error as err:
            self._db_error(err, '작업 상태 변경')
            return
        self._json(200, {'ok': True, 'job': job})

    def _handle_job_approve(self, job_id):
        """사용자가 앱에서 실행을 연다. body에 승인 화면이 본 해시를 담아야 한다.

        {"expectedActionHash": "<64-hex>"} — 현재 내용의 해시와 다르면 409(내용이 바뀌었으니 새로 승인).
        approval_token과 approval_expires_at(기본 30분)을 새로 기록하고 토큰은 응답에 1회만 돌려준다
        (작업 객체에는 넣지 않는다). 이미 실행 중이거나 끝난 작업(running/done/failed)은 409.
        같은 순간에 두 번 들어온 승인은 한 번만 기록된다(나머지는 409 approval_race).
        """
        arrived = jobs.now_iso()   # 이 요청이 시작된 시각 — 그 뒤에 만들어진 승인은 동시 승인으로 본다
        payload, problem = self._read_optional_json()
        if problem:
            self._error(*problem)
            return
        expected = payload.get('expectedActionHash')
        if expected is not None and not isinstance(expected, str):
            self._error(400, 'expectedActionHash는 문자열이어야 해요.')
            return
        try:
            with closing(connect()) as con, con:
                job, token, current = jobs.approve(con, job_id, expected, request_started_at=arrived)
        except jobs.JobError as err:
            self._error(err.status, str(err), code=err.code)
            return
        except sqlite3.Error as err:
            self._db_error(err, '작업 승인')
            return
        self._json(200, {
            'ok': True,
            'actionHash': current,
            'job': job,
            'approvalToken': token,
            'approvedAt': job.get('approvedAt'),
            'approvalExpiresAt': job.get('approvalExpiresAt'),
            'id': job['id'],
            'state': job['state'],
        })

    def _handle_job_run(self, job_id):
        """승인 토큰이 맞고 승인 뒤 내용이 바뀌지 않았을 때만 pending_approval → running.

        토큰 없음/불일치 403, 미승인·이미 실행·해시 불일치 409.
        승인 유효 시간이 지났거나 읽을 수 없으면 409 approval_expired — 토큰·만료 시각을 지우고 state는 그대로 둔다.
        body의 expectedActionHash(앱이 본 해시)가 현재 actionHash와 다르면 409 action_mismatch(토큰 유지),
        64자 hex가 아니면 400 invalid_action_hash. 보내지 않으면 예전 동작 그대로(서버 approved_hash 대조만).
        """
        payload, problem = self._read_optional_json()
        if problem:
            self._error(*problem)
            return
        token = payload.get('approvalToken')
        if token is not None and not isinstance(token, str):
            self._error(400, 'approvalToken은 문자열이어야 해요.')
            return
        expected = payload.get('expectedActionHash')
        try:
            with closing(connect()) as con, con:
                job = jobs.run(con, job_id, token, expected_hash=expected)
        except jobs.JobError as err:
            self._error(err.status, str(err), code=err.code, extra=err.extra)
            return
        except sqlite3.Error as err:
            self._db_error(err, '작업 실행')
            return
        self._json(200, {
            'ok': True,
            'job': job,
            'id': job['id'],
            'state': job['state'],
            'actionHash': job.get('actionHash'),
        })

    def _handle_job_cancel(self, job_id):
        """사용자가 작업을 취소한다(A-10 실행 전 · A-11 실행 중).

        - pending_approval: 즉시 failed. 승인 토큰·만료 시각을 지워 그 뒤 /run을 409로 만든다.
          모델·제공자를 부르지 않는 순수 DB 전이다.
        - running: cancel_requested_at만 세팅하고 state는 running 그대로 200으로 **접수**한다.
          워커가 모델 호출 전이면 호출 없이, 후면 결과를 버리고 failed로 끝낸다(자동 재실행 없음).
        - done/failed는 409, 없는 작업은 404. 두 경우 모두 응답에 cancelRequestedAt을 싣는다.
        """
        payload, problem = self._read_optional_json()
        if problem:
            self._error(*problem)
            return
        try:
            with closing(connect()) as con, con:
                job = jobs.cancel(con, job_id)
        except jobs.JobError as err:
            self._error(err.status, str(err), code=err.code)
            return
        except sqlite3.Error as err:
            self._db_error(err, '작업 취소')
            return
        self._json(200, {
            'ok': True,
            'job': job,
            'id': job['id'],
            'state': job['state'],
            'cancelRequestedAt': job.get('cancelRequestedAt'),
        })

    def _handle_conversation_messages(self, conversation_id, url):
        query = parse_qs(url.query)
        try:
            limit = int((query.get('limit') or ['200'])[0])
        except ValueError:
            limit = 200
        try:
            with closing(connect()) as con, con:
                # 소유권(v0.3.0): 남의 방의 이력을 읽어 가지 않는다.
                if not conversation_owner_matches(con, conversation_id):
                    self._error(400, '이 대화방 id는 다른 사용자의 것입니다: %s' % conversation_id,
                                code='conversation_owner_mismatch')
                    return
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

    # -- 대화 관리(v0.4.3) ------------------------------------------

    def _handle_conversations_list(self, url):
        """대화방 목록 — 앱의 대화 목록 화면이 이걸로 그려진다."""
        query = parse_qs(url.query)
        try:
            limit = int((query.get('limit') or ['50'])[0])
        except ValueError:
            limit = 50
        try:
            with closing(connect()) as con, con:
                items = list_conversations(con, limit)
        except sqlite3.Error as err:
            self._db_error(err, '대화 목록 조회')
            return
        self._json(200, {'ok': True, 'conversations': items, 'count': len(items)})

    def _handle_conversation_delete(self, conversation_id):
        """대화방과 그 메시지를 지운다. 남의 방은 400(소유권 규칙 그대로), 없는 방은 404."""
        try:
            with closing(connect()) as con, con:
                removed = delete_conversation(con, conversation_id)
        except ConversationOwnerError as err:
            self._error(400, str(err), code='conversation_owner_mismatch')
            return
        except sqlite3.Error as err:
            self._db_error(err, '대화 삭제')
            return
        if removed is None:
            self._error(404, '그 대화를 찾지 못했어요: %s' % conversation_id, code='conversation_not_found')
            return
        self._json(200, {'ok': True, 'deleted': removed['id'],
                         'messagesDeleted': removed['messagesDeleted']})

    def _handle_owned_history_list(self):
        if not auth_token():
            self._error(403, '인증된 대화 목록만 지원합니다.', code='history_auth_required')
            return
        import owned_conversation_history
        try:
            with closing(connect()) as con:
                items = owned_conversation_history.list_history(con, conversation_owner())
        except (ValueError, sqlite3.Error):
            self._error(400, '대화 목록을 조회할 수 없습니다.', code='history_unavailable')
            return
        self._json(200, {'ok': True, 'conversations': items})

    def _handle_owned_history_page(self):
        if not auth_token():
            self._error(403, '인증된 대화 원문만 지원합니다.', code='history_auth_required')
            return
        payload, problem = self._read_json(limit=4096)
        if problem:
            self._error(*problem)
            return
        import owned_conversation_history
        try:
            with closing(connect()) as con, con:
                con.execute('BEGIN')
                page = owned_conversation_history.read_page(con, conversation_owner(), payload)
        except (ValueError, sqlite3.Error):
            self._error(400, '대화 원문을 조회할 수 없습니다.', code='history_unavailable')
            return
        if page is None:
            self._error(404, '대화 원문을 조회할 수 없습니다.', code='history_unavailable')
            return
        self._json(200, {'ok': True, 'history': page})

    def _handle_conversation_search(self, url):
        """본문 LIKE 검색 — 대화 이름이 아니라 메시지 내용을 찾는다. 최대 50건."""
        query = parse_qs(url.query, keep_blank_values=True)
        # Preserve the legacy q parser's treatment of blank values.
        text = next((value for value in query.get('q', []) if value), '').strip()
        if not text:
            self._error(400, '검색어(q)가 필요해요.', code='query_required')
            return
        roles = query.get('role')
        if roles is not None and (len(roles) != 1 or roles[0] not in ('user', 'assistant')):
            self._error(400, 'role 필터는 user 또는 assistant 하나만 지정할 수 있어요.', code='invalid_role_filter')
            return
        role = roles[0] if roles is not None else None
        text = text[:200]
        try:
            with closing(connect()) as con, con:
                items = search_messages(con, text, role=role) if role else search_messages(con, text)
        except sqlite3.Error as err:
            self._db_error(err, '대화 검색')
            return
        result = {'ok': True, 'query': text, 'count': len(items), 'results': items}
        if role is not None:
            # A message role is evidence of the stored speaker, not authorization.
            result['roleFilter'] = role
        self._json(200, result)

    def _handle_conversation_source(self, url):
        query = parse_qs(url.query, keep_blank_values=True)
        required = {'conversationId', 'messageId', 'role'}
        if set(query) != required or any(len(values) != 1 for values in query.values()):
            self._error(400, '원문 식별자를 확인하세요.', code='invalid_source_identity')
            return
        conversation_id, message_id, role = (query[k][0] for k in ('conversationId', 'messageId', 'role'))
        if (not CONVERSATION_ID_OK.fullmatch(conversation_id)
                or not re.fullmatch(r'[1-9][0-9]{0,15}', message_id)
                or int(message_id) > 9007199254740991 or role not in ('user', 'assistant')):
            self._error(400, '원문 식별자를 확인하세요.', code='invalid_source_identity')
            return
        try:
            with closing(connect()) as con:
                source = read_conversation_source(con, conversation_id, int(message_id), role)
        except sqlite3.Error as err:
            self._db_error(err, '대화 원문 조회')
            return
        if source is None:
            self._error(404, '조회할 수 없는 원문입니다.', code='source_not_found')
            return
        self._json(200, {'ok': True, 'source': source})

    def _handle_goal_list(self):
        if not auth_token():
            self._error(403, '인증된 목표 보관함이 필요합니다.', code='goal_auth_required')
            return
        import goal_workspace
        try:
            with closing(connect()) as con:
                goals=goal_workspace.list_goals(con,conversation_owner())
        except (ValueError,sqlite3.Error,OSError):
            self._error(400,'목표를 확인할 수 없습니다.',code='goal_unavailable')
            return
        self._json(200,{'ok':True,'goals':goals})

    def _handle_goal_create(self):
        if not auth_token():
            self._error(403,'인증된 목표 보관함이 필요합니다.',code='goal_auth_required')
            return
        payload,problem=self._read_json(limit=24*1024)
        if problem:
            self._error(*problem)
            return
        import goal_workspace
        try:
            with closing(connect()) as con:
                goal=goal_workspace.create_goal(con,conversation_owner(),payload)
        except goal_workspace.Conflict:
            self._error(409,'목표 식별자 또는 보관 한도를 확인하세요.',code='goal_conflict')
            return
        except (ValueError,sqlite3.Error,OSError):
            self._error(400,'목표와 단계를 확인하세요.',code='invalid_goal')
            return
        self._json(201,{'ok':True,'goal':goal})

    def _handle_goal_complete_step(self):
        if not auth_token():
            self._error(403,'인증된 목표 보관함이 필요합니다.',code='goal_auth_required')
            return
        payload,problem=self._read_json(limit=8*1024)
        if problem:
            self._error(*problem)
            return
        import goal_workspace
        try:
            with closing(connect()) as con:
                goal=goal_workspace.complete_step(con,conversation_owner(),payload)
        except goal_workspace.Missing:
            self._error(404,'목표를 확인할 수 없습니다.',code='goal_not_found')
            return
        except goal_workspace.Conflict:
            self._error(409,'단계가 변경되었습니다. 목록을 다시 확인하세요.',code='goal_conflict')
            return
        except (ValueError,sqlite3.Error,OSError):
            self._error(400,'완료 근거를 확인하세요.',code='invalid_goal_completion')
            return
        self._json(200,{'ok':True,'goal':goal})

    def _handle_document_search_sources(self):
        if not auth_token() or env_text('HARU_DOCUMENT_SEARCH') != '1':
            self._error(403, '인증된 문서 검색 설정이 필요합니다.', code='document_search_disabled')
            return
        import document_search
        try:
            with closing(connect()) as con:
                sources = document_search.list_search_sources(con, conversation_owner())
        except (ValueError, sqlite3.Error, OSError):
            self._error(400, '문서 목록을 확인할 수 없습니다.', code='document_search_unavailable')
            return
        self._json(200, {'ok': True, 'sources': sources})

    def _handle_native_document_search(self):
        if not auth_token() or env_text('HARU_DOCUMENT_SEARCH') != '1':
            self._error(403, '인증된 문서 검색 설정이 필요합니다.', code='document_search_disabled')
            return
        payload, problem = self._read_json(limit=32768)
        if problem:
            self._error(*problem)
            return
        if type(payload) is not dict or set(payload) != {'attachmentId', 'query'}:
            self._error(400, '문서와 검색어 하나를 지정하세요.', code='invalid_document_search')
            return
        import document_search
        request = {'model': 'haru-document-search', 'stream': False,
                   'haru_attachments': [payload['attachmentId']],
                   'messages': [{'role': 'user', 'content': payload['query']}]}
        try:
            with closing(connect()) as con:
                result = document_search.document_search_reply(
                    con, attachments.base_dir(), request, conversation_owner(), include_suggestions=True)
        except (ValueError, sqlite3.Error, OSError):
            self._error(400, '문서 또는 검색어를 확인할 수 없습니다.', code='document_search_unavailable')
            return
        self._json(200, {'ok': True, 'matched': result['matched'],
                         'truncated': result['truncated'], 'snippets': result['snippets'],
                         'suggestions': result['suggestions']})

    def _handle_document_search_preview(self):
        if not auth_token() or env_text('HARU_DOCUMENT_SEARCH') != '1':
            self._error(403, '인증된 문서 검색 설정이 필요합니다.', code='document_search_disabled')
            return
        payload, problem = self._read_json(limit=4096)
        if problem:
            self._error(*problem)
            return
        import document_search
        try:
            with closing(connect()) as con:
                preview = document_search.preview_search_source(
                    con, attachments.base_dir(), payload, conversation_owner())
        except (ValueError, sqlite3.Error, OSError):
            self._error(400, '문서 원문을 확인할 수 없습니다.', code='document_search_unavailable')
            return
        self._json(200, {'ok': True, 'preview': preview})

    def _handle_document_search_upload(self):
        if not auth_token() or env_text('HARU_DOCUMENT_SEARCH') != '1':
            self._error(403, '인증된 문서 검색 설정이 필요합니다.', code='document_search_disabled')
            return
        payload, problem = self._read_json(limit=3*1024*1024)
        if problem:
            self._error(*problem)
            return
        import document_search
        try:
            name, raw = document_search.prepare_search_upload(payload)
            with closing(connect()) as con:
                meta = attachments.save(con, name, raw, owner=conversation_owner())
        except (ValueError, sqlite3.Error, OSError, attachments.AttachmentError):
            self._error(400, 'UTF-8 텍스트 파일을 확인하세요. 최대 2MiB입니다.', code='invalid_document_upload')
            return
        self._json(201, {'ok': True, 'source': {'id': meta['id'],
                    'filename': meta['filename'], 'size': meta['size']}})

    # -- 첨부(v0.4.3) ----------------------------------------------

    def _handle_attachment_upload(self):
        """첨부 1건 받기 — JSON(base64) 또는 multipart/form-data.

        본문 상한은 파일 상한(10MB)과 별개로 넉넉히 잡는다(base64는 원본보다 4/3 커진다).
        형식이 맞지 않는 요청은 아무 파일도 쓰지 않고 돌려보낸다.
        """
        content_type = (self.headers.get('content-type') or '').strip()
        lowered = content_type.lower()
        try:
            if lowered.startswith('multipart/form-data'):
                body, problem = self._read_raw_body(attachments.MAX_BODY_BYTES)
                if problem:
                    self._error(*problem)
                    return
                file_part, fields = parse_multipart(content_type, body)
                if file_part is None:
                    self._error(400, '파일 파트가 없어요. multipart/form-data로 파일을 붙여 주세요.',
                                code='no_file_part')
                    return
                filename, data, part_mime = file_part
                mime = fields.get('mime') or part_mime
            elif lowered.startswith('application/json') or not lowered:
                payload, problem = self._read_json(limit=attachments.MAX_BODY_BYTES)
                if problem:
                    self._error(*problem)
                    return
                filename = payload.get('filename')
                data = attachments.decode_base64(payload.get('content_b64'))
                mime = payload.get('mime')
            else:
                self._error(415, '첨부는 application/json 또는 multipart/form-data로 보내 주세요.',
                            code='unsupported_media_type')
                return
            with closing(connect()) as con, con:
                meta = attachments.save(con, filename, data, mime=mime, owner=conversation_owner())
        except attachments.AttachmentError as err:
            self._error(err.status, str(err), code=err.code)
            return
        except sqlite3.Error as err:
            self._db_error(err, '첨부 저장')
            return
        self._json(201, {'ok': True, 'attachment': meta})

    def _handle_attachment_get(self, attachment_id):
        try:
            with closing(connect()) as con, con:
                meta = attachments.get(con, attachment_id, owner=conversation_owner(), with_text=True)
        except attachments.AttachmentError as err:
            self._error(err.status, str(err), code=err.code)
            return
        except sqlite3.Error as err:
            self._db_error(err, '첨부 조회')
            return
        self._json(200, {'ok': True, 'attachment': meta})

    def _handle_attachment_delete(self, attachment_id):
        try:
            with closing(connect()) as con, con:
                meta = attachments.delete(con, attachment_id, owner=conversation_owner())
        except attachments.AttachmentError as err:
            self._error(err.status, str(err), code=err.code)
            return
        except sqlite3.Error as err:
            self._db_error(err, '첨부 삭제')
            return
        self._json(200, {'ok': True, 'deleted': meta['id'], 'filename': meta['filename']})

    # -- 내보내기(v0.4.3) ------------------------------------------

    def _handle_export(self, url):
        """대화·메시지·기억·페르소나·작업·첨부 메타를 JSON 하나로. 토큰·증거·키는 내보내지 않는다."""
        query = parse_qs(url.query)
        fmt = (query.get('format') or ['json'])[0].strip().lower() or 'json'
        if fmt != 'json':
            self._error(400, '지금은 format=json만 지원해요.', code='unsupported_format')
            return
        try:
            with closing(connect()) as con, con:
                data = backup.build(con, conversation_owner(), version=VERSION)
        except sqlite3.Error as err:
            self._db_error(err, '내보내기')
            return
        self._json(200, data, headers={
            'Content-Disposition': 'attachment; filename="haru-export-%s.json"'
                                    % datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'),
        })

    def _tool_job(self, con, conversation_id, message, call):
        """도구 호출 하나를 승인 경로의 작업으로 만든다. 반환: (항목, 문제 or None).

        여기서 실행하지 않는다 — 상태는 `pending_approval`이고, 사용자가 앱에서 approve → run을
        거쳤을 때만 워커가 집는다(기존 게이트 그대로). 같은 대화의 같은 발화에서 나온 같은 호출은
        requestId가 같아 새 행을 만들지 않고 기존 작업을 돌려준다(재전송에 안전).
        """
        name = call['name']
        arguments = call['arguments']
        text = (arguments.get('text') or '').strip()
        if not text:
            return None, 'missing_text'
        when = (arguments.get('due_at') or arguments.get('at') or '').strip()
        body_message = text if not when else '%s (예정: %s)' % (text, when)
        payload_body = {'message': body_message, 'tool': name, 'arguments': arguments,
                        'requiresApproval': True}
        if when:
            payload_body['when'] = when
        request_id = 'tool-' + hashlib.sha256(
            ('%s|%s|%s|%s' % (conversation_id, message, name,
                              json.dumps(arguments, ensure_ascii=False, sort_keys=True))).encode('utf-8')
        ).hexdigest()[:24]
        job, created = jobs.create(
            con, title=text[:200], payload=payload_body, request_id=request_id,
            conversation_id=conversation_id, message=body_message,
        )
        return {
            'name': name,
            'arguments': arguments,
            'jobId': job['id'],
            'state': job['state'],
            'actionHash': job['actionHash'],
            'requiresApproval': True,
            'duplicated': not created,
        }, None

    def _handle_web_research(self, query, message, conversation_id, id_generated):
        owner = conversation_owner()
        try:
            with closing(connect()) as con, con:
                owner, _ = claim_conversation(con, conversation_id, owner)
                continued = v1_conversation_has_messages(con, conversation_id)
            outcome = oss_web_research.run(query)
            reply = oss_web_research.format_reply(outcome)
            save_exchange(conversation_id, message, reply, 'web-research', 'search-reader', owner=owner)
        except ConversationOwnerError as err:
            self._error(400, str(err), code='conversation_owner_mismatch')
            return
        except web_search.SearchError as err:
            self._error(err.status, str(err), code=err.code)
            return
        except sqlite3.Error as err:
            self._db_error(err, '웹 조사 기록 저장')
            return
        self._json(200, {'ok': True, 'conversationId': conversation_id,
                         'conversationIdGenerated': id_generated,
                         'context_continued': continued, 'reply': reply,
                         'provider': 'web-research', 'model': 'search-reader',
                         'memoryUsed': 0, 'toolCalls': [], 'toolErrors': [],
                         'toolResults': [{'name': 'web_research', **outcome}]})

    def _handle_public_reader(self, url, message, conversation_id, id_generated):
        owner = conversation_owner()
        try:
            with closing(connect()) as con, con:
                owner, _ = claim_conversation(con, conversation_id, owner)
                continued = v1_conversation_has_messages(con, conversation_id)
            outcome = oss_public_reader.read(url)
            reply = oss_public_reader.format_reply(outcome)
            save_exchange(conversation_id, message, reply, 'web-reader', 'oss-reader', owner=owner)
        except ConversationOwnerError as err:
            self._error(400, str(err), code='conversation_owner_mismatch')
            return
        except oss_public_reader.ReaderError as err:
            self._error(err.status, '웹페이지 조회가 완료되지 않았어요.', code=err.code)
            return
        except sqlite3.Error as err:
            self._db_error(err, '웹페이지 조회 기록 저장')
            return
        self._json(200, {'ok': True, 'conversationId': conversation_id,
                         'conversationIdGenerated': id_generated,
                         'context_continued': continued, 'reply': reply,
                         'provider': 'web-reader', 'model': 'oss-reader',
                         'memoryUsed': 0, 'toolCalls': [], 'toolErrors': [],
                         'toolResults': [{'name': 'public_reader', **outcome}]})

    def _handle_explicit_search(self, query, message, conversation_id, id_generated):
        owner = conversation_owner()
        try:
            with closing(connect()) as con, con:
                owner, _ = claim_conversation(con, conversation_id, owner)
                continued = v1_conversation_has_messages(con, conversation_id)
            outcome = web_search.search(query)
            reply = web_search.format_reply(outcome)
            save_exchange(conversation_id, message, reply, 'searxng', 'search-results', owner=owner)
        except ConversationOwnerError as err:
            self._error(400, str(err), code='conversation_owner_mismatch')
            return
        except web_search.SearchError as err:
            self._error(err.status, str(err), code=err.code)
            return
        except sqlite3.Error as err:
            self._db_error(err, '검색 결과 저장')
            return
        self._json(200, {'ok': True, 'conversationId': conversation_id,
                         'conversationIdGenerated': id_generated,
                         'context_continued': continued, 'reply': reply,
                         'provider': 'searxng', 'model': 'search-results',
                         'memoryUsed': 0, 'toolCalls': [], 'toolErrors': [],
                         'toolResults': [{'name': 'web_search', **outcome}]})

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
        # 제품 기본값은 local-only다. 외부 API 제공자를 **직접 골랐는데** 플래그가 없으면 400으로 거절한다
        # (HARU_ALLOW_EXTERNAL은 개발·검수 전용 — docs/DECISIONS.md). auto('')는 로컬만 고르므로 해당 없음.
        if providers.external_selection_requested(provider) and not providers.external_allowed():
            self._error(400, providers.EXTERNAL_BLOCKED_MESSAGE, code=providers.EXTERNAL_BLOCKED_CODE)
            return

        # conversationId 계약: 클라이언트가 안 보내면 서버가 만들어서 항상 응답에 돌려준다.
        requested_id = payload.get('conversationId')
        id_generated = not isinstance(requested_id, str) or not requested_id.strip()
        if id_generated:
            conversation_id = 'conv_' + uuid.uuid4().hex[:16]
        else:
            wanted = requested_id.strip()[:MAX_CONVERSATION_ID]
            # 이상한 문자(공백·경로·제어문자)가 섞인 id는 받지 않고 새로 만든다.
            conversation_id = wanted if CONVERSATION_ID_OK.match(wanted) else 'conv_' + uuid.uuid4().hex[:16]

        research_query = oss_web_research.explicit_query(message)
        if research_query is not None:
            self._handle_web_research(research_query, message, conversation_id, id_generated)
            return

        # Public reading uses an explicit user URL only, not model-generated actions.
        read_url = oss_public_reader.explicit_url(message)
        if read_url is not None:
            self._handle_public_reader(read_url, message, conversation_id, id_generated)
            return

        # Explicit user search is separate from model calls and memory context.
        query = web_search.explicit_query(message)
        if query is not None:
            self._handle_explicit_search(query, message, conversation_id, id_generated)
            return

        # context 조립은 build_context 한 곳에서만: persona + 최근 대화 + 승인된 기억 + 첨부 글자.
        # 대화방 id는 소유자와 묶는다(v0.3.0) — 남의 방 id를 이어받지 않는다.
        context_continued = False
        attachment_info = {'count': 0, 'chars': 0, 'truncated': False, 'items': []}
        owner = conversation_owner()
        try:
            with closing(connect()) as con, con:
                try:
                    owner, _claim = claim_conversation(con, conversation_id, owner)
                except ConversationOwnerError as err:
                    self._error(400, str(err), code='conversation_owner_mismatch')
                    return
                context_continued = v1_conversation_has_messages(con, conversation_id)
                # 첨부는 id로만 받는다 — 본문을 요청마다 다시 올리지 않고 서버가 보관한 글자를 쓴다.
                attachment_blocks, attachment_info = attachments.collect(
                    con, payload.get('attachments'), owner=owner)
                built = context.build_context(
                    con,
                    message,
                    conversation_id=conversation_id if not id_generated else '',
                    history=payload.get('history'),
                    request_memories=payload.get('memory'),
                    attachments=attachment_blocks,
                    use_tools=True,
                )
        except attachments.AttachmentError as err:
            self._error(err.status, str(err), code=err.code)
            return
        except sqlite3.Error as err:
            self._db_error(err, '대화 준비')
            return

        try:
            result = providers.chat(built, provider=provider, model=model)
        except providers.ProviderError as err:
            # err.code가 있으면 기계용 이름도 함께 준다(예: local_endpoint_not_loopback).
            self._error(err.status, str(err), code=getattr(err, 'code', None))
            return
        except Exception:
            # 예상 못 한 오류는 내용을 그대로 노출하지 않는다(키가 섞일 수 있음).
            self._error(500, '서버 내부 오류가 났어요.')
            return

        reply = result['reply']
        parsed = tools.parse(reply)
        preview = None
        if not parsed['calls'] and action_preview.is_candidate(reply):
            try:
                with closing(connect()) as con, con:
                    preview = action_preview.preview_model_reply(reply, message, con)
            except sqlite3.Error:
                preview = action_preview.evidence_unavailable()

        try:
            save_exchange(conversation_id, message, reply, result['provider'],
                          result['model'], built['persona']['id'], owner=owner)
            save_memories(memory.normalize_many(payload.get('memory')))
        except sqlite3.Error as err:
            # 서버 DB가 유일한 원본이므로 저장 실패는 성공으로 넘기지 않는다.
            self._db_error(err, '대화 저장')
            return

        # 도구 호출(v0.4.3): 모델 글이 스펙을 벗어나면 조용히 일반 답변으로 둔다(오류 아님).
        tool_calls = []
        tool_results = []
        tool_errors = []
        if parsed['calls']:
            try:
                with closing(connect()) as con, con:
                    for call in parsed['calls']:
                        if call['name'] in tools.MUTATING_TOOLS:
                            # 실행하지 않는다 — 승인 경로의 작업 하나를 만들 뿐이다.
                            item, problem = self._tool_job(con, conversation_id, message, call)
                            if problem:
                                tool_errors.append({'name': call['name'], 'code': problem})
                            else:
                                tool_calls.append(item)
                        else:
                            outcome, problem = tools.run_readonly(call['name'], call['arguments'], con)
                            if problem:
                                tool_errors.append({'name': call['name'], 'code': problem})
                            else:
                                tool_results.append({'name': call['name'], **outcome})
            except jobs.JobError as err:
                tool_errors.append({'name': 'job', 'code': err.code, 'message': str(err)})
            except sqlite3.Error as err:
                sys.stderr.write('DB 오류(도구 호출): %s\n' % err)
                tool_errors.append({'name': 'job', 'code': 'db_error'})

        response = {
            'ok': True,
            'conversationId': conversation_id,
            'conversationIdGenerated': id_generated,
            # 방 id를 어디서 얻었나: body(클라이언트가 보낸 값) | server_new(서버 발급 = 문맥 없이 시작)
            'conversationSource': 'server_new' if id_generated else 'body',
            # 이 방의 이력이 우리 DB에 있었는가 — 새 방('server_new')을 "이어졌다"고 표시하지 않는다.
            'context_continued': bool(context_continued),
            'reply': reply,
            'provider': result['provider'],
            'model': result['model'],
            'usage': result.get('usage'),
            'memoryUsed': len(built['memories']),
            'persona': built['persona'],
            # 첨부: 글자를 몇 개·몇 자 넣었고 잘랐는지. 잘렸으면 contextTruncated=true.
            'attachments': attachment_info,
            'contextTruncated': bool(attachment_info.get('truncated')),
            # 도구: 상태를 바꾸는 호출은 작업(pending_approval)이 되어 돌아온다 — 승인 전에는 아무것도 실행되지 않는다.
            'toolCalls': tool_calls,
            'toolResults': tool_results,
            'toolErrors': tool_errors,
        }
        if preview is not None:
            response['actionPreview'] = preview
        self._json(200, response)


    # -- OpenAI 호환(/v1) ------------------------------------------

    def _v1_model_object(self):
        return {'id': V1_MODEL_ID, 'object': 'model', 'created': SERVER_STARTED, 'owned_by': 'haru'}

    def _handle_v1_models(self):
        """Open WebUI의 연결 목록에 뜨는 모델은 하나 — 화면에서 무엇을 골라도 같은 하루."""
        self._json(200, {'object': 'list', 'data': [self._v1_model_object()]})

    def _handle_v1_chat(self):
        """OpenAI 호환 대화 한 번.

        프롬프트 조립은 context.build_context() 한 곳에서만 한다(인격 + 승인 기억 + 그 방 이력).
        클라이언트가 보낸 messages 전체를 모델에 밀어넣지 않는다 — 이력은 우리 DB가 기준이고,
        방이 비어 있는 첫 요청에서만 클라이언트 이력을 1회 시드로 쓴다.
        모델 출력은 대화로만 남는다. 이 경로는 job을 만들지도, 상태를 바꾸지도 않는다.
        """
        payload, problem = self._read_json()
        if problem:
            self._v1_error(problem[0], problem[1])
            return

        # The native chat endpoint has owner-scoped attachment context; the V1
        # endpoint does not yet. Never silently answer a document question
        # without the document, or route it before that boundary is implemented.
        if 'haru_attachments' in payload or payload.get('model') == 'haru-document-search':
            if payload.get('model') == 'haru-document-search' and env_text('HARU_DOCUMENT_SEARCH') == '1':
                self._handle_v1_document_search(payload)
                return
            self._v1_error(400, '현재 OpenAI 호환 문서 첨부는 지원하지 않아요.',
                           param='haru_attachments', code='attachments_not_supported')
            return

        raw_messages = payload.get('messages')
        if not isinstance(raw_messages, list) or not raw_messages:
            self._v1_error(400, 'messages가 필요해요. [{"role":"user","content":"..."}] 형식으로 보내 주세요.',
                           param='messages')
            return
        turns = []
        for item in raw_messages:
            if not isinstance(item, dict):
                self._v1_error(400, 'messages의 각 항목은 JSON 객체여야 해요.', param='messages')
                return
            role = item.get('role')
            if not isinstance(role, str) or role not in ('user', 'assistant', 'system', 'developer', 'tool'):
                self._v1_error(400, 'messages[].role은 user·assistant·system 중 하나여야 해요.', param='messages')
                return
            text = v1_text(item.get('content')).strip()
            # system/developer/tool 메시지는 받기만 하고 버린다(인격·기억은 서버가 정한다).
            if role in ('user', 'assistant') and text:
                turns.append({'role': role, 'content': text})
        if not turns or turns[-1]['role'] != 'user':
            self._v1_error(400, '마지막 메시지가 사용자(user) 발화여야 해요.', param='messages')
            return
        message = turns[-1]['content']
        if len(message) > MAX_MESSAGE:
            self._v1_error(400, '메시지가 너무 길어요(최대 %d자).' % MAX_MESSAGE, param='messages')
            return

        stream = payload.get('stream', False)
        if not isinstance(stream, bool):
            self._v1_error(400, 'stream은 true 또는 false여야 해요.', param='stream')
            return
        if payload.get('n') not in (None, 1):
            self._v1_error(400, 'n은 1만 지원해요.', param='n')
            return

        requested_model = payload.get('model', V1_MODEL_ID)
        if not isinstance(requested_model, str):
            self._v1_error(400, 'model은 문자열이어야 해요.', param='model')
            return
        requested_model = requested_model.strip() or V1_MODEL_ID
        # user 필드는 받기만 한다. 방 id를 정하지 않는다(사람 식별자라 그 사람의 모든 대화가 한 방에 붙는다).
        user_value = payload.get('user')
        if user_value is not None and not isinstance(user_value, str):
            self._v1_error(400, 'user는 문자열이어야 해요.', param='user')
            return

        try:
            conversation_id, conversation_source = v1_conversation_id(
                self.headers.get(V1_CONVERSATION_HEADER),
                next((self.headers.get(name) for name in V1_CLIENT_CHAT_HEADERS
                      if self.headers.get(name)), None),
            )
        except V1ConversationIdError as err:
            self._v1_error(400, str(err), param='X-Haru-Conversation', code='invalid_conversation_id')
            return

        try:
            provider_name, model_name = resolve_v1_model(requested_model)
        except providers.ProviderError as err:
            self._v1_error(err.status, str(err), code=v1_error_code(err.status))
            return

        try:
            with closing(connect()) as con, con:
                # 대화방 id를 소유자와 묶는다(v0.3.0) — 남의 방 id를 이어받지 않는다.
                try:
                    owner, _claim = claim_conversation(con, conversation_id)
                except ConversationOwnerError as err:
                    self._v1_error(400, str(err), param='X-Haru-Conversation',
                                   code='conversation_owner_mismatch')
                    return
                db_has = v1_conversation_has_messages(con, conversation_id)
                if db_has:
                    seed = None            # 이력은 DB에서 (클라이언트가 보낸 것은 무시)
                elif len(turns) > 1:
                    seed = turns[:-1]      # 빈 방의 첫 요청만 1회 시드
                else:
                    seed = []
                built = context.build_context(con, message, conversation_id=conversation_id, history=seed)
        except sqlite3.Error as err:
            sys.stderr.write('DB 오류(v1 대화 준비): %s\n' % err)
            self._v1_error(500, '대화를 준비하다 DB 오류가 났어요.')
            return

        chat_id = 'chatcmpl-' + uuid.uuid4().hex[:24]
        if stream:
            self._v1_reply_stream(built, provider_name, model_name, conversation_id,
                                  message, chat_id, requested_model, conversation_source,
                                  owner=owner, context_continued=db_has)
        else:
            self._v1_reply_json(built, provider_name, model_name, conversation_id,
                                message, chat_id, requested_model, conversation_source,
                                owner=owner, context_continued=db_has)

    def _handle_v1_document_search(self, payload):
        """Explicit opt-in stateless lexical search, no model calls or saved turns."""
        if not auth_token():
            self._v1_error(403, '인증된 문서 검색만 지원합니다.', code='document_search_auth_required')
            return
        # Lazy import keeps ordinary chat independent of the optional search path.
        import document_search
        try:
            with closing(connect()) as con:
                result = document_search.document_search_reply(
                    con, attachments.base_dir(), payload, conversation_owner())
        except (ValueError, sqlite3.Error, OSError):
            self._v1_error(400, '문서 검색 요청 또는 파일을 확인할 수 없습니다.',
                           param='haru_attachments', code='document_search_unavailable')
            return
        base = {'id': 'chatcmpl-' + uuid.uuid4().hex[:24],
                'created': int(time.time()), 'model': 'haru-document-search'}
        metadata = {'mode': result['mode'], 'matched': result['matched'],
                    'truncated': result['truncated'], 'contextContinued': False}
        if payload['stream']:
            # The entire bounded search was validated before headers. SSE is
            # transport only; do not call the normal chat stream or save history.
            self.close_connection = True
            try:
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Connection', 'close')
                self._cors()
                self.end_headers()
                chunk = dict(base, object='chat.completion.chunk')
                self._sse(dict(chunk, choices=[{'index': 0,
                    'delta': {'role': 'assistant', 'content': ''}, 'finish_reason': None}]))
                self._sse(dict(chunk, choices=[{'index': 0,
                    'delta': {'content': result['answer']}, 'finish_reason': None}]))
                self._sse(dict(chunk, choices=[{'index': 0,
                    'delta': {}, 'finish_reason': 'stop'}], x_haru=metadata))
                self.wfile.write(b'data: [DONE]\n\n')
                self.wfile.flush()
            except OSError:
                # A disconnected client receives no synthetic completion or history.
                return
            return
        self._json(200, dict(base, object='chat.completion',
            choices=[{'index': 0, 'message': {'role': 'assistant', 'content': result['answer']},
                      'finish_reason': 'stop'}], x_haru=metadata))

    def _v1_reply_json(self, built, provider_name, model_name, conversation_id, message,
                       chat_id, echo_model, conversation_source='', owner=None,
                       context_continued=False):
        """비스트림 응답 — OpenAI chat.completion 모양."""
        try:
            result = providers.chat(built, provider=provider_name, model=model_name)
        except providers.ProviderError as err:
            self._v1_error(err.status, str(err), code=v1_error_code(err.status))
            return
        except Exception:
            self._v1_error(500, '서버 내부 오류가 났어요.')
            return

        try:
            save_exchange(conversation_id, message, result['reply'], result['provider'],
                          result['model'], built['persona']['id'], owner=owner)
        except sqlite3.Error as err:
            sys.stderr.write('DB 오류(v1 대화 저장): %s\n' % err)
            self._v1_error(500, '대화 저장 중 DB 오류가 났어요.')
            return

        self._json(200, {
            'id': chat_id,
            'object': 'chat.completion',
            'created': int(time.time()),
            'model': echo_model,
            # 이 대화의 방 id. 다음 요청에 X-Haru-Conversation 헤더로 되보내면 같은 방이 이어진다.
            'conversationId': conversation_id,
            'choices': [{
                'index': 0,
                'message': {'role': 'assistant', 'content': result['reply']},
                'logprobs': None,
                'finish_reason': 'stop',
            }],
            'usage': v1_usage(result.get('usage')),
            # 화면에는 model='haru'로 보이고, 실제로 부른 두뇌는 여기에 적는다.
            'x_haru': {
                'provider': result['provider'],
                'model': result['model'],
                'conversationId': conversation_id,
                # 방 id를 어디서 얻었나: header(우리 계약) | client(클라이언트 대화 헤더) | server_new(서버 발급)
                'conversationSource': conversation_source,
                # 이 방의 이력이 우리 DB에 있었는가. server_new는 문맥 없이 시작한 것이므로 false다 —
                # 문맥 손실을 성공처럼 보이지 않게 응답에 남긴다(v0.3.0).
                'contextContinued': bool(context_continued),
                'memoryUsed': len(built['memories']),
                'persona': built['persona'],
            },
        }, headers={V1_CONVERSATION_HEADER: conversation_id})

    def _v1_reply_stream(self, built, provider_name, model_name, conversation_id, message,
                         chat_id, echo_model, conversation_source='', owner=None,
                         context_continued=False):
        """스트리밍 응답 — data: {...} 조각들 → data: [DONE].

        모델 연결은 첫 next()에서 열리므로, 모델이 없거나 정책에 막히면 헤더를 보내기 전에
        평소 HTTP 오류(503/403…)로 돌려준다. 헤더를 보낸 뒤의 오류는 SSE 안에 싣는다.
        클라이언트가 끊으면(중지·앱 종료) 조용히 끝낸다. 이력 규칙은 **생성이 끝났는가**로 갈린다:
        생성 도중(BrokenPipeError 등) 끊긴 턴은 남기지 않고, 마지막 바이트에서 끊겨도
        이미 완성된 턴은 저장한다(save_turn을 마지막 쓰기보다 앞에 둔다).

        완료는 `done` 이벤트를 실제로 받았을 때만 확정한다(v0.4.2). 스트림이 완료 신호 없이 끝나면
        `providers.stream_chat`이 `ProviderError(code=stream_ended_before_done)`을 내고, 여기서는
        오류 프레임만 보낸 뒤 `finish_reason=stop` 없이 닫는다 — 잘린 부분 응답을 정상 완료로 보이게 하지 않는다.
        """
        created = int(time.time())
        try:
            gen = providers.stream_chat(built, provider=provider_name, model=model_name)
            first = next(gen)
        except StopIteration:
            self._v1_error(502, '모델이 빈 응답을 보냈어요.')
            return
        except providers.ProviderError as err:
            self._v1_error(err.status, str(err), code=v1_error_code(err.status))
            return
        except Exception:
            self._v1_error(500, '서버 내부 오류가 났어요.')
            return
        info = first[1] if isinstance(first, tuple) and first[0] == 'meta' else {}
        info = info if isinstance(info, dict) else {}

        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Connection', 'close')
        # 방 id는 본문 첫 청크보다 먼저 헤더로 확정해 보낸다(첫 청크를 못 받고 끝나도 알 수 있게).
        self.send_header(V1_CONVERSATION_HEADER, conversation_id)
        self._cors()
        self.end_headers()
        self.close_connection = True   # 길이를 모르는 응답 — 끝나면 연결을 닫는다

        pieces = []
        usage = {}
        finished = False
        # 스트림이 오류로 끝났는가(v0.4.2) — 오류 뒤에 정상 종료(finish_reason=stop)를 보내지 않는다.
        failed = False
        base_chunk = {'id': chat_id, 'object': 'chat.completion.chunk',
                      'created': created, 'model': echo_model,
                      # 헤더를 벗겨 버리는 중계 프록시를 위해 모든 청크에도 같은 값을 싣는다.
                      'conversationId': conversation_id,
                      # 방을 어떻게 정했는지도 청크에 싣는다(server_new면 문맥 없이 시작한 것).
                      'conversationSource': conversation_source,
                      'contextContinued': bool(context_continued)}

        def save_turn():
            """생성이 끝난 교환만 이력에 남긴다(중간에 끊긴 턴은 남기지 않는다)."""
            text = ''.join(pieces).strip()
            if not (finished and text):
                return
            try:
                save_exchange(conversation_id, message, text,
                              info.get('provider') or provider_name,
                              info.get('model') or model_name, built['persona']['id'], owner=owner)
            except sqlite3.Error as err:
                # 헤더를 이미 보냈으므로 상태코드를 못 바꾼다 — 로그에만 남긴다.
                sys.stderr.write('DB 오류(v1 스트리밍 대화 저장): %s\n' % err)

        try:
            self._sse(dict(base_chunk, choices=[{'index': 0,
                                                 'delta': {'role': 'assistant', 'content': ''},
                                                 'finish_reason': None}]))
            try:
                for kind, data in gen:
                    if kind == 'delta':
                        pieces.append(data)
                        self._sse(dict(base_chunk, choices=[{'index': 0,
                                                             'delta': {'content': data},
                                                             'finish_reason': None}]))
                    elif kind == 'done':
                        usage = (data or {}).get('usage') or {}
                        finished = True
            except OSError:
                # 클라이언트 끊김은 생성 중에만 여기로 온다 — 모델 오류로 오인해 로그를 남기지 않고
                # 바깥 핸들러로 넘긴다(이력도 남기지 않는다: 이 턴은 완성되지 않았다).
                raise
            except providers.ProviderError as err:
                failed = True
                sys.stderr.write('v1 스트리밍 오류(%s): %s\n'
                                 % (getattr(err, 'code', None) or '-', err))
                self._sse({'error': {'message': str(err), 'type': 'server_error',
                                     'code': getattr(err, 'code', None)
                                             or v1_error_code(getattr(err, 'status', 502))}})
            except Exception as err:
                # 제공자 응답을 읽다 생긴 예상 밖 오류 — 원문·키는 내보내지 않는다.
                failed = True
                sys.stderr.write('v1 스트리밍 예외: %r\n' % (err,))
                self._sse({'error': {'message': '모델 응답을 처리하다 오류가 났어요.',
                                     'type': 'server_error', 'code': 'upstream_error'}})
            # 생성이 끝났으면 마지막 쓰기보다 먼저 저장한다 — 클라이언트가 마지막 바이트에서
            # 끊겨도(OSError) 이미 완성된 턴의 이력은 남는다.
            save_turn()
            if failed:
                # 생성이 끝나지 않았다 — `finish_reason=stop`을 보내지 않는다(v0.4.2).
                # 마지막 프레임은 오류 프레임이고, 아래 [DONE]은 스트림을 닫는 표시일 뿐 "완료"가 아니다.
                # (완료 턴은 finished 조건으로 이미 저장했거나 저장하지 않았다.)
                self.wfile.write(b'data: [DONE]\n\n')
                self.wfile.flush()
                self._log(200, sum(len(p) for p in pieces))
            else:
                self._sse(dict(base_chunk, choices=[{'index': 0, 'delta': {}, 'finish_reason': 'stop'}],
                               usage=v1_usage(usage)))
                self.wfile.write(b'data: [DONE]\n\n')
                self.wfile.flush()
                self._log(200, sum(len(p) for p in pieces))
        except OSError:
            # 클라이언트가 끊었다 — 조용히 끝낸다(로그에 예외를 남기지 않는다).
            return
        finally:
            try:
                gen.close()
            except Exception:
                pass


# ---------------------------------------------------------------- main

def main(argv):
    if '--pair-local-device' in argv:
        # Explicit interactive local configuration mode; never starts a server,
        # worker or provider and never accepts a token as a command-line argument.
        if len(argv) != 2 or argv[0] != '--pair-local-device':
            print('Usage: app.py --pair-local-device PATH', file=sys.stderr)
            return 2
        if not auth_token() or is_external_bind(configured_host()):
            print('Local HARU owner configuration is required.', file=sys.stderr)
            return 2
        import local_pairing_host
        result = local_pairing_host.pair_configured_local_owner(
            argv[1], conversation_owner(),
            local_console=local_pairing_host.local_console_available(), confirm=input)
        print(json.dumps(result, sort_keys=True))
        return 0 if result['state'] == 'bound' else 2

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
    print('  job  : %s'
          % ('워커 켜짐 (승인·실행된 작업을 %.1fs 간격으로 처리, 타임아웃 %gs)'
             % (worker.poll_interval(), worker.job_timeout())
             if worker.enabled() else '워커 꺼짐 (HARU_WORKER=1이면 승인된 작업을 실행합니다)'))
    print('  stop: Ctrl+C')

    worker.maybe_start()

    server = ThreadingHTTPServer((host, port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n종료합니다.')
    finally:
        worker.stop(2.0)
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
