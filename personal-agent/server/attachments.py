"""첨부 파일 — 받아서 보관하고, 글자를 뽑아 대화 문맥에 넣는다.

왜 서버에 두나: 앱은 화면일 뿐이고 서버 DB·파일이 원본이라는 규칙(README)을 첨부에도 그대로 쓴다.
파일은 `data/attachments/<id>/original<확장자>`에, 뽑은 글자는 같은 폴더의 `text.txt`에 둔다.
DB(`attachments`)에는 메타데이터만 남긴다 — 파일 경로는 id와 확장자로 다시 만들 수 있다.

지키는 것
  - 파일당 10MB(`MAX_FILE_BYTES`). 넘으면 413이고 아무것도 쓰지 않는다.
  - 확장자 허용 목록만 받는다(텍스트·PDF·이미지). 목록 밖은 415 `unsupported_extension`.
  - 파일 이름에 경로 구분자·`..`·제어문자가 있으면 400 `invalid_filename`. 저장 경로는 이름이 아니라
    uuid 폴더라서, 이름이 어떻든 저장 위치가 밖으로 나가지 않는다(두 겹으로 막는다).
  - 글자 추출은 표준 라이브러리로 가능한 만큼만 한다. PDF는 FlateDecode 스트림의 BT/ET 블록에서
    문자열만 뽑는 근사이고, 못 뽑으면 `pdf_extract_unsupported`로 정직하게 표시한다(빈 글자를 성공으로
    포장하지 않는다). 이미지는 메타데이터(크기·포맷)만 남긴다.
  - 뽑은 글자는 20,000자에서 자르고 `truncated`로 알린다. 대화에 넣을 때는 여러 파일을 합쳐
    다시 20,000자 상한을 걸고 `contextTruncated`로 알린다.

소유권
  대화방과 같은 규칙이다(`conversations.owner`). 첨부를 올린 인증 주체만 읽고 지울 수 있고,
  소유자 기록이 비어 있는 옛 행은 `local`과 같이 지금 주체가 이어받는다.
"""

import base64
import binascii
import hashlib
import os
import re
import shutil
import sys
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path

import oss_documents

ROOT = Path(__file__).resolve().parent

TEXT_EXTENSIONS = ('.txt', '.md', '.csv', '.json', '.log', '.py', '.js', '.html')
PDF_EXTENSIONS = ('.pdf',)
IMAGE_EXTENSIONS = ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.heic', '.tiff')
ALLOWED_EXTENSIONS = TEXT_EXTENSIONS + PDF_EXTENSIONS + IMAGE_EXTENSIONS

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 20000
MAX_CONTEXT_CHARS = 20000
MAX_FILENAME = 200
MAX_ATTACHMENTS_PER_MESSAGE = 5

# multipart·base64는 원본보다 커진다(base64는 4/3). 파일 상한(10MB)을 넘는 요청을 "본문이 큼"으로
# 먼저 끊지 않고, 파일 크기 검사(413 file_too_large)가 정확한 이유를 말하게 넉넉히 받는다.
MAX_BODY_BYTES = MAX_FILE_BYTES * 4 // 3 + 1024 * 1024

ID_PATTERN = re.compile(r'^[0-9a-f]{32}$')
CONTROL_PATTERN = re.compile(r'[\x00-\x1f\x7f]')
PDF_UNSUPPORTED_CODE = 'pdf_extract_unsupported'

# 확장자 → 저장할 때 함께 기억하는 MIME(요청이 MIME을 안 줬을 때만 쓴다).
DEFAULT_MIME = {
    '.txt': 'text/plain', '.md': 'text/markdown', '.csv': 'text/csv',
    '.json': 'application/json', '.log': 'text/plain', '.py': 'text/x-python',
    '.js': 'text/javascript', '.html': 'text/html',
    '.pdf': 'application/pdf',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.gif': 'image/gif', '.webp': 'image/webp', '.bmp': 'image/bmp',
    '.heic': 'image/heic', '.tiff': 'image/tiff',
}

LOCAL_OWNER = 'local'


