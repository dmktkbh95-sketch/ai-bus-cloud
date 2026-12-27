#!/usr/bin/env python3
"""HARU 지능 일관성 E2E — 모델을 바꿔도 기억과 대화가 유지되는지 실제 HTTP로 확인한다.

실제 모델 없이 돈다. 가짜 Ollama 서버가 "받은 messages"를 그대로 기록하고,
그 기록으로 승인된 기억 주입·미승인 제외·대화 이력 분리·제공자 교체 시 동일 프롬프트를 검사한다.

사용: python3 tests/e2e_demo.py
종료 코드 0 = 전부 통과.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PORT = 8091
OLLAMA_PORT = 11991
BASE = f'http://127.0.0.1:{PORT}'

CAPTURED: list[dict] = []


class FakeOllama(BaseHTTPRequestHandler):
    """Ollama HTTP API 중 HARU가 쓰는 두 경로만 흉내 낸다."""

    def log_message(self, *a):
        pass

    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith('/api/tags'):
            self._send(200, {'models': [{'name': 'qwen2.5:7b-instruct'}]})
        else:
            self._send(404, {'error': 'not found'})

    def do_POST(self):
        if not self.path.startswith('/api/chat'):
            self._send(404, {'error': 'not found'})
            return
        length = int(self.headers.get('content-length') or 0)
        payload = json.loads(self.rfile.read(length).decode() or '{}')
        CAPTURED.append(payload)
        messages = payload.get('messages') or []
        # 마지막 user 발화를 그대로 되돌려 준다 → 어떤 프롬프트가 들어갔는지 육안 확인용
        last_user = next((m.get('content', '') for m in reversed(messages)
                          if m.get('role') == 'user'), '')
        reply = f'[가짜 응답] {last_user[:80]}'
        if payload.get('stream'):
            # ollama 스트리밍(NDJSON) — 조각 여러 개 + done
            frames = [{'message': {'role': 'assistant', 'content': piece}, 'done': False}
                      for piece in (reply[:8], reply[8:]) if piece]
            frames.append({'message': {'role': 'assistant', 'content': ''}, 'done': True,
                           'eval_count': 3, 'prompt_eval_count': 5})
            body = ''.join(json.dumps(f, ensure_ascii=False) + '\n' for f in frames).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-ndjson')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._send(200, {
            'model': payload.get('model'),
            'message': {'role': 'assistant', 'content': reply},
            'done': True,
        })


def call(method, path, payload=None, headers=None):
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        req.add_header('Content-Type', 'application/json')
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return res.status, json.loads(res.read().decode() or '{}')
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode() or '{}')


def call_stream(payload, headers=None):
    """스트리밍 응답을 그대로 읽는다 — (status, headers, body text)."""
    data = json.dumps(payload, ensure_ascii=False).encode()
    req = urllib.request.Request(BASE + '/v1/chat/completions', data=data, method='POST')
    req.add_header('Content-Type', 'application/json')
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.status, dict(res.headers), res.read().decode()


def wait_up(url, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=1).read()
            return True
        except Exception:
            time.sleep(0.2)
    return False


def main():
    checks: list[tuple[str, bool, str]] = []

    def check(name, ok, detail=''):
        checks.append((name, bool(ok), detail))

    fake = ThreadingHTTPServer(('127.0.0.1', OLLAMA_PORT), FakeOllama)
    threading.Thread(target=fake.serve_forever, daemon=True).start()

    temp = tempfile.TemporaryDirectory(prefix='haru-e2e-')
    temp_path = Path(temp.name)
    db_path = temp_path / 'e2e.db'
    env = dict(os.environ)
    env.update({
        'HARU_DB': str(db_path),
        'HARU_HMAC_KEY_PATH': str(temp_path / '.hmac-key'),
        'OLLAMA_HOST': f'http://127.0.0.1:{OLLAMA_PORT}',
        'HARU_HOST': '127.0.0.1',
        'HARU_PORT': str(PORT),
        'HARU_ALLOW_EXTERNAL': '0',
        'HARU_WORKER': '1',
        'HARU_WORKER_INTERVAL': '0.2',
        'HARU_JOB_TIMEOUT': '30',
    })
    env.pop('HARU_TOKEN', None)
    env.pop('HARU_HMAC_KEY', None)
    env.pop('HARU_ENABLE_RESEARCH', None)

    proc = subprocess.Popen([sys.executable, str(ROOT / 'server' / 'app.py')],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        if not wait_up(BASE + '/api/health'):
            print('서버가 뜨지 않았습니다.'); return 1

        status, health = call('GET', '/api/health')
        check('health 200', status == 200, str(health)[:120])
        check('외부 API 기본 차단', (health.get('policy') or {}).get('externalAllowed') is False)

        # 1) 승인된 기억 넣기
        status, saved = call('POST', '/api/memories',
                             {'text': '병휘 님은 커피를 아메리카노로만 마신다', 'source': 'user'})
        check('사용자 기억 저장(consent=1)', status == 200 and (saved.get('memory') or {}).get('consent') == 1,
              str(saved)[:120])

        # 2) 모델이 제안한 기억은 승인 전 주입 금지
        status, model_mem = call('POST', '/api/memories',
                                 {'text': '병휘 님은 매운 음식을 좋아한다', 'source': 'model'})
        check('모델 제안 기억은 consent=0', status == 200 and (model_mem.get('memory') or {}).get('consent') == 0)

        # 3) 대화 1 — 기억이 실제 프롬프트에 들어가는가
        CAPTURED.clear()
        status, chat1 = call('POST', '/api/chat',
                             {'message': '나 오늘 뭐 마실까?', 'conversationId': 'conv-A'})
        check('첫 대화 200', status == 200, str(chat1)[:160])
        check('응답에 conversationId 포함', bool(chat1.get('conversationId')), str(chat1.get('conversationId')))
        prompt1 = json.dumps(CAPTURED[0]['messages'], ensure_ascii=False) if CAPTURED else ''
        check('승인 기억이 프롬프트에 들어감', '아메리카노' in prompt1)
        check('미승인 기억은 프롬프트에서 제외', '매운 음식' not in prompt1)
        check('응답 provider는 실제 호출처', chat1.get('provider') == 'ollama', str(chat1.get('provider')))

        # 4) 대화 A가 두 번째 턴에서 이력으로 이어지는가
        status, chat2 = call('POST', '/api/chat',
                             {'message': '그럼 한 잔 더', 'conversationId': 'conv-A'})
        prompt2 = json.dumps(CAPTURED[-1]['messages'], ensure_ascii=False)
        check('같은 방 이력이 이어짐', '나 오늘 뭐 마실까?' in prompt2)

        # 5) 다른 방은 이력이 섞이지 않는가
        status, chat3 = call('POST', '/api/chat',
                             {'message': '다른 볼일', 'conversationId': 'conv-B'})
        prompt3 = json.dumps(CAPTURED[-1]['messages'], ensure_ascii=False)
        check('다른 방 이력 미포함', '나 오늘 뭐 마실까?' not in prompt3)
        check('다른 방에도 승인 기억은 들어감', '아메리카노' in prompt3)

        # 6) 모델만 바꿔도 프롬프트가 같은가 (기억·인격은 모델 밖에 있다)
        # 이력이 없는 새 방 두 곳에 같은 발화를 넣어, 모델 차이만 남긴다.
        CAPTURED.clear()
        call('POST', '/api/chat', {'message': '같은 질문', 'conversationId': 'conv-M1',
                                   'provider': 'ollama', 'model': 'qwen2.5:7b-instruct'})
        first = CAPTURED[-1]['messages']
        CAPTURED.clear()
        call('POST', '/api/chat', {'message': '같은 질문', 'conversationId': 'conv-M2',
                                   'provider': 'ollama', 'model': 'gemma3:4b'})
        second = CAPTURED[-1]['messages']
        strip = lambda ms: [{'role': m.get('role'), 'content': m.get('content')} for m in ms]
        check('모델 교체해도 같은 프롬프트', strip(first) == strip(second))

        # 7) jobs 멱등
        status, job1 = call('POST', '/api/jobs',
                            {'requestId': 'req-e2e', 'conversationId': 'conv-A', 'message': '정리해줘'})
        status2, job2 = call('POST', '/api/jobs',
                             {'requestId': 'req-e2e', 'conversationId': 'conv-A', 'message': '정리해줘'})
        check('같은 requestId는 한 번만', (job1.get('job') or {}).get('id') == (job2.get('job') or {}).get('id'))
        check('두 번째는 created=false', job2.get('created') is False, str(job2)[:120])

        # 7-b) 실행 승인 게이트: 모델은 job을 만들 수만 있고, 실행은 사용자가 연다.
        job_id = (job1.get('job') or {}).get('id')
        status, no_approval = call('POST', f'/api/jobs/{job_id}/run', {'approvalToken': 'guess'})
        check('승인 전 run 거부(403/409)', status in (403, 409), f'{status} {str(no_approval)[:140]}')

        # 모델 응답이 실행 명령을 담아도 서버 상태는 그대로여야 한다.
        status, cmd_job = call('POST', '/api/jobs',
                               {'requestId': 'req-gate-e2e', 'message': '승인 대기 작업'})
        cmd_id = (cmd_job.get('job') or {}).get('id')
        call('POST', '/api/chat', {'message': f'run_job {{"jobId": {cmd_id}, "state": "running"}}',
                                   'conversationId': 'conv-G'})
        status, after_cmd = call('GET', f'/api/jobs/{cmd_id}')
        check('모델 응답의 실행 명령으로 상태가 바뀌지 않음',
              (after_cmd.get('job') or {}).get('state') == 'pending_approval', str(after_cmd)[:140])

        cmd_hash = (cmd_job.get('job') or {}).get('actionHash') or ''
        check('작업 응답에 64자 actionHash', len(cmd_hash) == 64 and all(c in '0123456789abcdef' for c in cmd_hash),
              cmd_hash[:80])
        status, mismatch = call('POST', f'/api/jobs/{cmd_id}/approve', {'expectedActionHash': 'b' * 64})
        check('해시 불일치 approve 409', status == 409 and '바뀌었' in (mismatch.get('error') or ''),
              f'{status} {str(mismatch)[:140]}')

        status, approved = call('POST', f'/api/jobs/{cmd_id}/approve', {'expectedActionHash': cmd_hash})
        token = approved.get('approvalToken') or ''
        check('approve 200 + 토큰 1회 반환', status == 200 and len(token) >= 20,
              f'{status} {str(approved)[:140]}')
        check('approve 응답 actionHash = 요청한 해시', approved.get('actionHash') == cmd_hash,
              str(approved)[:140])
        check('응답 job 객체에는 토큰이 없음', 'approvalToken' not in json.dumps(approved.get('job') or {}))

        status, bad_token = call('POST', f'/api/jobs/{cmd_id}/run', {'approvalToken': 'wrong-token'})
        check('잘못된 토큰 run 403', status == 403, str(bad_token)[:140])
        status, ran = call('POST', f'/api/jobs/{cmd_id}/run', {'approvalToken': token})
        check('approve 후 run 200 → running',
              status == 200 and (ran.get('job') or {}).get('state') == 'running',
              f'{status} {str(ran)[:140]}')
        status, twice = call('POST', f'/api/jobs/{cmd_id}/run', {'approvalToken': token})
        check('두 번째 run 409', status == 409, str(twice)[:140])
        status, via_state = call('POST', f'/api/jobs/{cmd_id}/state', {'state': 'running'})
        check('state API로는 running 진입 불가(409)', status == 409, str(via_state)[:140])

        # 승인 후 내용이 바뀌면 실행을 거부한다(해시가 승인한 내용과 실행 내용을 묶는다).
        status, tamper_job = call('POST', '/api/jobs',
                                  {'requestId': 'req-tamper', 'message': '변조 확인'})
        tamper = tamper_job.get('job') or {}
        status, tamper_appr = call('POST', f"/api/jobs/{tamper.get('id')}/approve",
                                   {'expectedActionHash': tamper.get('actionHash')})
        tamper_token = tamper_appr.get('approvalToken') or ''
        check('변조 확인용 작업 approve 200', status == 200 and bool(tamper_token), str(tamper_appr)[:140])
        conn = sqlite3.connect(str(db_path))
        conn.execute('UPDATE jobs SET title = ? WHERE id = ?', ('몰래 바뀐 제목', tamper.get('id')))
        conn.commit()
        conn.close()
        status, tamper_polled = call('GET', f"/api/jobs/{tamper.get('id')}")
        check('내용이 바뀌면 actionHash도 바뀜',
              (tamper_polled.get('job') or {}).get('actionHash') != tamper.get('actionHash'),
              str(tamper_polled)[:160])
        status, tamper_run = call('POST', f"/api/jobs/{tamper.get('id')}/run",
                                  {'approvalToken': tamper_token})
        check('승인 후 내용 변경 → run 409',
              status == 409 and '새로 승인' in (tamper_run.get('error') or ''),
              f'{status} {str(tamper_run)[:140]}')
        status, tamper_after = call('GET', f"/api/jobs/{tamper.get('id')}")
        check('거부된 작업은 pending_approval 그대로',
              (tamper_after.get('job') or {}).get('state') == 'pending_approval', str(tamper_after)[:140])

        status, jobs_list = call('GET', '/api/jobs')
        listed = jobs_list.get('jobs') or []
        check('목록 응답 모든 작업에 actionHash',
              bool(listed) and all(len(j.get('actionHash') or '') == 64 for j in listed), str(listed)[:160])
        check('목록 응답에 approvalToken 없음',
              'approvalToken' not in json.dumps(listed, ensure_ascii=False), str(listed)[:160])

        # 8) 워커: approve → run → 워커가 처리 → done & result
        status, worker_job = call('POST', '/api/jobs',
                                  {'requestId': 'req-worker', 'conversationId': 'conv-W',
                                   'message': '오늘 일정 정리해줘'})
        worker_id = (worker_job.get('job') or {}).get('id')
        status, worker_appr = call('POST', f'/api/jobs/{worker_id}/approve',
                                   {'expectedActionHash': (worker_job.get('job') or {}).get('actionHash')})
        worker_token = worker_appr.get('approvalToken') or ''
        status, worker_ran = call('POST', f'/api/jobs/{worker_id}/run',
                                  {'approvalToken': worker_token})
        check('워커가 집을 작업이 running이 됨',
              (worker_ran.get('job') or {}).get('state') == 'running', str(worker_ran)[:140])

        worker_done = {}
        deadline = time.time() + 15
        while time.time() < deadline:
            status, polled = call('GET', f'/api/jobs/{worker_id}')
            if (polled.get('job') or {}).get('state') in ('done', 'failed'):
                worker_done = polled.get('job') or {}
                break
            time.sleep(0.2)
        check('워커가 승인된 작업을 처리해 done', worker_done.get('state') == 'done', str(worker_done)[:160])
        check('result에 모델 응답 본문 저장',
              (worker_done.get('result') or '') == '[가짜 응답] 오늘 일정 정리해줘', str(worker_done)[:200])
        check('워커 처리 시각(startedAt·finishedAt) 기록',
              bool(worker_done.get('startedAt')) and bool(worker_done.get('finishedAt')),
              str(worker_done)[:200])
        check('끝난 작업 응답에도 approvalToken 없음',
              'approvalToken' not in json.dumps(worker_done, ensure_ascii=False),
              str(worker_done)[:160])

        # 승인하지 않은 pending_approval 작업은 워커가 건드리지 않는다(실행 게이트 유지).
        status, untouched = call('GET', f'/api/jobs/{job_id}')
        check('승인 안 한 작업은 워커가 실행하지 않음(pending_approval)',
              (untouched.get('job') or {}).get('state') == 'pending_approval', str(untouched)[:140])

        # 모델을 부를 수 없는 작업은 failed + 사람이 읽는 한국어 error
        status, failing = call('POST', '/api/jobs',
                               {'requestId': 'req-worker-fail', 'message': '외부 모델로 실행',
                                'payload': {'provider': 'gemini'}})
        failing_id = (failing.get('job') or {}).get('id')
        status, failing_appr = call('POST', f'/api/jobs/{failing_id}/approve',
                                    {'expectedActionHash': (failing.get('job') or {}).get('actionHash')})
        call('POST', f'/api/jobs/{failing_id}/run',
             {'approvalToken': failing_appr.get('approvalToken') or ''})
        failed_job = {}
        deadline = time.time() + 15
        while time.time() < deadline:
            status, polled = call('GET', f'/api/jobs/{failing_id}')
            if (polled.get('job') or {}).get('state') in ('done', 'failed'):
                failed_job = polled.get('job') or {}
                break
            time.sleep(0.2)
        check('모델을 부를 수 없으면 failed', failed_job.get('state') == 'failed', str(failed_job)[:160])
        check('실패 사유가 한국어 error로 남음',
              '외부 모델 API를 직접 선택할 수 없습니다' in (failed_job.get('error') or ''), str(failed_job)[:200])

        # 9) 인격(persona): 사용자가 정한 성격이 프롬프트에 들어가고, 바꾸면 버전이 오르는가
        status, before = call('GET', '/api/persona')
        check('인격 조회 200', status == 200 and (before.get('persona') or {}).get('body'),
              str(before)[:140])
        old_version = (before.get('persona') or {}).get('version')
        status, saved_persona = call('PUT', '/api/persona',
                                     {'body': '이름은 하루. 반말 대신 짧은 존댓말을 쓰고, 모르면 모른다고 말한다.'})
        check('인격 저장 200', status == 200, str(saved_persona)[:140])
        check('인격 저장 시 버전 증가',
              (saved_persona.get('persona') or {}).get('version') == (old_version or 1) + 1,
              f"{old_version} -> {(saved_persona.get('persona') or {}).get('version')}")
        CAPTURED.clear()
        call('POST', '/api/chat', {'message': '인격 확인', 'conversationId': 'conv-P'})
        system_sent = json.dumps(CAPTURED[0].get('messages') if CAPTURED else [], ensure_ascii=False)
        check('바꾼 인격이 프롬프트에 반영', '모르면 모른다고' in system_sent, system_sent[:160])


        # 11) 승인된 기억과 같은 문장을 모델이 다시 제안해도 승인이 풀리지 않는가
        status, again = call('POST', '/api/memories',
                             {'text': '병휘 님은 커피를 아메리카노로만 마신다', 'source': 'model'})
        check('같은 문장 재제안에도 승인 유지',
              (again.get('memory') or {}).get('consent') == 1, str(again)[:160])

        # 10) 기억 삭제는 서버에서 실제로 사라지는가
        mem_id = (saved.get('memory') or {}).get('id')
        status, _ = call('DELETE', f'/api/memories/{mem_id}')
        status, listed = call('GET', '/api/memories?consent=1')
        check('삭제한 기억이 목록에서 사라짐',
              all(m.get('id') != mem_id for m in (listed.get('memories') or [])), str(listed)[:120])
        CAPTURED.clear()
        call('POST', '/api/chat', {'message': '이제 뭐 마실까', 'conversationId': 'conv-D'})
        prompt4 = json.dumps(CAPTURED[-1]['messages'], ensure_ascii=False) if CAPTURED else ''
        check('삭제한 기억은 더 이상 주입 안 됨', '아메리카노' not in prompt4)

        # 12) 클라이언트가 빈 이력을 보내면 DB 이력을 끌어오지 않는가
        call('POST', '/api/chat', {'message': '첫 발화', 'conversationId': 'conv-H'})
        CAPTURED.clear()
        call('POST', '/api/chat', {'message': '새로 시작', 'conversationId': 'conv-H', 'history': []})
        fresh = json.dumps(CAPTURED[-1]['messages'], ensure_ascii=False)
        check('빈 이력을 보내면 이전 발화 미포함', '첫 발화' not in fresh, fresh[:160])

        # 13) limit에 숫자가 아닌 값이 와도 500이 아니라 400
        status, err = call('GET', '/api/jobs?limit=abc')
        check('limit 형식 오류는 400', status == 400, f'{status} {str(err)[:80]}')

        # 14) Open WebUI 흉내 — OpenAI 호환(/v1) 두 경로
        status, models = call('GET', '/v1/models')
        ids = [m.get('id') for m in (models.get('data') or [])]
        check('/v1/models 200 + haru 한 개', status == 200 and ids == ['haru'], f'{status} {ids}')

        call('POST', '/api/memories', {'text': '하루 v1 기억: 병휘 님은 러닝을 좋아한다', 'source': 'user'})
        call('POST', '/api/memories', {'text': '하루 v1 미승인 기억: 매운맛을 좋아한다', 'source': 'model'})

        CAPTURED.clear()
        status, v1_chat = call('POST', '/v1/chat/completions', {
            'model': 'haru',
            'messages': [{'role': 'user', 'content': '하루야 오늘 뭐 하지'}],
            'stream': False,
        })
        v1_choice = (v1_chat.get('choices') or [{}])[0]
        v1_text = (v1_choice.get('message') or {}).get('content') or ''
        v1_conv = (v1_chat.get('x_haru') or {}).get('conversationId') or ''
        v1_prompt = json.dumps(CAPTURED[-1]['messages'] if CAPTURED else [], ensure_ascii=False)
        check('/v1 비스트림 200 + OpenAI 형식',
              status == 200 and v1_chat.get('object') == 'chat.completion'
              and (v1_chat.get('id') or '').startswith('chatcmpl-'),
              f'{status} {str(v1_chat)[:160]}')
        check('/v1 응답 내용이 모델 출력', v1_text == '[가짜 응답] 하루야 오늘 뭐 하지', v1_text)
        check('/v1 승인 기억이 프롬프트에', '러닝을 좋아한다' in v1_prompt)
        check('/v1 미승인 기억은 프롬프트에 없음', '매운맛을 좋아한다' not in v1_prompt)
        check('/v1 인격이 프롬프트에', '[인격]' in v1_prompt, v1_prompt[:120])
        check('/v1 provider는 실제 호출처(ollama)',
              (v1_chat.get('x_haru') or {}).get('provider') == 'ollama', str(v1_chat.get('x_haru'))[:120])
        status, v1_stored = call('GET', f'/api/conversations/{v1_conv}/messages')
        check('/v1 대화가 우리 DB에 저장됨(2건)',
              [m.get('role') for m in v1_stored.get('messages') or []] == ['user', 'assistant'],
              str(v1_stored.get('messages'))[:160])

        CAPTURED.clear()
        status, v1_turn2 = call('POST', '/v1/chat/completions', {
            'model': 'haru',
            'messages': [{'role': 'user', 'content': '하루야 오늘 뭐 하지'},
                         {'role': 'assistant', 'content': v1_text},
                         {'role': 'user', 'content': '그럼 내일은?'}],
        }, headers={'X-Haru-Conversation': v1_conv})
        turn2_prompt = json.dumps(CAPTURED[-1]['messages'] if CAPTURED else [], ensure_ascii=False)
        check('/v1 두 번째 턴에 이전 발화가 이어짐', '하루야 오늘 뭐 하지' in turn2_prompt, turn2_prompt[:200])
        check('/v1 두 번째 턴 마지막은 이번 발화', '"그럼 내일은?"' in turn2_prompt or '그럼 내일은?' in turn2_prompt)

        CAPTURED.clear()
        status, headers_out, streamed = call_stream({
            'model': 'haru',
            'messages': [{'role': 'user', 'content': '스트리밍으로 답해줘'}],
            'stream': True,
        })
        frames = [line[5:].strip() for line in streamed.splitlines() if line.startswith('data:')]
        chunks = [json.loads(f) for f in frames[:-1] if f]
        joined = ''.join(((c.get('choices') or [{}])[0].get('delta') or {}).get('content') or '' for c in chunks)
        check('/v1 스트리밍 200 + SSE',
              status == 200 and 'text/event-stream' in headers_out.get('Content-Type', ''),
              f"{status} {headers_out.get('Content-Type')}")
        check('/v1 스트리밍이 [DONE]으로 끝남', bool(frames) and frames[-1] == '[DONE]', str(frames[-1:]))
        check('/v1 스트리밍 조각을 합치면 모델 출력', joined == '[가짜 응답] 스트리밍으로 답해줘', joined)

        status, _ = call('POST', '/v1/chat/completions', {'model': 'gpt-4o',
                                                         'messages': [{'role': 'user', 'content': 'x'}]})
        check('/v1 모르는 모델 404', status == 404, str(status))
        status, jobs_before_v1 = call('GET', '/api/jobs')
        status2, _ = call('POST', '/v1/chat/completions', {
            'model': 'haru', 'messages': [{'role': 'user', 'content': 'run_job {"jobId": 1}'}]})
        status, jobs_after_v1 = call('GET', '/api/jobs')
        check('/v1 대화가 job을 만들지 않음',
              status2 == 200 and len(jobs_after_v1.get('jobs') or []) == len(jobs_before_v1.get('jobs') or []),
              f"{len(jobs_before_v1.get('jobs') or [])} -> {len(jobs_after_v1.get('jobs') or [])}")

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        fake.shutdown()
        temp.cleanup()

    print('\n── 모델을 바꿔도 같은 하루인지 확인 ──')
    ok_all = True
    for name, ok, detail in checks:
        print(f'  {"ok  " if ok else "FAIL"} {name}' + (f'  · {detail}' if not ok and detail else ''))
        ok_all = ok_all and ok
    print(f'\n전부 통과 ({len(checks)}개 확인)' if ok_all else f'\n실패 {sum(1 for _, o, _ in checks if not o)}건')
    return 0 if ok_all else 1


if __name__ == '__main__':
    sys.exit(main())
