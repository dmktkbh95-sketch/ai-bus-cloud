"""실행 증거(evidence)의 키드 HMAC과 보존 정리 — v0.4.0, 키·보존 경합은 v0.4.1.

왜 sha256이 아니라 HMAC인가
  evidence에는 모델에 보낸 프롬프트와 받은 응답의 **원문 대신 해시**만 남긴다. 그런데 대상이
  "안녕"처럼 저엔트로피 문장이면 sha256 해시는 후보를 대입해 그대로 알아낼 수 있다(해시가
  원문을 감추지 못한다). 그래서 서버만 아는 키로 HMAC-SHA256을 계산한다 — 키가 없으면
  대입으로 원문을 되살릴 수 없다.

키는 어디서 오나 (docs/DECISIONS.md 19)
  ①HARU_HMAC_KEY 환경변수(값 자체가 키, UTF-8 바이트) → 있으면 그것을 쓴다.
  ②없으면 키 파일: HARU_HMAC_KEY_PATH, 기본 `server/data/.hmac-key`.
     - 없으면 `secrets.token_bytes(32)`로 만들어 **권한 0600**으로 쓴다(디렉터리 0700 시도).
       같은 디렉터리의 임시 파일에 전부 쓰고 fsync한 뒤 `os.link`로 확정한다(v0.4.1) — 최종 경로는
       완성된 키로만 보이고, 두 프로세스가 동시에 만들어도 빈 파일을 읽지 않는다.
     - 이미 있는데 권한이 넓으면 0600으로 좁힌다. **좁히지 못하면 경고를 남기고 계속한다**(기본).
       `HARU_HMAC_STRICT=1`이면 `EvidenceKeyError`로 끝난다(fail-closed). 새로 만드는 키는 넓은 권한으로
       남기지 않는다 — 실패하면 항상 `EvidenceKeyError`(v0.4.1).
     - 두 프로세스가 동시에 만들면 `os.link`에서 한쪽만 성공하고, 진 쪽은 이긴 쪽의 키를 읽는다.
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
STRICT_ENV = 'HARU_HMAC_STRICT'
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


def strict_permissions():
    """기존 키 파일의 권한을 0600으로 좁히지 못했을 때 fail-closed할지(v0.4.1). 기본은 경고 후 계속."""
    return (os.environ.get(STRICT_ENV) or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _tighten_permissions(path, new_file=False):
    """키 파일 권한을 0600으로 좁힌다. 좁히지 못한 것을 조용히 넘기지 않는다(v0.4.1).

    - `new_file=True`(방금 만든 키): 넓은 권한으로 남는 키를 쓰지 않는다 — **항상** EvidenceKeyError(fail-closed).
    - 이미 있던 키 파일: 경고를 남기고 계속 쓴다(이전 동작 유지). `HARU_HMAC_STRICT=1`이면 EvidenceKeyError.
    - 이미 0600이면 아무 것도 하지 않는다(성공).
    """
    mode = None
    error = None
    try:
        mode = path.stat().st_mode & 0o777
        if mode & 0o077:
            path.chmod(KEY_MODE)
            mode = path.stat().st_mode & 0o777
    except OSError as err:
        error = err
    if error is None and mode is not None and not (mode & 0o077):
        return
    detail = str(error) if error is not None else '권한이 %o' % mode
    if new_file or strict_permissions():
        raise EvidenceKeyError(
            'HMAC 키 파일 권한을 0600으로 좁히지 못했습니다(%s). 넓은 권한으로 키를 쓰지 않습니다: %s'
            % (detail, path))
    sys.stderr.write('[evidence] 경고: 키 파일 권한을 0600으로 좁히지 못했습니다(%s): %s '
                     '— 계속 진행합니다(HARU_HMAC_STRICT=1이면 실패로 끝납니다).\n' % (detail, path))


def _write_all(fd, data):
    """파일에 전부 쓴다(부분 쓰기 대비). 32바이트라 실제로는 한 번에 쓰이지만 계약을 분명히 한다."""
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise OSError('키 파일에 쓰지 못했어요')
        view = view[written:]


def _create_key(path):
    """키 파일을 새로 만든다(0600). 이미 있으면 FileExistsError.

    v0.4.0까지는 `O_EXCL`로 **최종 경로**를 먼저 만들고 그 뒤에 썼다. 그 사이 두 번째 프로세스가
    `read_bytes()`로 **빈 파일**을 읽어 `EvidenceKeyError('비어 있어요')`로 fail-closed 됐다
    (정상적인 동시 기동이 실행 거절이 된다). v0.4.1은 같은 디렉터리의 임시 파일에 완전히 쓰고
    fsync한 뒤 `os.link`로 확정한다 — 최종 경로는 **완성된 키**로만 나타나고, 이미 있으면
    EEXIST로 끝나 호출자가 그 키를 읽는다(원자적).

    `os.link`를 지원하지 않는 파일시스템에서는 `os.replace`로 대신한다(임시 파일이 완성된 뒤에만
    이름이 바뀌므로 "빈 파일 읽기"는 여전히 없다). 이 경우 동시 생성이 겹치면 마지막 키가 이기므로
    양쪽이 같은 키를 쓴다는 보장이 약해진다 — 다른 키가 남아도 `get_key()`는 항상 파일의 키를 읽는다.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.parent.chmod(0o700)
        except OSError:
            pass
    except OSError as err:
        raise EvidenceKeyError('HMAC 키 디렉터리를 만들지 못했어요: %s' % err)
    data = secrets.token_bytes(KEY_BYTES)
    tmp_path = path.parent / ('.tmp-%d-%s' % (os.getpid(), secrets.token_hex(8)))
    fd = None
    try:
        try:
            fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, KEY_MODE)
        except OSError as err:
            raise EvidenceKeyError('HMAC 키 임시 파일을 만들지 못했어요: %s' % err)
        try:
            _write_all(fd, data)
            os.fsync(fd)   # 이름을 붙이기 전에 내용을 디스크에 내린다.
        except OSError as err:
            raise EvidenceKeyError('HMAC 키 파일에 쓰지 못했어요: %s' % err)
        finally:
            os.close(fd)
            fd = None
        try:
            os.link(str(tmp_path), str(path))   # 원자적 — 이미 있으면 FileExistsError.
        except FileExistsError:
            raise
        except OSError as err:
            # 하드링크를 지원하지 않는 파일시스템 — 완성된 임시 파일로 이름을 바꾼다.
            sys.stderr.write('[evidence] 하드링크를 쓸 수 없어 replace로 키를 확정합니다(%s): %s\n' % (path, err))
            try:
                os.replace(str(tmp_path), str(path))
            except OSError as replace_err:
                raise EvidenceKeyError('HMAC 키 파일을 만들지 못했어요: %s' % replace_err)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if tmp_path.exists():
                tmp_path.unlink()   # 실패·성공 모두 임시 파일은 남기지 않는다.
        except OSError:
            pass
    _tighten_permissions(path, new_file=True)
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
    - 시각 비교는 **`datetime()`으로 정규화**한다(v0.4.1). 문자열 사전순 비교는 형식이 섞이면 틀린다 —
      migrate가 `datetime('now')`(`YYYY-MM-DD HH:MM:SS`)로 채운 `created_at`과 cutoff(ISO `…T…+00:00`)를
      비교하면 공백(0x20) < 'T'(0x54)이라 **경계 당일이 최대 하루 일찍** 지워졌다. `datetime()`은 두 형식과
      시간대 표기를 모두 파싱해 UTC로 맞춘다. 해석할 수 없는 값은 NULL이 되어 비교가 성립하지 않으므로
      지우지 않는다(모르는 시각을 "오래됐다"로 단정하지 않는다 — fail-safe).
    - `finished_at`이 없는 종료 행은 `updated_at`·`created_at`으로 판정한다(옛 행). 그 값도 없으면 남긴다.
    """
    span = RETENTION_DAYS if days is None else max(0, int(days))
    cutoff = _cutoff(span, now)
    cur = con.execute(
        "UPDATE jobs SET evidence = NULL "
        "WHERE evidence IS NOT NULL AND state IN ('done', 'failed') "
        "AND datetime(COALESCE(finished_at, updated_at, created_at)) < datetime(?)",
        (cutoff,),
    )
    con.commit()
    return cur.rowcount
