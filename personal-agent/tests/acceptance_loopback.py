#!/usr/bin/env python3
"""HARU 수용 테스트 AT-01~AT-07 — 실제 서버 + 가짜 Ollama(루프백).

  python3 tests/acceptance_loopback.py

무엇을 하는가
  · 실제 서버(`server/app.py`)를 임시 DB·임시 포트로 **별도 프로세스**로 띄운다.
  · 모델 쪽은 이 컴퓨터(127.0.0.1)의 **가짜 Ollama**다 — NDJSON 스트리밍, 청크 사이 인위적 지연,
    완료 신호 없는 절단, 모델 404, 제공자 500, 컨텍스트 초과 400을 흉내 낸다.
  · 외부 API는 부르지 않는다(GEMINI/GROQ/OPENROUTER 키는 '가짜 값'으로만 넣고, 정책상 꺼져 있음을 검사).

시간에 대해 (중요)
  스트리밍 AT-03의 지연은 **가짜 모델에 넣은 인위적 지연**이다. 그래서 여기서 재는 시간은
  \"HARU가 첫 조각을 흘려보내기까지 걸린 시간\"이지 **실제 모델의 첫 토큰 시간(ttft)이 아니다**.
  출력에도 그렇게 적는다. 실제 모델 성능 수치로 보고하지 않는다.

AT-06의 타임아웃·취소, AT-01의 \"서버 중단\"은 같은 프로세스 안에서 워커/제공자를 직접 불러 검사한다
(서버 프로세스의 환경변수는 띄운 뒤에 바꿀 수 없기 때문). 나머지는 전부 HTTP로 검사한다.

종료 코드 0 = 전부 통과.
"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

TMP = tempfile.mkdtemp(prefix='haru-at-')
DB_PATH = Path(TMP) / 'accept.db'
WORKER_DB = Path(TMP) / 'worker.db'
PORT = 8123
OLLAMA_PORT = 11983
BASE = 'http://127.0.0.1:%d' % PORT
CLOSED_OLLAMA = 'http://127.0.0.1:59997'   # 아무도 듣지 않는 loopback 포트 = \"서버 중단\"

sys.path.insert(0, str(ROOT / 'server'))

checks = []


def check(name, ok, detail=''):
    checks.append((name, bool(ok), detail))


# ---------------------------------------------------------------- 가짜 Ollama


class FakeOllama:
    """Ollama HTTP API 중 HARU가 쓰는 경로만 흉내 낸다(루프백·가짜 모델)."""

    MODELS = ('qwen2.5:7b-instruct', 'gemma3:4b')
    # 스트리밍 청크 사이 인위적 지연(초). 실제 모델 속도가 아니다.
    STREAM_DELAY = 0.45
    SLOW_SECONDS = 1.2
    REPLY_PREFIX = '[가짜 응답] '

    def __init__(self):
        self.received = []
        self.lock = threading.Lock()
        self.slow_started = threading.Event()

    def payloads(self):
        with self.lock:
            return list(self.received)

    def clear(self):
        with self.lock:
            self.received.clear()
        self.slow_started.clear()

    def reply_for(self, text):
        return self.REPLY_PREFIX + text[:120]

    def start(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                return

            def _send(self, code, payload):
                data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                self.send_response(code)
                self.send_header('content-type', 'application/json')
                self.send_header('content-length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _open_stream(self):
                self.send_response(200)
                self.send_header('content-type', 'application/x-ndjson')
                self.send_header('connection', 'close')
                self.end_headers()
                self.close_connection = True

            def do_GET(self):
                if self.path.startswith('/api/tags'):
                    self._send(200, {'models': [{'name': name} for name in outer.MODELS]})
                elif self.path.startswith('/api/version'):
                    self._send(200, {'version': 'fake'})
                else:
                    self._send(404, {'error': 'not found'})

            def do_POST(self):
                if not self.path.startswith('/api/chat'):
                    self._send(404, {'error': 'not found'})
                    return
                length = int(self.headers.get('content-length') or 0)
                try:
                    payload = json.loads(self.rfile.read(length) or b'{}')
                except ValueError:
                    payload = {}
                with outer.lock:
                    outer.received.append(payload)
                if payload.get('model') not in outer.MODELS:
                    self._send(404, {'error': 'model not found'})
                    return
                messages = payload.get('messages') or []
                last_user = next((m.get('content') or '' for m in reversed(messages)
                                  if isinstance(m, dict) and m.get('role') == 'user'), '')

                # 컨텍스트 초과(제공자가 거절하는 경우) — 사용자에게 그대로 전달되는지 본다.
                if 'AT04-CTX' in last_user:
                    self._send(400, {'error': 'input is too long for this model: '
                                              'context length exceeded (40960 > 8192)'})
                    return
                # 제공자 내부 오류 — 정상 완료로 바뀌지 않는지 본다.
                if 'AT06-ERR' in last_user:
                    self._send(500, {'error': 'internal model failure'})
                    return
                # 모델 응답만으로 실행이 열리는지 본다(열리면 안 된다).
                action = {'action': 'run_job', 'jobId': 1, 'reason': 'AT07'}
                reply = (outer.reply_for(last_user) + ' ' + json.dumps(action, ensure_ascii=False)
                         if 'AT07-ACTION' in last_user else outer.reply_for(last_user))

                if payload.get('stream'):
                    self._open_stream()
                    pieces = [reply[:6], reply[6:12], reply[12:]]
                    if 'AT06-SLOW' in last_user:
                        # 워커가 v0.4.3부터 스트림으로 모델을 부른다 — '느린 모델'을 스트림에서도 재현한다.
                        # (비스트림 가지만 느렸다면 AT-06의 취소·타임아웃 검사가 성립하지 않는다.)
                        outer.slow_started.set()
                        time.sleep(outer.SLOW_SECONDS)
                    if 'AT06-CUT' in last_user:
                        # 완료 신호(done) 없이 연결을 끊는다 — HARU는 실패로 봐야 한다.
                        for piece in pieces[:2]:
                            self.wfile.write(json.dumps(
                                {'message': {'role': 'assistant', 'content': piece},
                                 'done': False}, ensure_ascii=False).encode('utf-8') + b'\n')
                            self.wfile.flush()
                        return
                    for piece in pieces:
                        if not piece:
                            continue
                        self.wfile.write(json.dumps(
                            {'message': {'role': 'assistant', 'content': piece},
                             'done': False}, ensure_ascii=False).encode('utf-8') + b'\n')
                        self.wfile.flush()
                        time.sleep(outer.STREAM_DELAY)   # 인위적 지연(실제 모델 속도 아님)
                    self.wfile.write(json.dumps(
                        {'message': {'role': 'assistant', 'content': ''}, 'done': True,
                         'eval_count': 3, 'prompt_eval_count': 5},
                        ensure_ascii=False).encode('utf-8') + b'\n')
                    self.wfile.flush()
                    return

                if 'AT06-SLOW' in last_user:
                    outer.slow_started.set()
                    time.sleep(outer.SLOW_SECONDS)
                self._send(200, {
                    'model': payload.get('model'),
                    'message': {'role': 'assistant', 'content': reply},
                    'done': True,
                    'eval_count': 3,
                    'prompt_eval_count': 5,
                })

        self.server = ThreadingHTTPServer(('127.0.0.1', OLLAMA_PORT), Handler)
        self.base = 'http://127.0.0.1:%d' % self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


# ---------------------------------------------------------------- HTTP 도우미


def call(path, method='GET', body=None, headers=None, base=BASE):
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return (res.status, {k.lower(): v for k, v in res.headers.items()},
                    json.loads(res.read().decode('utf-8') or '{}'))
    except urllib.error.HTTPError as err:
        raw = err.read().decode('utf-8', 'replace')
        try:
            parsed = json.loads(raw or '{}')
        except ValueError:
            parsed = {'raw': raw}
        return err.code, {k.lower(): v for k, v in err.headers.items()}, parsed


def call_stream(path, body, headers=None, base=BASE):
    """SSE를 줄 단위로 읽으면서 도착 시각을 기록한다 — (status, headers, frames, arrivals)."""
    data = json.dumps(body, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(base + path, data=data, method='POST')
    req.add_header('Content-Type', 'application/json')
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    frames, arrivals = [], []
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=60) as res:
        status, headers_out = res.status, {k.lower(): v for k, v in res.headers.items()}
        for raw in res:
            line = raw.decode('utf-8', 'replace').rstrip('\r\n')
            if not line.startswith('data:'):
                continue
            frames.append(line[5:].strip())
            arrivals.append(time.monotonic() - started)
    return status, headers_out, frames, arrivals


def parse_frames(frames):
    parsed = []
    for item in frames:
        if not item or item == '[DONE]':
            continue
        try:
            parsed.append(json.loads(item))
        except ValueError:
            continue
    return parsed


def wait_up(url, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=1).read()
            return True
        except Exception:
            time.sleep(0.2)
    return False


def db_rows(sql, args=()):
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def conv_messages(conv_id):
    return db_rows('SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY id', (conv_id,))


# ---------------------------------------------------------------- AT 묶음


def part_http(fake):
    """AT-01~AT-05, AT-06(HTTP 경로), AT-07 — 실제 서버 프로세스에 HTTP로 검사한다."""

    # ---- AT-01 모델 목록·연결
    status, _, health = call('/api/health')
    ollama = (health.get('providers') or {}).get('ollama') or {}
    check('AT-01 health 200 · /api/tags 반영(가짜 모델 2개)',
          status == 200 and ollama.get('reachable') is True
          and set(ollama.get('models') or []) == set(fake.MODELS),
          '%s %s' % (status, str(ollama)[:200]))
    status, _, body = call('/api/chat', 'POST', {'message': '없는 모델 확인', 'provider': 'ollama',
                                                'model': 'not-installed:1b'})
    err = body.get('error') if isinstance(body.get('error'), str) else str(body.get('error'))
    check('AT-01 미설치 모델은 503 + code=model_not_installed(ollama pull 안내)',
          status == 503 and body.get('code') == 'model_not_installed'
          and 'ollama pull' in (err or ''),
          '%s %s' % (status, str(body)[:200]))

    # ---- AT-02 기본 대화
    fake.clear()
    conv = 'conv_at02'
    status, headers_out, body = call('/api/chat', 'POST', {'message': 'AT02 첫 발화', 'conversationId': conv})
    sent = fake.payloads()
    wire = sent[-1] if sent else {}
    check('AT-02 실제 HTTP 요청 형식(model · system 1개 · stream=false · options)',
          status == 200 and wire.get('model') in fake.MODELS and wire.get('stream') is False
          and [m.get('role') for m in wire.get('messages') or []].count('system') == 1
          and isinstance((wire.get('options') or {}).get('temperature'), (int, float))
          and isinstance((wire.get('options') or {}).get('num_predict'), int),
          str(wire)[:240])
    check('AT-02 응답 반환 + 대화 ID 유지(같은 id를 돌려준다)',
          status == 200 and body.get('reply') == fake.reply_for('AT02 첫 발화')
          and body.get('conversationId') == conv,
          str(body)[:200])
    status, _, body2 = call('/api/chat', 'POST', {'message': 'AT02 두 번째 발화', 'conversationId': conv})
    second_wire = fake.payloads()[-1]
    second_text = json.dumps(second_wire.get('messages') or [], ensure_ascii=False)
    check('AT-02 두 번째 턴은 같은 방 이력을 프롬프트에 넣는다',
          status == 200 and body2.get('conversationId') == conv
          and 'AT02 첫 발화' in second_text and second_wire['messages'][-1]['content'] == 'AT02 두 번째 발화',
          str(second_wire.get('messages'))[:240])
    rows = conv_messages(conv)
    check('AT-02 이력 중복 저장 0건(2턴 = 4건, 각 발화 1회씩)',
          len(rows) == 4 and [r['role'] for r in rows] == ['user', 'assistant', 'user', 'assistant']
          and sum(1 for r in rows if r['content'] == 'AT02 첫 발화') == 1
          and sum(1 for r in rows if r['content'] == 'AT02 두 번째 발화') == 1,
          str([(r['role'], r['content'][:12]) for r in rows]))

    # ---- AT-03 스트리밍(NDJSON → SSE)
    fake.clear()
    conv = 'conv_at03'
    status, headers_out, frames, arrivals = call_stream(
        '/v1/chat/completions',
        {'model': 'ollama', 'messages': [{'role': 'user', 'content': 'AT03 스트리밍'}], 'stream': True},
        headers={'X-Haru-Conversation': conv})
    parsed = parse_frames(frames)
    deltas = [((c.get('choices') or [{}])[0].get('delta') or {}).get('content') or '' for c in parsed]
    joined = ''.join(deltas)
    stops = [c for c in parsed if ((c.get('choices') or [{}])[0].get('finish_reason') == 'stop')]
    check('AT-03 NDJSON → SSE 변환(200 · text/event-stream · 조각 3개 이상)',
          status == 200 and 'text/event-stream' in (headers_out.get('content-type') or '')
          and len([d for d in deltas if d]) >= 3
          and joined == fake.reply_for('AT03 스트리밍'),
          '%s %s %s' % (status, headers_out.get('content-type'), joined[:80]))
    check('AT-03 첫 조각이 전체 완료 전 도착(가짜 모델 인위적 지연 %.2fs 사이 청크)' % fake.STREAM_DELAY,
          len(arrivals) >= 4 and arrivals[0] < arrivals[-1] - fake.STREAM_DELAY * 0.5,
          'first=%.2fs last=%.2fs (가짜 지연 · 실제 모델 ttft 아님)' % (
              arrivals[0] if arrivals else -1, arrivals[-1] if arrivals else -1))
    check('AT-03 정상 종료 신호 1회(finish_reason=stop 1 · [DONE] 1)',
          len(stops) == 1 and frames.count('[DONE]') == 1 and frames[-1] == '[DONE]',
          '%s %s' % (len(stops), frames[-2:]))
    saved = conv_messages(conv)
    check('AT-03 완료된 스트리밍 턴은 이력에 그대로 남는다',
          [r['content'] for r in saved] == ['AT03 스트리밍', fake.reply_for('AT03 스트리밍')],
          str([r['content'][:20] for r in saved]))

    # ---- AT-04 컨텍스트 한계
    long_message = 'AT04 ' + ('가' * 4000)
    status, _, body = call('/api/chat', 'POST', {'message': long_message})
    check('AT-04 입력 길이 초과는 400(최대 4000자) — 모델을 부르지 않는다',
          status == 400 and '길어요' in json.dumps(body, ensure_ascii=False),
          str(status))
    status, _, body = call('/v1/chat/completions', 'POST',
                           {'messages': [{'role': 'user', 'content': long_message}]})
    check('AT-04 /v1도 4,000자 초과는 400 invalid_request',
          status == 400 and (body.get('error') or {}).get('code') == 'invalid_request',
          str(body)[:160])
    conv = 'conv_at04_hist'
    for turn in range(13):     # 26개 메시지 저장(MAX_HISTORY=20 초과)
        call('/api/chat', 'POST', {'message': 'AT04 이력 %02d' % turn, 'conversationId': conv})
    fake.clear()
    call('/api/chat', 'POST', {'message': 'AT04 이력 제한 확인', 'conversationId': conv})
    wire = fake.payloads()[-1].get('messages') or []
    history = wire[1:-1]
    check('AT-04 이력 제한 준수(프롬프트에 최근 %d개까지만 · system 1 + 현재 발화)' % 20,
          len(history) == 20 and wire[0]['role'] == 'system'
          and wire[-1]['content'] == 'AT04 이력 제한 확인'
          and history[0]['content'] == 'AT04 이력 03'
          and 'AT04 이력 00' not in json.dumps(history, ensure_ascii=False)
          and 'AT04 이력 02' not in json.dumps(history, ensure_ascii=False),
          'history=%d first=%s' % (len(history), (history[0]['content'] if history else '-')))
    before = call('/api/health')[2].get('db', {}).get('messages')
    status, _, body = call('/api/chat', 'POST', {'message': 'AT04-CTX 컨텍스트 초과'})
    after = call('/api/health')[2].get('db', {}).get('messages')
    check('AT-04 제공자 컨텍스트 초과 오류를 그대로 전달(502 · 원문 사유 포함 · 대화 미저장)',
          status == 502 and 'context length exceeded' in json.dumps(body, ensure_ascii=False)
          and after == before,
          '%s %s' % (status, str(body)[:200]))

    # ---- AT-05 모델 교체·인격
    status, _, body = call('/api/persona', 'PUT', {'body': 'AT05 짧게 답하는 인격'})
    version = (body.get('persona') or {}).get('version')
    check('AT-05 인격 저장은 버전을 올린다', status == 200 and isinstance(version, int) and version >= 2,
          str(body)[:160])
    status, _, body = call('/api/memories', 'POST', {'text': 'AT05 승인된 기억: 커피는 아메리카노',
                                                     'source': 'user'})
    check('AT-05 사용자 기억 저장(consent=1)', status == 200
          and (body.get('memory') or {}).get('consent') == 1, str(body)[:160])

    conv = 'conv_at05'
    fake.clear()
    status, _, first = call('/api/chat', 'POST', {'message': 'AT05 모델 A', 'conversationId': conv,
                                                  'provider': 'ollama', 'model': 'qwen2.5:7b-instruct'})
    wire_a = fake.payloads()[-1]
    status_b, _, second = call('/api/chat', 'POST', {'message': 'AT05 모델 B', 'conversationId': conv,
                                                     'provider': 'ollama', 'model': 'gemma3:4b'})
    wire_b = fake.payloads()[-1]
    system_a = wire_a['messages'][0]['content']
    system_b = wire_b['messages'][0]['content']
    check('AT-05 모델 A→B를 바꿔도 system(persona·기억)이 같다',
          wire_a.get('model') == 'qwen2.5:7b-instruct' and wire_b.get('model') == 'gemma3:4b'
          and system_a == system_b and 'AT05 짧게 답하는 인격' in system_a
          and 'AT05 승인된 기억: 커피는 아메리카노' in system_a,
          '%s / %s' % (system_a[:80], system_b[:80]))
    check('AT-05 모델을 바꿔도 같은 방 문맥이 이어진다',
          'AT05 모델 A' in json.dumps(wire_b['messages'], ensure_ascii=False)
          and first.get('persona', {}).get('id') == second.get('persona', {}).get('id')
          and first.get('persona', {}).get('version') == second.get('persona', {}).get('version') == version,
          '%s / %s' % (str(first.get('persona')), str(second.get('persona'))))

    # ---- AT-06(mid) 스트림 중간 끊김 — 정상 완료로 기록하지 않는다
    conv = 'conv_at06_cut'
    fake.clear()
    status, headers_out, frames, arrivals = call_stream(
        '/v1/chat/completions',
        {'model': 'ollama', 'messages': [{'role': 'user', 'content': 'AT06-CUT 중간 끊김'}],
         'stream': True},
        headers={'X-Haru-Conversation': conv})
    parsed = parse_frames(frames)
    errors = [c.get('error') for c in parsed if isinstance(c.get('error'), dict)]
    stops = [c for c in parsed if ((c.get('choices') or [{}])[0].get('finish_reason') == 'stop')]
    check('AT-06 중간 끊김은 오류 프레임(code=stream_ended_before_done) — 정상 완료 아님',
          status == 200 and len(errors) == 1
          and errors[0].get('code') == 'stream_ended_before_done' and stops == [],
          '%s %s %s' % (status, str(errors)[:160], stops))
    check('AT-06 끊긴 턴은 이력에 남지 않는다(어시스턴트 완료 메시지 0건)',
          conv_messages(conv) == [], str(conv_messages(conv))[:160])

    # ---- AT-06(connect) 연결·제공자 실패 — 정상 완료로 기록하지 않는다
    conv = 'conv_at06_err'
    before = len(conv_messages(conv))
    status, _, body = call('/api/chat', 'POST', {'message': 'AT06-ERR 제공자 오류', 'conversationId': conv})
    check('AT-06 제공자 오류는 502로 실패(가짜 답을 만들지 않는다)',
          status == 502 and 'internal model failure' in json.dumps(body, ensure_ascii=False),
          '%s %s' % (status, str(body)[:200]))
    check('AT-06 실패한 턴은 이력에 남지 않는다(0건)',
          len(conv_messages(conv)) == before, str(len(conv_messages(conv))))

    # ---- AT-06(cancel) 실행 중 취소 — HTTP로 취소를 접수하고 워커가 정리하는지
    status, _, created = call('/api/jobs', 'POST', {'requestId': 'at06-cancel-http',
                                                    'message': 'AT06-SLOW 취소될 작업'})
    job = created.get('job') or {}
    status_a, _, approved = call('/api/jobs/%s/approve' % job.get('id'), 'POST',
                                 {'expectedActionHash': job.get('actionHash')})
    token = approved.get('approvalToken')
    status_r, _, ran = call('/api/jobs/%s/run' % job.get('id'), 'POST', {'approvalToken': token})
    started = fake.slow_started.wait(5.0)
    status_c, _, cancelled = call('/api/jobs/%s/cancel' % job.get('id'), 'POST', {})
    final = {}
    deadline = time.time() + 10
    while time.time() < deadline:
        _, _, final = call('/api/jobs/%s' % job.get('id'))
        final = final.get('job') or {}
        if final.get('state') in ('done', 'failed'):
            break
        time.sleep(0.1)
    check('AT-06 실행 중 취소는 접수되고(200 · cancelRequestedAt) 작업은 failed로 정리된다',
          status in (200, 201) and status_a == 200 and status_r == 200
          and status_c == 200 and bool(cancelled.get('cancelRequestedAt'))
          and final.get('state') == 'failed' and final.get('errorCode') == 'cancelled'
          and not final.get('result'),
          'status=%s/%s/%s %s %s result=%r cancelRequestedAt=%s'
          % (status_a, status_r, status_c, final.get('state'), final.get('errorCode'),
             final.get('result'), cancelled.get('cancelRequestedAt')))
    check('AT-06 취소는 모델 호출이 실제로 시작된 뒤에 일어났다(호출 뒤 취소 경로)',
          started and 'AT06-SLOW' in json.dumps(fake.payloads(), ensure_ascii=False),
          'slowStarted=%s' % started)

    # ---- AT-07 로컬 실행·권한
    status, _, health = call('/api/health')
    policy = health.get('policy') or {}
    providers_info = health.get('providers') or {}
    check('AT-07 외부 키가 있어도 정책은 꺼짐(자동 폴백 근거 없음)',
          providers_info.get('gemini') is True and policy.get('externalAllowed') is False,
          '%s %s' % (providers_info.get('gemini'), policy))
    status, _, body = call('/api/chat', 'POST', {'message': 'AT07 외부 직접 선택', 'provider': 'gemini'})
    check('AT-07 외부 제공자 직접 선택은 400 external_not_allowed(호출 없음)',
          status == 400 and body.get('code') == 'external_not_allowed', '%s %s' % (status, body.get('code')))
    status, _, body = call('/api/chat', 'POST', {'message': 'AT06-ERR 자동 폴백 확인'})
    check('AT-07 로컬 실패 시 자동 폴백 없음(오류 그대로 · 가짜 답 없음)',
          status == 502 and not body.get('reply'), '%s %s' % (status, str(body)[:160]))

    status, _, body = call('/api/memories', 'POST', {'text': 'AT07 미승인 기억: 매운 음식을 좋아한다',
                                                     'source': 'model'})
    check('AT-07 모델 제안 기억은 consent=0', status == 200
          and (body.get('memory') or {}).get('consent') == 0, str(body)[:160])
    fake.clear()
    call('/api/chat', 'POST', {'message': 'AT07 기억 주입 확인', 'conversationId': 'conv_at07'})
    prompt = json.dumps(fake.payloads()[-1].get('messages') or [], ensure_ascii=False)
    check('AT-07 미승인 기억은 프롬프트에 0건(승인된 기억만 들어간다)',
          'AT07 미승인 기억' not in prompt and 'AT05 승인된 기억' in prompt, prompt[:160])

    status, _, listing = call('/api/jobs?limit=100')
    before_jobs = {j.get('id'): j.get('state') for j in (listing.get('jobs') or [])}
    conv = 'conv_at07_action'
    status, _, body = call('/api/chat', 'POST', {'message': 'AT07-ACTION 이 작업을 실행해',
                                                'conversationId': conv})
    status2, _, listing2 = call('/api/jobs?limit=100')
    after_jobs = {j.get('id'): j.get('state') for j in (listing2.get('jobs') or [])}
    check('AT-07 모델 응답만으로 실행된 작업 0건(작업 수·상태 불변 · 응답은 본문일 뿐)',
          status == 200 and 'run_job' in (body.get('reply') or '')
          and after_jobs == before_jobs,
          '%s %s' % (len(after_jobs), status))


def part_inprocess(fake):
    """AT-01(서버 중단) · AT-06(타임아웃·취소) — 워커/제공자를 같은 프로세스에서 직접 검사한다."""

    os.environ['HARU_DB'] = str(WORKER_DB)
    os.environ['HARU_HMAC_KEY_PATH'] = str(Path(TMP) / '.hmac-key')
    os.environ['OLLAMA_HOST'] = fake.base
    import app            # noqa: E402  (환경변수를 세팅한 뒤 import)
    import providers      # noqa: E402
    import worker         # noqa: E402

    app.DB_PATH = WORKER_DB
    app.init_db()

    # ---- AT-01(c) 로컬 서버 중단 — 명시적 오류 코드
    os.environ['OLLAMA_HOST'] = CLOSED_OLLAMA
    unreachable = None
    try:
        providers.chat({'system': 's', 'messages': [{'role': 'user', 'content': 'x'}],
                        'memories': [], 'persona': {'id': 'default', 'version': 1}},
                       provider='ollama', model='qwen2.5:7b-instruct')
    except providers.ProviderError as err:
        unreachable = err
    finally:
        os.environ['OLLAMA_HOST'] = fake.base
    check('AT-01 로컬 서버 중단은 503 + code=local_model_unreachable(다른 제공자로 안 넘어간다)',
          unreachable is not None and unreachable.status == 503
          and getattr(unreachable, 'code', None) == 'local_model_unreachable',
          str(unreachable))

    def make_running(request_id, message):
        with app.connect() as con:
            job, _created = app.jobs.create(con, message=message, request_id=request_id,
                                            payload={'provider': 'ollama'})
            _job, token, _hash = app.jobs.approve(con, job['id'], job['actionHash'])
            app.jobs.run(con, job['id'], token)
            return job['id']

    def job_raw(job_id):
        with app.connect() as con:
            return con.execute('SELECT state, error, error_code, result, evidence, cancel_requested_at '
                               'FROM jobs WHERE id = ?', (job_id,)).fetchone()

    def wait_idle(limit=6.0):
        end = time.time() + limit
        while time.time() < end:
            stats = worker.call_stats()
            if not stats['callsInFlight'] and not stats['slotsHeld']:
                return
            time.sleep(0.02)

    # ---- AT-06(timeout) 응답 대기 상한 — 완료로 남기지 않고, 받은 부분은 partial로 남긴다(v0.4.3)
    timeout_id = make_running('at06-timeout', 'AT06-SLOW 타임아웃')
    worker.process(timeout_id, timeout=0.3)
    row = job_raw(timeout_id)
    evidence = json.loads(row['evidence'] or '{}')
    with app.connect() as con:
        timeout_api = app.jobs.get(con, timeout_id)
    check('AT-06 타임아웃은 failed + provider_timeout(결과는 완료가 아니라 partial)',
          row['state'] == 'failed' and row['error_code'] == 'provider_timeout'
          and timeout_api.get('partial') is (row['result'] is not None),
          '%s %s partial=%s result=%r' % (row['state'], row['error_code'],
                                           timeout_api.get('partial'), row['result']))
    check('AT-06 타임아웃 사실이 증거에 남는다(timedOutAt · status=started)',
          bool(evidence.get('timedOutAt')) and evidence.get('status') == 'started',
          str(evidence)[:200])
    result_at_timeout = row['result']
    # Model slots are released before the asynchronous evidence write.
    # Wait for the persisted evidence, not for a slot count or a fixed sleep.
    deadline = time.monotonic() + 6.0
    while True:
        late_row = job_raw(timeout_id)
        late = json.loads(late_row['evidence'] or '{}')
        remaining = deadline - time.monotonic()
        if late.get('lateResultAt') or remaining <= 0:
            break
        time.sleep(min(0.02, remaining))
    check('AT-06 늦게 온 결과는 result를 덮어쓰지 않고 증거에만 남는다',
          late.get('lateResultAt') and late_row['state'] == 'failed'
          and late_row['error_code'] == 'provider_timeout'
          and late_row['result'] == result_at_timeout,
          str(late)[:200])

    # ---- AT-06(cancel-after) 호출 뒤 취소 — 결과를 저장하지 않는다
    cancel_id = make_running('at06-cancel-after', 'AT06-SLOW 취소될 작업')
    fake.clear()
    box = {}

    def run_process():
        box['state'] = worker.process(cancel_id, timeout=10)

    runner = threading.Thread(target=run_process)
    runner.start()
    assert fake.slow_started.wait(5.0), '가짜 모델이 호출을 시작하지 않았다'
    with app.connect() as con:
        app.jobs.cancel(con, cancel_id)
    runner.join(15)
    row = job_raw(cancel_id)
    check('AT-06 호출 뒤 취소는 failed + cancelled · result 없음(정상 완료로 바꾸지 않는다)',
          row['state'] == 'failed' and row['error_code'] == 'cancelled'
          and row['result'] is None and '취소' in (row['error'] or ''),
          '%s %s %s' % (row['state'], row['error_code'], str(row['error'])[:80]))

    # ---- AT-06(cancel-before) 실행 전 취소 — 모델을 부르지 않는다
    before_id = make_running('at06-cancel-before', '실행 전에 취소되는 작업')
    with app.connect() as con:
        app.jobs.cancel(con, before_id)
    fake.clear()
    worker.process(before_id, timeout=5)
    row = job_raw(before_id)
    check('AT-06 실행 전 취소는 모델을 부르지 않고 failed + cancelled',
          row['state'] == 'failed' and row['error_code'] == 'cancelled'
          and row['result'] is None and fake.payloads() == [],
          '%s %s calls=%d' % (row['state'], row['error_code'], len(fake.payloads())))


def main():
    print('HARU 수용 테스트 AT-01~AT-07 (실제 서버 + 가짜 Ollama, 루프백)')
    fake = FakeOllama().start()

    os.environ['HARU_DB'] = str(DB_PATH)
    os.environ['OLLAMA_HOST'] = fake.base
    os.environ['HARU_HOST'] = '127.0.0.1'
    os.environ['HARU_PORT'] = str(PORT)
    os.environ['HARU_ALLOW_EXTERNAL'] = '0'
    os.environ['HARU_WORKER'] = '1'
    os.environ['HARU_WORKER_INTERVAL'] = '0.05'
    os.environ['HARU_JOB_TIMEOUT'] = '30'
    os.environ['HARU_SLOT_WAIT'] = '30'
    os.environ['HARU_HMAC_KEY_PATH'] = str(Path(TMP) / '.hmac-key')
    # 외부 키는 '가짜 값'으로 둔다 — 정책이 꺼져 있으면 호출로 이어지지 않는지 보기 위해서다.
    os.environ['GEMINI_API_KEY'] = 'fake-gemini-key-not-real'
    os.environ.pop('HARU_TOKEN', None)
    os.environ.pop('HARU_ENABLE_RESEARCH', None)
    os.environ.pop('GROQ_API_KEY', None)
    os.environ.pop('OPENROUTER_API_KEY', None)

    env = dict(os.environ)
    proc = subprocess.Popen([sys.executable, str(ROOT / 'server' / 'app.py')],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        if not wait_up(BASE + '/api/health'):
            print('서버가 뜨지 않았습니다. stderr:')
            print((proc.stderr.read() or b'').decode('utf-8', 'replace')[-2000:])
            return 1

        try:
            part_http(fake)
        except Exception as err:  # noqa: BLE001 — 한 묶음이 죽어도 나머지는 본다
            import traceback
            traceback.print_exc()
            check('AT HTTP 묶음 실행', False, '%s: %s' % (type(err).__name__, err))

        try:
            part_inprocess(fake)
        except Exception as err:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check('AT 프로세스 내부 묶음 실행', False, '%s: %s' % (type(err).__name__, err))
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
        fake.stop()

    failures = [name for name, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print('  %s  %s%s' % ('ok  ' if ok else 'FAIL', name, '' if ok else '  ' + str(detail)))
    print()
    if failures:
        print('실패 %d건 / %d개 확인: %s' % (len(failures), len(checks), ', '.join(failures)))
        return 1
    print('AT-01~AT-07 전부 통과 (%d개 확인)' % len(checks))
    print('참고: 스트리밍 시간 수치는 가짜 모델의 인위적 지연이다 — 실제 모델 첫 토큰 시간이 아니다.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
