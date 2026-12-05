"""
title: HARU 문서 질의응답
description: 개인 Open WebUI의 텍스트 첨부를 로컬 HARU로 전달합니다.
version: 0.1.0
"""
import base64
import hashlib
import json
import logging
import os
import re
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import PurePath
from urllib.parse import urlsplit

import httpx
from anyio import CancelScope
from open_webui.models.files import Files
from starlette.responses import StreamingResponse


log = logging.getLogger(__name__)


async def read_document(files, user_id):
    if not isinstance(files, list) or len(files) != 1:
        raise ValueError('질문과 함께 텍스트 파일 한 개를 선택하세요.')
    item = files[0]
    if not isinstance(item, dict) or item.get('type') != 'file' or not isinstance(item.get('id'), str):
        raise ValueError('업로드한 파일을 선택하세요.')
    record = await Files.get_file_by_id_and_user_id(item['id'], user_id)
    if not record or record.user_id != user_id:
        raise ValueError('이 계정에서 열 수 있는 첨부를 선택하세요.')
    if PurePath(record.filename).suffix.lower() not in ('.txt', '.md'):
        raise ValueError('현재 TXT와 Markdown 파일을 지원합니다.')
    text = (record.data or {}).get('content')
    if not isinstance(text, str) or not text.strip():
        raise ValueError('텍스트 추출이 끝난 파일을 선택하세요.')
    raw = text.encode('utf-8')
    if len(raw) > 10 * 1024 * 1024:
        raise ValueError('첨부 본문은 최대 10MB입니다.')
    return {'filename': record.filename, 'content_b64': base64.b64encode(raw).decode('ascii')}


@asynccontextmanager
async def completion(client, upload, question, stream):
    result = await client.post('/api/attachments', json=upload)
    result.raise_for_status()
    aid = result.json()['attachment']['id']
    if not isinstance(aid, str) or not re.fullmatch('[0-9a-f]{32}', aid):
        raise ValueError('HARU 첨부 ID를 확인할 수 없습니다.')
    payload = {'model': 'haru', 'stream': stream, 'haru_attachments': [aid],
               'messages': [{'role': 'user', 'content': question}]}
    async with AsyncExitStack() as stack:
        try:
            response = await stack.enter_async_context(
                client.stream('POST', '/v1/chat/completions', json=payload))
            response.raise_for_status()
        finally:
            # HARU loads the excerpt before sending headers. Release its temporary
            # file even if the caller never finishes consuming the response.
            with CancelScope(shield=True):
                try:
                    deleted = await client.delete('/api/attachments/' + aid, timeout=5)
                    if deleted.status_code != 404:
                        deleted.raise_for_status()
                except httpx.HTTPError:
                    log.warning('HARU 임시 첨부 삭제 실패 (ID %s)', aid)
        yield response


class Pipe:
    async def pipe(self, body: dict, __user__: dict, __files__: list,
                   __chat_id__: str, __metadata__: dict, __task__=None):
        owner = os.environ.get('HARU_WEBUI_USER_ID')
        if not owner or (__user__ or {}).get('id') != owner:
            raise ValueError('개인 HARU에 연결한 Open WebUI 계정이 필요합니다.')
        if __task__ or not isinstance(__chat_id__, str) or not __chat_id__.strip():
            raise ValueError('저장된 대화방에서 문서에 관해 질문하세요.')
        # Open WebUI saves this before adding retrieval snippets to messages.
        question = (__metadata__ or {}).get('base_user_prompt')
        if not isinstance(question, str) or not question.strip() or len(question) > 4000:
            raise ValueError('문서에 관한 질문을 4000자 이내로 입력하세요.')
        url = os.environ.get('HARU_WEBUI_URL', 'http://127.0.0.1:8000')
        parts = urlsplit(url)
        if (parts.scheme not in ('http', 'https') or parts.username or parts.password
                or parts.hostname not in ('localhost', '127.0.0.1', '::1', 'host.docker.internal')
                or parts.path not in ('', '/') or parts.query or parts.fragment):
            raise ValueError('HARU_WEBUI_URL에 로컬 HARU 서버 주소를 설정하세요.')
        token = os.environ.get('HARU_TOKEN')
        if not token:
            raise ValueError('Open WebUI 서버에 HARU_TOKEN을 설정하세요.')

        upload = await read_document(__files__, owner)
        room = hashlib.sha256(json.dumps([owner, __chat_id__]).encode()).hexdigest()
        options = dict(base_url=url, headers={'X-Haru-Token': token, 'X-Haru-Conversation': room},
                       timeout=httpx.Timeout(180, connect=5), trust_env=False, follow_redirects=False)
        if not body.get('stream'):
            async with httpx.AsyncClient(**options) as client:
                async with completion(client, upload, question, False) as response:
                    return json.loads(await response.aread())

        async def events():
            try:
                async with httpx.AsyncClient(**options) as client:
                    async with completion(client, upload, question, True) as response:
                        if response.headers.get('content-type', '').split(';')[0] != 'text/event-stream':
                            raise ValueError('HARU 스트리밍 응답 형식을 확인하세요.')
                        async for chunk in response.aiter_bytes():
                            yield chunk
            except (httpx.HTTPError, ValueError, KeyError):
                error = {'error': {'message': 'HARU 문서 응답을 완료하지 못했습니다.',
                                   'code': 'haru_document_stream_failed'}}
                yield ('data: ' + json.dumps(error) + '\n\ndata: [DONE]\n\n').encode()

        return StreamingResponse(events(), media_type='text/event-stream')
