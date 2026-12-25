"""Explicit offline lexical document lookup, not generated answers or model routing.

The V1 handler requires an authenticated token, HARU_DOCUMENT_SEARCH=1,
model=haru-document-search, a boolean stream and one owner-bound UTF-8 TXT/MD/CSV/JSON/LOG attachment.
The feature is off by default and does not use or persist model conversation context.
"""
import re

from document_qa_context import MAX_BYTES, read_selected_document

MODEL = 'haru-document-search'
WINDOW = 500
STRIDE = WINDOW // 2
LIMIT = 3
# Local lexical search may inspect more of the verified file than model context.
SEARCH_CHARS = 200000


def document_search_reply(con, root, payload, owner):
    if type(payload) is not dict or payload.get('model') != MODEL or type(payload.get('stream')) is not bool:
        raise ValueError('invalid_document_search_request')
    question, _, text = read_selected_document(con, root, dict(payload, model='haru'), owner, lexical_only=True)
    return _search(question, text[:SEARCH_CHARS], len(text) > SEARCH_CHARS,
                   '[원문 검색 · 생성형 답변 아님]')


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
    return _search(question, text[:SEARCH_CHARS], len(text) > SEARCH_CHARS,
                   '[추출 텍스트 검색 · 원본 검증 및 생성형 답변 아님]')


def _search(question, text, truncated, label):
    terms = list(dict.fromkeys(re.findall(r'[^\W_]+', question.casefold())))[:64]
    terms = [term for term in terms if len(term) >= 2]
    lines = text.splitlines()
    snippets = []
    def candidates():
        for line_number, line in enumerate(lines, 1):
            for start in range(0, len(line), STRIDE):
                excerpt = line[start:start + WINDOW]
                end = start + len(excerpt)
                # Exclude previously selected source spans, not just equal text.
                if not any(item['line'] == line_number
                           and start < item.get('offset', 0) + len(item['text'])
                           and item.get('offset', 0) < end for item in snippets):
                    norm = excerpt.casefold()
                    score = sum(term in norm for term in terms)
                    if score:
                        item = {'line': line_number, 'text': excerpt}
                        if len(line) > WINDOW:
                            item['offset'] = start
                        yield (-score, line_number, start, item)
                if end == len(line):
                    break
    # Overlapping windows recover ordinary terms crossing a 500-character
    # partition. Greedily select up to three disjoint source spans with bounded
    # memory; at most three passes over the already capped document.
    for _ in range(LIMIT):
        best = min(candidates(), key=lambda item: item[:3], default=None)
        if best is None:
            break
        snippets.append(best[3])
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
        answer.append('문서의 앞 200,000자만 검색한 결과입니다.')
    return {'mode': 'extractive', 'matched': bool(snippets), 'snippets': snippets,
            'answer': '\n\n'.join(answer), 'truncated': truncated}