class AttachmentError(Exception):
    """첨부 요청을 처리할 수 없음 — API는 err.status와 err.code로 그대로 돌려준다."""

    def __init__(self, message, status=400, code=None):
        super().__init__(message)
        self.status = status
        self.code = code


def base_dir():
    """첨부를 두는 폴더. HARU_ATTACHMENTS_DIR > (HARU_DB 옆) > server/data/attachments 순서."""
    configured = (os.environ.get('HARU_ATTACHMENTS_DIR') or '').strip()
    if configured:
        return Path(configured).resolve()
    db_path = (os.environ.get('HARU_DB') or '').strip()
    if db_path:
        return Path(db_path).resolve().parent / 'attachments'
    return ROOT / 'data' / 'attachments'


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


# ---------------------------------------------------------------- 입력 검증

def clean_filename(name):
    """파일 이름 하나만 남긴다. 경로를 흉내 내는 값은 거부한다(저장 위치를 정하는 데 쓰지 않지만 입구에서 막는다)."""
    if not isinstance(name, str):
        raise AttachmentError('filename은 문자열이어야 해요.', code='invalid_filename')
    name = name.strip()
    if not name:
        raise AttachmentError('filename이 비어 있어요.', code='invalid_filename')
    if '/' in name or '\\' in name or '..' in name:
        raise AttachmentError('파일 이름에 경로를 넣을 수 없어요: %s' % name[:80], code='invalid_filename')
    if CONTROL_PATTERN.search(name):
        raise AttachmentError('파일 이름에 제어문자를 넣을 수 없어요.', code='invalid_filename')
    if len(name) > MAX_FILENAME:
        # 확장자는 남기고 앞을 줄인다(사용자가 어떤 파일인지 알아볼 수 있게).
        suffix = Path(name).suffix[:16]
        name = name[:MAX_FILENAME - len(suffix)] + suffix
    return name


def extension_of(filename):
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS and not (oss_documents.enabled() and ext in oss_documents.EXTENSIONS):
        raise AttachmentError(
            '지원하지 않는 파일 형식이에요: %s (텍스트 %s · PDF · 이미지 %s)'
            % (ext or '(확장자 없음)', ' '.join(TEXT_EXTENSIONS), ' '.join(IMAGE_EXTENSIONS)),
            status=415, code='unsupported_extension')
    return ext


def decode_base64(text):
    if not isinstance(text, str) or not text.strip():
        raise AttachmentError('content_b64가 비어 있어요.', code='invalid_base64')
    # Only ASCII whitespace used by wrapped base64 is ignored. Do not
    # silently discard arbitrary bytes or accept a non-base64 data URL.
    raw = text.strip(' \t\r\n')
    if raw.startswith('data:'):
        header, separator, raw = raw.partition(',')
        if not separator or not header.lower().endswith(';base64'):
            raise AttachmentError('content_b64를 base64로 읽지 못했어요.', code='invalid_base64')
    raw = re.sub(r'[ \t\r\n]', '', raw)
    try:
        data = base64.b64decode(raw, validate=True)
        if not data or base64.b64encode(data).decode('ascii') != raw:
            raise ValueError('noncanonical_base64')
        return data
    except (binascii.Error, ValueError):
        raise AttachmentError('content_b64를 base64로 읽지 못했어요.', code='invalid_base64')


