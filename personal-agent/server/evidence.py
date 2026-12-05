"""실행 증거(evidence)의 키드 HMAC과 보존 정리 — v0.4.0.

왜 sha256이 아니라 HMAC인가
  evidence에는 모델에 보낸 프롬프트와 받은 응답의 **원문 대신 해시**만 남긴다. 그런데 대상이
  "안녕"처럼 저엔트로피 문장이면 sha256 해시는 후보를 대입해 그대로 알아낼 수 있다(해시가
  원문을 감추지 못한다). 그래서 서버만 아는 키로 HMAC-SHA256을 계산한다 — 키가 없으면
  대입으로 원문을 되살릴 수 없다.

키는 어디서 오나 (docs/DECISIONS.md 19)
  ①HARU_HMAC_KEY 환경변수(값 자체가 키, UTF-8 바이트) → 있으면 그것을 쓴다.
  ②없으면 키 파일: HARU_HMAC_KEY_PATH, 기본 `server/data/.hmac-key`.
     - 없으면 `secrets.token_bytes(32)`로 만들어 **권한 0600**으로 쓴다(디렉터리 0700 시도).
     - 이미 있는데 권한이 넓으면 0600으로 좁힌다.
     - 두 프로세스가 동시에 만들면 O_EXCL에서 한쪽만 성공하고, 진 쪽은 이긴 쪽의 키를 읽는다.
  ③DB·저장소 안에 두지 않는다(기본 경로 `server/data/`는 .gitignore에 있다 — 커밋 금지).
  비밀값이므로 로그·응답에 절대 찍지 않는다.

회전(rotation)
  `hmacVersion`을 evidence에 함께 남긴다(HARU_HMAC_VERSION, 기본 `v1`). 키를 바꿀 때 이 값을
  올리면 새 증거와 옛 증거를 구분할 수 있다. **키를 바꾸면 옛 evidence의 HMAC은 검증할 수 없다**
  (같은 값인지 대조하려면 그때의 키가 필요한데, 회전 뒤에는 저장하지 않는다). 회전은
  "과거 증거를 검증할 수 없게 되는" 결정이므로 docs/DECISIONS.md의 정책을 따른다.

보존
  `sweep_evidence(con)`이 30일(RETENTION_DAYS) 지난 종료 작업의 evidence를 NULL로 지운다.
  해시·시각만 남긴 최소 기록이지만 무기한 보관하지 않는다. 서버 기동(migrate) 때 한 번 돈다.
"""

import hashlib
import hmac
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

KEY_ENV = 'HARU_HMAC_KEY'
KEY_PATH_ENV = 'HARU_HMAC_KEY_PATH'
VERSION_ENV = 'HARU_HMAC_VERSION'
DEFAULT_VERSION = 'v1'
DEFAULT_KEY_PATH = Path(__file__).resolve().parent / 'data' / '.hmac-key'
KEY_BYTES = 32
KEY_MODE = 0o600
RETENTION_DAYS = 30


class EvidenceKeyError(RuntimeError):
    """HMAC 키를 읽거나 만들지 못했다 — evidence를 남길 수 없다(호출자는 fail-closed로 다룬다)."""


def key_path():
    """키 파일 경로(환경변수 우선)."""
    configured = (os.environ.get(KEY_PATH_ENV) or '').strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return DEFAULT_KEY_PATH


def hmac_version():
    """이 키 세대의 이름. 키를 바꿀 때 함께 올린다(evidence에 기록)."""
    version = (os.environ.get(VERSION_ENV) or '').strip()
    return version or DEFAULT_VERSION


def _tighten_permissions(path):
    """이미 있는 키 파일의 권한이 0600보다 넓으면 좁힌다(실패해도 읽기는 계속한다)."""
    try:
        mode = path.stat().st_mode & 0o777
        if mode & 0o077:
            path.chmod(KEY_MODE)
            mode = path.stat().st_mode & 0o777
    except OSError as err:
        sys.stderr.write('[evidence] 키 파일 권한 확인 실패(%s): %s\n' % (path, err))
        return
    if mode & 0o077:
        sys.stderr.write('[evidence] 경고: 키 파일 권한이 %o입니다(0600 권장): %s\n' % (mode, path))


def _create_key(path):
    """키 파일을 새로 만든다(0600, O_EXCL). 이미 있으면 FileExistsError."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.parent.chmod(0o700)
        except OSError:
            pass
    except OSError as err:
        raise EvidenceKeyError('HMAC 키 디렉터리를 만들지 못했어요: %s' % err)
    data = secrets.token_bytes(KEY_BYTES)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, KEY_MODE)
    except FileExistsError:
        raise
    except OSError as err:
        raise EvidenceKeyError('HMAC 키 파일을 만들지 못했어요: %s' % err)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    _tighten_permissions(path)
    return data


def get_key():
    """HMAC 키 바이트. 환경변수 → 키 파일(없으면 생성, 0600) 순서."""
    raw = os.environ.get(KEY_ENV) or ''
    if raw.strip():
        return raw.encode('utf-8')
    path = key_path()
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        try:
            data = _create_key(path)
        except FileExistsError:
            # 다른 프로세스가 먼저 만들었다 — 그 키를 쓴다.
            try:
                data = path.read_bytes()
            except OSError as err:
                raise EvidenceKeyError('HMAC 키 파일을 읽지 못했어요: %s' % err)
        except EvidenceKeyError:
            raise
    except OSError as err:
        raise EvidenceKeyError('HMAC 키 파일을 읽지 못했어요: %s' % err)
    if not data:
        raise EvidenceKeyError('HMAC 키 파일이 비어 있어요: %s' % path)
    _tighten_permissions(path)
    return data


def hmac_hex(text):
    """텍스트의 키드 HMAC-SHA256(hex, 64자). 원문은 어디에도 남기지 않는다."""
    value = text if isinstance(text, str) else ''
    return hmac.new(get_key(), value.encode('utf-8'), hashlib.sha256).hexdigest()


def _cutoff(days, now=None):
    moment = now
    if moment is None:
        moment = datetime.now(timezone.utc)
    elif isinstance(moment, str):
        parsed = datetime.fromisoformat(moment.strip())
        moment = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return (moment - timedelta(days=days)).isoformat(timespec='milliseconds')


def sweep_evidence(con, days=None, now=None):
    """보존 기간(기본 30일)을 넘긴 종료 작업의 evidence를 NULL로 지운다. 반환: 지운 건수.

    - 대상: `state IN ('done','failed')`이고 `finished_at`(없으면 updated_at·created_at)이
      지난 행. 실행 중(running) 행은 건드리지 않는다.
    - evidence만 지운다 — result·error·state는 사용자 화면의 기록이므로 그대로 둔다.
    - 시각은 우리가 쓰는 UTC ISO(밀리초) 문자열이라 사전순 비교로 충분하다(같은 형식끼리).
    """
    span = RETENTION_DAYS if days is None else max(0, int(days))
    cutoff = _cutoff(span, now)
    cur = con.execute(
        "UPDATE jobs SET evidence = NULL "
        "WHERE evidence IS NOT NULL AND state IN ('done', 'failed') "
        "AND COALESCE(finished_at, updated_at, created_at) < ?",
        (cutoff,),
    )
    con.commit()
    return cur.rowcount
