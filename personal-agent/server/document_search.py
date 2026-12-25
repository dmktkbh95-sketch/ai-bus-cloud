"""Explicit offline lexical document lookup, not generated answers or model routing.

The V1 handler requires an authenticated token, HARU_DOCUMENT_SEARCH=1,
model=haru-document-search, a boolean stream and one owner-bound TXT/MD attachment.
The feature is off by default and does not use or persist model conversation context.
"""
import json
import re

from document_qa_context import MAX_BYTES, MAX_CHARS, prepare_document_context

MODEL = 'haru-document-search'
WINDOW = 500
LIMIT = 3


def document_search_reply(con, root, payload, owner):
    if type(payload) is not dict or payload.get('model') != MODEL or type(payload.get('stream')) is not bool:
        raise ValueError('invalid_document_search_request')
    prepared = prepare_document_context(con, root, dict(payload, model='haru'), owner)
    content = json.loads(prepared['context']['messages'][0]['content'])
    doc = content['document']
    return _search(content['question'], doc['text'], doc['truncated'], '[원문 검색 · 생성형 답변 아님]')


def search_extracted_text(question, text):
    """Search an explicitly owner-bound WebUI extracted text, not original bytes."""
    if (type(question) is not str or not question.strip() or len(question) > 4000
            or type(text) is not str or not text.strip() or len(text) > MAX_BYTES):
        raise ValueError('invalid_extracted_search')
    try:
        question.encode('utf-8', errors='strict')
        if len(text.encode('utf-8', errors='strict')) > MAX_BYTES:
            raise ValueError('file_too_large')
    except UnicodeError as exc:
        raise ValueError('invalid_unicode') from exc
    return _search(question, text[:MAX_CHARS], len(text) > MAX_CHARS,
                   '[추출 텍스트 검색 · 원본 검증 및 생성형 답변 아님]')


def _search(question, text, truncated, label):
    terms = list(dict.fromkeys(re.findall(r'[^\W_]+', question.casefold())))[:64]
    terms = [term for term in terms if len(term) >= 2]
    candidates = []
    for line_number, line in enumerate(text.splitlines(), 1):
        for start in range(0, len(line), WINDOW):
            excerpt = line[start:start + WINDOW]
            norm = excerpt.casefold()
            score = sum(term in norm for term in terms)
            if not score:
                continue
            item = {'line': line_number, 'text': excerpt}
            if len(line) > WINDOW:
                item['offset'] = start
            candidates.append((-score, line_number, start, item))
    candidates.sort(key=lambda item: item[:3])
    snippets = [item[3] for item in candidates[:LIMIT]]
    answer = [label]
    if snippets:
        for item in snippets:
            label = f"{item['line']}행"
            if 'offset' in item:
                label += f" · {item['offset']+1}자부터"
            # Indented literal block prevents document Markdown from rendering as links/images.
            answer.append(f"{label}:\n\n    {item['text']}")
    else:
        answer.append('검색어가 일치하는 원문을 찾지 못했습니다. 다른 검색어로 다시 확인해 주세요.')
    if truncated:
        answer.append('문서의 앞 20,000자만 검색한 결과입니다.')
    return {'mode': 'extractive', 'matched': bool(snippets), 'snippets': snippets,
            'answer': '\n\n'.join(answer), 'truncated': truncated}
