"""
title: HARU 로컬 문서 검색
description: 선택한 개인 TXT/MD/CSV/JSON/LOG의 추출된 본문만 로컬 검색합니다. 생성형 답변이 아닙니다.
version: 0.3.0
"""
import base64
import os
from collections.abc import Mapping

from document_search import search_extracted_text
from webui_document_contract import prepare_text_upload, selected_file_id


class Pipe:
    async def pipe(self, body: dict, __user__: dict, __files__: list,
                   __metadata__: dict, __task__=None):
        # Open WebUI injects the authenticated user; never trust a body user ID.
        owner = os.environ.get('HARU_WEBUI_USER_ID')
        if (os.environ.get('HARU_WEBUI_DOCUMENT_SEARCH') != '1'
                or not owner or owner != owner.strip() or len(owner) > 256
                or any(ord(c) < 32 or ord(c) == 127 for c in owner)
                or not isinstance(__user__, Mapping) or __user__.get('id') != owner):
            raise ValueError('개인 HARU 문서 검색이 비활성화되었거나 접근할 수 없습니다.')
        if __task__ is not None:
            raise ValueError('일반 대화의 명시적 문서 질문만 지원합니다.')
        question = __metadata__.get('base_user_prompt') if isinstance(__metadata__, Mapping) else None
        if type(question) is not str or not question.strip() or len(question) > 4000:
            raise ValueError('문서 검색어를 4000자 이내로 입력하세요.')
        try:
            question.encode('utf-8', errors='strict')
            file_id = selected_file_id(__files__)
        except (ValueError, UnicodeError):
            raise ValueError('문서 검색어와 텍스트 첨부(TXT/MD/CSV/JSON/LOG)를 확인하세요.') from None
        try:
            from open_webui.models.files import Files
            record = await Files.get_file_by_id_and_user_id(file_id, owner)
            if record is None:
                raise ValueError('not_found')
            # Project only trusted fields, then double-check both bindings.
            data = {'id': record.id, 'user_id': record.user_id,
                    'filename': record.filename, 'data': record.data}
            upload = prepare_text_upload(owner, file_id, data)
            text = base64.b64decode(upload['content_b64'], validate=True).decode('utf-8')
            return search_extracted_text(question, text)['answer']
        except Exception:
            # Host implementations may include file contents in exception details.
            raise ValueError('선택한 개인 텍스트 문서를 확인할 수 없습니다.') from None
