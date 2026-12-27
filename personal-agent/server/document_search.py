"""Explicit offline lexical document lookup, not generated answers or model routing.

The V1 handler requires an authenticated token, HARU_DOCUMENT_SEARCH=1,
model=haru-document-search, a boolean stream and one owner-bound UTF-8 TXT/MD/CSV/JSON/LOG attachment.
The feature is off by default and does not use or persist model conversation context.
"""
import base64
import binascii
import csv
import io
import re
from importlib import metadata

from pathlib import PurePath

from document_qa_context import MAX_BYTES, read_selected_document, OWNER, ATTACHMENT, SEARCH_TEXT_EXTENSIONS

MODEL = 'haru-document-search'
WINDOW = 500
STRIDE = WINDOW // 2
LIMIT = 3
# Local lexical search may inspect more of the verified file than model context.
SEARCH_CHARS = 200000


UPLOAD_MAX_BYTES = 2 * 1024 * 1024


def prepare_search_upload(payload):
    """Strict bounded UTF-8 text only, before any attachment persistence."""
    if type(payload) is not dict or set(payload) != {'filename','content_b64'}:
        raise ValueError('invalid_upload')
    name, encoded = payload['filename'], payload['content_b64']
    if (type(name) is not str or not 0 < len(name) <= 200 or name != name.strip()
            or any(ch in name for ch in ('/', chr(92), '..'))
            or any(ord(ch)<32 or ord(ch)==127 for ch in name)
            or PurePath(name).suffix.lower() not in SEARCH_TEXT_EXTENSIONS
            or type(encoded) is not str or not 0 < len(encoded) <= ((UPLOAD_MAX_BYTES+2)//3)*4):
        raise ValueError('invalid_upload')
    try:
        raw = base64.b64decode(encoded, validate=True)
        text = raw.decode('utf-8', errors='strict')
        name.encode('utf-8', errors='strict')
    except (ValueError, binascii.Error, UnicodeError) as exc:
        raise ValueError('invalid_upload') from exc
    if (not 0 < len(raw) <= UPLOAD_MAX_BYTES or base64.b64encode(raw).decode('ascii') != encoded
            or not text.strip() or chr(0) in text):
        raise ValueError('invalid_upload')
    return name, raw


def list_search_sources(con, owner):
    """Recent eligible metadata only. Search separately verifies original bytes."""
    if type(owner) is not str or not OWNER.fullmatch(owner):
        raise ValueError('authenticated_owner_required')
    markers = ','.join('?' for _ in SEARCH_TEXT_EXTENSIONS)
    rows = con.execute(
        'SELECT id,filename,ext,size FROM attachments WHERE owner=? AND ext IN (' +
        markers + ') AND size>0 AND size<=? ORDER BY created_at DESC,id DESC LIMIT 50',
        (owner, *SEARCH_TEXT_EXTENSIONS, MAX_BYTES),
    ).fetchall()
    return [{'id': aid,'filename': name,'size': size} for aid,name,ext,size in rows
            if type(aid) is str and ATTACHMENT.fullmatch(aid) and type(name) is str
            and 0 < len(name) <= 200 and name == name.strip()
            and not any(ch in name for ch in ('/', chr(92), '..'))
            and not any(ord(ch)<32 or ord(ch)==127 for ch in name)
            and PurePath(name).suffix.lower()==ext and type(size) is int]


def document_search_reply(con, root, payload, owner, *, include_suggestions=False):
    if type(payload) is not dict or payload.get('model') != MODEL or type(payload.get('stream')) is not bool:
        raise ValueError('invalid_document_search_request')
    question, _, text = read_selected_document(con, root, dict(payload, model='haru'), owner, lexical_only=True)
    result = _search(question, text[:SEARCH_CHARS], len(text) > SEARCH_CHARS,
                     '[원문 검색 · 생성형 답변 아님]')
    if include_suggestions:
        result['suggestions'] = [] if result['matched'] else _similar_word(question,text[:SEARCH_CHARS])
    return result


PREVIEW_CHARS = 4000
CSV_TABLE_MAX_CHARS = 200000
CSV_TABLE_ROWS = 12
CSV_TABLE_COLUMNS = 16
CSV_TABLE_CELL_CHARS = 160


def _csv_table(text):
    """Literal comma-delimited sample; never evaluate formulas or infer headers."""
    if len(text) > CSV_TABLE_MAX_CHARS:
        return None
    rows = []
    truncated = False
    try:
        reader = csv.reader(io.StringIO(text, newline=''), strict=True)
        for row in reader:
            if len(rows) == CSV_TABLE_ROWS:
                truncated = True
                break
            if len(row) > CSV_TABLE_COLUMNS or any(len(cell) > CSV_TABLE_CELL_CHARS for cell in row):
                truncated = True
            rows.append([cell[:CSV_TABLE_CELL_CHARS] for cell in row[:CSV_TABLE_COLUMNS]])
    except csv.Error:
        return None
    return {'rows': rows, 'truncated': truncated} if rows else None

def preview_search_source(con, root, payload, owner):
    """Explicit original preview; owner/digest checks identical to lexical search."""
    if type(payload) is not dict or set(payload) != {'attachmentId'}:
        raise ValueError('invalid_document_preview')
    aid = payload['attachmentId']
    request = {'model': 'haru', 'stream': False, 'haru_attachments': [aid],
               'messages': [{'role': 'user', 'content': 'preview'}]}
    _, name, text = read_selected_document(con, root, request, owner, lexical_only=True)
    result = {'attachmentId': aid, 'filename': name, 'text': text[:PREVIEW_CHARS],
              'truncated': len(text) > PREVIEW_CHARS}
    if PurePath(name).suffix.lower() == '.csv':
        result['table'] = _csv_table(text)
    return result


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


def _one_edit(left, right):
    """Exact bounded one-edit predicate, including adjacent transposition."""
    if left == right or abs(len(left)-len(right)) > 1:
        return False
    if len(left) == len(right):
        diffs = [i for i,(a,b) in enumerate(zip(left,right)) if a != b]
        return (len(diffs)==1 or (len(diffs)==2 and diffs[1]==diffs[0]+1 and
                left[diffs[0]]==right[diffs[1]] and left[diffs[1]]==right[diffs[0]]))
    if len(left) > len(right):
        left,right = right,left
    pos = next((i for i,(a,b) in enumerate(zip(left,right)) if a!=b),len(left))
    return left[pos:]==right[pos+1:]


def _similar_word(query, text):
    """Optional pinned RapidFuzz; no provider, indexing or invented suggestions.

    Only a single alphabetic 4..32-character query is eligible. Candidates
    come from the already owner-verified, bounded original, not other files.
    Return at most three one-edit alternatives in source order.
    """
    term = query.strip()
    if not 4 <= len(term) <= 32 or not term.isalpha():
        return []
    needle = term.casefold()
    scorer = _one_edit
    try:
        if metadata.version('rapidfuzz') == '3.14.7':
            from rapidfuzz.distance import DamerauLevenshtein
            scorer = lambda a,b: DamerauLevenshtein.distance(a,b,score_cutoff=1)==1
    except (ImportError, metadata.PackageNotFoundError):
        pass
    seen, results = set(), []
    for match in re.finditer(r'[^\W\d_]+', text):
        candidate=match.group()
        if not 3 <= len(candidate) <= 33 or not candidate.isalpha():
            continue
        norm=candidate.casefold()
        if norm in seen:
            continue
        if len(seen)>=5000:
            break
        seen.add(norm)
        if abs(len(norm)-len(needle))<=1 and scorer(needle,norm):
            results.append(candidate)
            if len(results)==3:
                break
    return results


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
