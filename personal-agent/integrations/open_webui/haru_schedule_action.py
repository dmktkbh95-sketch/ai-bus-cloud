"""
title: HARU 내부 일정 승인
description: 현재 대화방에서 승인 대기 중인 내부 일정을 확인하고 반영합니다.
version: 0.1.0
"""
import hashlib
import json
import os
from urllib.parse import urlsplit

import httpx


async def notify(emitter, message):
    await emitter({'type': 'notification', 'data': {'type': 'info', 'content': message}})


class Action:
    async def action(self, body: dict, __user__: dict, __event_call__, __event_emitter__):
        owner = os.environ.get('HARU_WEBUI_USER_ID')
        token = os.environ.get('HARU_TOKEN')
        if not token or not owner or (__user__ or {}).get('id') != owner:
            raise ValueError('개인 HARU에 연결한 Open WebUI 계정이 필요합니다.')
        chat_id = body.get('chat_id')
        if not isinstance(chat_id, str) or not chat_id.strip() or not __event_call__:
            raise ValueError('열려 있는 대화방에서 일정을 확인하세요.')
        room = hashlib.sha256(json.dumps([owner, chat_id]).encode()).hexdigest()
        url = os.environ.get('HARU_WEBUI_URL', 'http://127.0.0.1:8000')
        parts = urlsplit(url)
        if (parts.scheme not in ('http', 'https') or parts.username or parts.password
                or parts.hostname not in ('localhost', '127.0.0.1', '::1', 'host.docker.internal')
                or parts.path not in ('', '/') or parts.query or parts.fragment):
            raise ValueError('로컬 HARU 서버 주소를 확인하세요.')
        async with httpx.AsyncClient(base_url=url, headers={'X-Haru-Token': token},
                                     timeout=10, trust_env=False, follow_redirects=False) as client:
            response = await client.get('/api/jobs', params={'state': 'pending_approval',
                                                             'conversationId': room, 'limit': 200})
            response.raise_for_status()
            jobs = {str(job['id']): job for job in response.json()['jobs']
                    if job.get('conversationId') == room and job.get('state') == 'pending_approval'}
            if not jobs:
                await notify(__event_emitter__, '이 대화에 승인 대기 중인 일정이 없습니다.')
                return
            if len(jobs) == 1:
                selected = next(iter(jobs))
            else:
                selected = await __event_call__({'type': 'input', 'data': {
                    'title': '확인할 작업 번호', 'message': ', '.join(jobs),
                    'placeholder': '작업 번호'}})
                if selected is False or selected is None:
                    return
                if not isinstance(selected, str) or selected.strip() not in jobs:
                    raise ValueError('목록에 있는 작업 번호를 선택하세요.')
                selected = selected.strip()
            path = '/api/jobs/' + selected
            response = await client.get(path + '/approval-preview')
            response.raise_for_status()
            preview = response.json()
            digest = jobs[selected]['actionHash']
            if (preview['scope'] != 'haru_local_only' or preview['conversationId'] != room
                    or str(preview['jobId']) != selected or preview['actionHash'] != digest):
                raise ValueError('일정 내용이 바뀌었습니다. 다시 확인하세요.')
            schedule = preview['schedule']
            if preview['intent'] == 'schedule_create':
                title = 'HARU 내부 일정 등록'
                details = (f"제목 {json.dumps(schedule['title'], ensure_ascii=False)}\n"
                           f"일시 {schedule['datetime']}")
            elif preview['intent'] == 'schedule_cancel':
                title = 'HARU 내부 일정 취소'
                details = f"취소할 일정 제목 {json.dumps(schedule['target'], ensure_ascii=False)}"
            else:
                raise ValueError('지원되지 않는 일정 작업입니다.')
            answer = await __event_call__({'type': 'confirmation', 'data': {
                'title': title, 'message': f'작업 #{selected}\n{details}'}})
            if answer is not True:
                await notify(__event_emitter__, '일정을 변경하지 않았습니다.')
                return
            grant = await client.post(path + '/approve', json={'expectedActionHash': digest})
            grant.raise_for_status()
            approved = grant.json()
            if approved['actionHash'] != digest:
                raise ValueError('승인한 일정 내용을 확인할 수 없습니다.')
            result = await client.post(path + '/run', json={'approvalToken': approved['approvalToken']})
            result.raise_for_status()
            finished = result.json()['job']
            if finished['id'] != preview['jobId'] or finished['state'] != 'done':
                raise ValueError('HARU에서 일정 처리 결과를 확인하세요.')
            await notify(__event_emitter__, f'{title} 완료 (작업 #{selected})')