def check_size(data):
    if len(data) > MAX_FILE_BYTES:
        raise AttachmentError(
            '파일이 너무 커요(최대 %dMB, 받은 크기 %.1fMB).'
            % (MAX_FILE_BYTES // (1024 * 1024), len(data) / (1024.0 * 1024.0)),
            status=413, code='file_too_large')


def image_format(data, ext):
    """이미지 포맷을 앞 몇 바이트로 확인한다. 확장자와 다르면 헤더를 믿는다(표시용 정보일 뿐)."""
    head = data[:16]
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if head.startswith(b'\xff\xd8\xff'):
        return 'jpeg'
    if head.startswith(b'GIF87a') or head.startswith(b'GIF89a'):
        return 'gif'
    if head.startswith(b'RIFF') and data[8:12] == b'WEBP':
        return 'webp'
    if head.startswith(b'BM'):
        return 'bmp'
    if head.startswith(b'II*\x00') or head.startswith(b'MM\x00*'):
        return 'tiff'
    return ext.lstrip('.')


# ---------------------------------------------------------------- 글자 추출

def _decode_text_bytes(data):
    """UTF-8 우선, 실패하면 cp949. 둘 다 실패하면 None(억지로 글자를 만들지 않는다)."""
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        pass
    try:
        return data.decode('cp949')
    except UnicodeDecodeError:
        return None


def _pdf_unescape(raw):
    """PDF 문자열 안의 \\( \\) \\\\ \\n \\ooo 같은 이스케이프를 푼다."""
    out = bytearray()
    i, n = 0, len(raw)
    escapes = {0x6e: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}
    while i < n:
        ch = raw[i]
        if ch == 0x5c and i + 1 < n:
            nxt = raw[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
            if 0x30 <= nxt <= 0x37:
                j, value = 0, 0
                while i + 1 + j < n and j < 3 and 0x30 <= raw[i + 1 + j] <= 0x37:
                    value = value * 8 + (raw[i + 1 + j] - 0x30)
                    j += 1
                out.append(value & 0xFF)
                i += 1 + j
                continue
            if nxt in (0x0a, 0x0d):   # 줄 끝 이스케이프는 글자를 만들지 않는다
                i += 2
                continue
            out.append(nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return bytes(out)


_PDF_BLOCK = re.compile(rb'BT(.*?)ET', re.S)
_PDF_BREAK = re.compile(rb"(T\*|Td|TD|Tm|'|\")")


def _pdf_block_text(block):
    """BT~ET 블록 하나에서 문자열만 뽑는다. 큰 음수 커닝은 단어 사이 공백으로 본다.

    줄바꿈 연산자(T*·Td·TD·Tm)가 문자열 사이에 있으면 줄을 나눈다. 큰 블록에서도 느려지지 않게
    연산자 위치는 미리 모아 두고 이진 탐색으로 본다(문자열 사이를 매번 잘라 검색하지 않는다).
    """
    from bisect import bisect_left

    pieces = []
    last = 0
    breaks = [match.start() for match in _PDF_BREAK.finditer(block)]
    pattern = re.compile(rb'\(((?:[^()\\]|\\.)*)\)|(-?\d+(?:\.\d+)?)', re.S)
    for match in pattern.finditer(block):
        index = bisect_left(breaks, last)
        if index < len(breaks) and breaks[index] < match.start():
            pieces.append('\n')
        if match.group(1) is not None:
            raw = _pdf_unescape(match.group(1))
            try:
                text = raw.decode('utf-8')
            except UnicodeDecodeError:
                text = raw.decode('latin-1')
            pieces.append(text)
        else:
            try:
                gap = float(match.group(2))
            except ValueError:
                continue
            if gap <= -120:      # PDF 텍스트 행렬 단위. 이보다 큰 음수는 띄어쓰기로 본다.
                pieces.append(' ')
        last = match.end()
    return ''.join(pieces)


def extract_pdf_text(data):
    """(text, code). 표준 라이브러리(zlib)로 FlateDecode 스트림까지 읽는 근사 추출기.

    한계: 암호화 PDF, 오브젝트 스트림(xref stream), CID 폰트로 인코딩된 한글은 뽑지 못한다.
    그럴 때는 빈 글자 대신 code=`pdf_extract_unsupported`를 돌려주고 meta만 남긴다.
    """
    if b'/Encrypt' in data[:200000]:
        return '', PDF_UNSUPPORTED_CODE
    texts = []
    for marker in re.finditer(rb'stream\r?\n', data):
        start = marker.end()
        end = data.find(b'endstream', start)
        if end < 0:
            continue
        chunk = data[start:end]
        if chunk.endswith(b'\r\n'):
            chunk = chunk[:-2]
        elif chunk.endswith((b'\n', b'\r')):
            chunk = chunk[:-1]
        if not chunk:
            continue
        raw = None
        try:
            raw = zlib.decompress(chunk)
        except zlib.error:
            raw = chunk if b'BT' in chunk else None
        if raw is None or b'BT' not in raw:
            continue
        for block in _PDF_BLOCK.finditer(raw):
            text = _pdf_block_text(block.group(1))
            if text.strip():
                texts.append(text.strip())
    joined = '\n'.join(texts).strip()
    if not joined:
        return '', PDF_UNSUPPORTED_CODE
    return joined, None


def extract(filename, data):
    """(text, status, code) — status: ok | metadata_only | unsupported."""
    ext = extension_of(filename)
    if ext in TEXT_EXTENSIONS:
        text = _decode_text_bytes(data)
        if text is None:
            return '', 'unsupported', 'text_decode_failed'
        return text, 'ok', None
    if oss_documents.enabled() and ext in oss_documents.EXTENSIONS:
        text, code = oss_documents.extract_isolated(ext, data)
        return text, ('ok' if text else 'unsupported'), code
    if ext in PDF_EXTENSIONS:
        text, code = extract_pdf_text(data)
        return text, ('ok' if text else 'unsupported'), code
    # 이미지는 글자를 뽑지 않는다 — 크기·포맷만 메타데이터로 남긴다.
    return '', 'metadata_only', None


def trim(text):
    """(trimmed, truncated). 상한을 넘으면 앞에서부터 남기고 뒤를 자른다."""
    text = text or ''
    if len(text) > MAX_TEXT_CHARS:
        return text[:MAX_TEXT_CHARS], True
    return text, False


# ---------------------------------------------------------------- 저장·조회

def _row_to_meta(row, include_text=False):
    meta = {
        'id': row['id'],
        'filename': row['filename'],
        'mime': row['mime'],
        'ext': row['ext'],
        'size': row['size'],
        'sha256': row['sha256'],
        'textStatus': row['text_status'],
        'textCode': row['text_code'],
        'textChars': row['text_chars'],
        'truncated': bool(row['truncated']),
        'createdAt': row['created_at'],
    }
    if include_text:
        try:
            meta['text'] = row['text'] or ''
        except (KeyError, IndexError):
            meta['text'] = ''
    return meta


_ROW_COLUMNS = ('id, owner, filename, mime, ext, size, sha256, text_status, text_code, '
                'text_chars, truncated, created_at')


def save(con, filename, data, mime=None, owner=None):
    """파일 1건 저장. 반환: API용 메타(+text). 실패하면 AttachmentError."""
    filename = clean_filename(filename)
    ext = extension_of(filename)
    check_size(data)
    text, status, code = extract(filename, data)
    text, truncated = trim(text)
    mime = (mime or '').strip()[:120] or DEFAULT_MIME.get(ext, 'application/octet-stream')

    attachment_id = uuid.uuid4().hex
    folder = base_dir() / attachment_id
    folder.mkdir(parents=True, exist_ok=True)
    try:
        (folder / ('original' + ext)).write_bytes(data)
        if text:
            (folder / 'text.txt').write_text(text, encoding='utf-8')
        row = {
            'id': attachment_id,
            'owner': owner,
            'filename': filename,
            'mime': mime,
            'ext': ext,
            'size': len(data),
            'sha256': hashlib.sha256(data).hexdigest(),
            'text_status': status,
            'text_code': code,
            'text_chars': len(text),
            'truncated': 1 if truncated else 0,
            'created_at': now_iso(),
            'text': text,
        }
        con.execute(
            'INSERT INTO attachments (id, owner, filename, mime, ext, size, sha256, text_status, '
            'text_code, text_chars, truncated, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (row['id'], row['owner'], row['filename'], row['mime'], row['ext'], row['size'],
             row['sha256'], row['text_status'], row['text_code'], row['text_chars'],
             row['truncated'], row['created_at']),
        )
        con.commit()
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return _row_to_meta(row, include_text=True)


def owner_matches(stored, owner):
    """대화방과 같은 규칙: 소유자 기록이 없거나 'local'인 옛 행은 지금 주체가 이어받는다."""
    stored = (stored or '').strip()
    return stored in ('', LOCAL_OWNER) or stored == (owner or LOCAL_OWNER)


def get(con, attachment_id, owner=None, with_text=True):
    if not isinstance(attachment_id, str) or not ID_PATTERN.match(attachment_id.strip()):
        raise AttachmentError('첨부 id가 올바르지 않아요.', code='invalid_attachment')
    row = con.execute('SELECT %s FROM attachments WHERE id = ?' % _ROW_COLUMNS,
                      (attachment_id.strip(),)).fetchone()
    if row is None:
        raise AttachmentError('그 첨부를 찾지 못했어요: %s' % attachment_id, status=404,
                              code='attachment_not_found')
    if not owner_matches(row['owner'], owner):
        raise AttachmentError('이 첨부는 다른 사용자의 것입니다: %s' % attachment_id, code='attachment_owner_mismatch')
    meta = _row_to_meta(row, include_text=with_text)
    if with_text:
        text_path = base_dir() / row['id'] / 'text.txt'
        try:
            meta['text'] = text_path.read_text(encoding='utf-8')
        except OSError:
            # DB에는 글자 수가 있는데 파일이 없다 — 빈 글자를 성공으로 보이지 않게 표시한다.
            meta['textStatus'] = 'unsupported'
            meta['textCode'] = 'text_file_missing'
            meta['text'] = ''
    return meta


def delete(con, attachment_id, owner=None):
    meta = get(con, attachment_id, owner=owner, with_text=False)
    con.execute('DELETE FROM attachments WHERE id = ?', (meta['id'],))
    con.commit()
    folder = (base_dir() / meta['id']).resolve()
    root = base_dir().resolve()
    # 저장 폴더 밖으로는 절대 지우지 않는다(두 번째 겹).
    if folder == root or root in folder.parents:
        shutil.rmtree(folder, ignore_errors=True)
    else:
        sys.stderr.write('[attachments] 저장 폴더 밖 경로는 지우지 않았습니다: %s\n' % folder)
    return meta


def collect(con, ids, owner=None):
    """대화에 넣을 첨부 글자를 모은다. 반환: (blocks, info).

    blocks: [{'id','filename','text','truncated'}] — 합쳐 MAX_CONTEXT_CHARS에서 자른다.
    info:   {'count','chars','truncated','items':[{'id','filename','chars'}]}
    """
    if ids is None:
        return [], {'count': 0, 'chars': 0, 'truncated': False, 'items': []}
    if not isinstance(ids, list):
        raise AttachmentError('attachments는 id 배열이어야 해요.', code='invalid_attachment')
    if len(ids) > MAX_ATTACHMENTS_PER_MESSAGE:
        raise AttachmentError('첨부는 한 번에 %d개까지 넣을 수 있어요.' % MAX_ATTACHMENTS_PER_MESSAGE,
                              code='too_many_attachments')
    blocks = []
    items = []
    total = 0
    context_truncated = False
    for raw_id in ids:
        meta = get(con, raw_id, owner=owner, with_text=True)
        text = meta.get('text') or ''
        room = MAX_CONTEXT_CHARS - total
        if room <= 0:
            context_truncated = True
            break
        piece = text[:room]
        piece_truncated = len(piece) < len(text) or meta.get('truncated')
        # 파일 단계에서 이미 잘렸어도(20,000자 상한) 문맥에 넣은 글자가 원문 전부가 아니라는 사실은 같다.
        context_truncated = context_truncated or bool(meta.get('truncated')) or len(piece) < len(text)
        blocks.append({'id': meta['id'], 'filename': meta['filename'],
                       'text': piece, 'truncated': bool(piece_truncated)})
        items.append({'id': meta['id'], 'filename': meta['filename'], 'chars': len(piece)})
        total += len(piece)
    return blocks, {'count': len(blocks), 'chars': total,
                    'truncated': bool(context_truncated), 'items': items}
