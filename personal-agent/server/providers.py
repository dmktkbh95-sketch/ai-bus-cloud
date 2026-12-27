"""모델 제공자 호출.

- 기본은 로컬(Ollama)이다. API 키 없이 내 컴퓨터에서 모델이 돌면 대화가 된다.
- 무료 티어 API(Gemini/Groq/OpenRouter)는 대체 경로로 남긴다.
- 키는 환경변수에서만 읽고, 로그나 응답에 남기지 않는다.
- 유료 제공자(OpenAI, Anthropic)는 의도적으로 호출 경로를 두지 않는다.
- OpenRouter는 모델 이름이 ':free'로 끝나야만 호출한다.
- 외부 API는 HARU_ALLOW_EXTERNAL=1이 명시될 때만 쓴다. 기본값(local)은 로컬 모델뿐이다.
  키가 있다는 이유만으로 대화가 외부로 나가지 않게 하는 것이 이 파일의 기본 계약이다.
- 개인 런타임의 직접 외부 모델 API 선택은 차단한다. HARU_ALLOW_EXTERNAL은 개발·검수 전용 스위치이고,
  ①개발 제공자는 별도 플래그가 없으면 거절하며, 개인 런타임 API는 플래그와 무관하게 차단한다.
  ②자동 선택(auto)은 **플래그와 상관없이 항상 로컬**이다(외부로 자동 전환하지 않는다)
  ③외부 제공자가 실패하면 오류 그대로 끝난다(로컬·다른 제공자로 자동 폴백 없음).
  근거: docs/DECISIONS.md 2026-12-05(v0.2.0).
- 로컬 provider 주소는 **이 컴퓨터(loopback)** 또는 명시 허용 목록만 받는다(v0.3.0, 닷 지적).
  HARU_ALLOW_EXTERNAL이 꺼져 있어도 OLLAMA_HOST·HARU_RESEARCH_URL을 원격 URL로 바꾸면 대화가
  밖으로 나가므로, 설정값을 쓰는 시점에 검사하고 아니면 400 `local_endpoint_not_loopback`으로 거절한다.
  loopback: 127.0.0.1 · ::1 · localhost. 허용 목록: HARU_LOCAL_ENDPOINTS(쉼표 구분 호스트).
- loopback 검사만으로는 부족하다(v0.4.0): HTTP는 리다이렉트(3xx)와 프록시로도 밖으로 나간다.
  ①로컬(ollama·연구 서버) 호출은 **환경 프록시를 무시**한다(빈 프록시 맵의 ProxyHandler = NO_PROXY 강제와
  같은 효과 — 환경변수 http_proxy가 있어도 직접 연결한다) ②**리다이렉트를 따라가지 않는다**
  (HTTPRedirectHandler 비활성). 3xx는 오류로 끝나고 `code=local_endpoint_redirected`다.
  ③모든 모델 호출에는 유한한 소켓 타임아웃이 걸린다(`HARU_PROVIDER_TIMEOUT`으로 덮을 수 있다) —
  응답 없는 hang으로 호출 스레드가 영원히 남아 동시 호출 슬롯을 잡고 있지 않게(worker v0.4.0).
- 이 파일은 context를 조립하지 않는다. context.py가 만든 {'system','messages','memories'}를
  받아 제공자별 요청 본문으로 옮기기만 한다(제공자마다 프롬프트가 달라지지 않게).
"""

import http.client
import json
import os
import urllib.error
import urllib.parse
import urllib.request

ENV_KEYS = {
    'gemini': 'GEMINI_API_KEY',
    'groq': 'GROQ_API_KEY',
    'openrouter': 'OPENROUTER_API_KEY',
}

# 로컬 모델 — 키가 필요 없다.
OLLAMA_DEFAULT_HOST = 'http://127.0.0.1:11434'
OLLAMA_DEFAULT_MODEL = 'qwen2.5:7b-instruct'

# 무료 티어로 쓰는 모델만 허용한다. 목록 밖 모델 요청은 400으로 거절한다.
FREE_MODELS = {
    'gemini': {
        'gemini-2.0-flash',
        'gemini-2.0-flash-lite',
    },
    'groq': {
        'llama-3.3-70b-versatile',
        'llama-3.1-8b-instant',
    },
    'openrouter': {
        'meta-llama/llama-3.3-70b-instruct:free',
        'deepseek/deepseek-r1:free',
        'google/gemma-3-27b-it:free',
    },
}

DEFAULT_MODEL = {
    'gemini': 'gemini-2.0-flash',
    'groq': 'llama-3.3-70b-versatile',
    'openrouter': 'meta-llama/llama-3.3-70b-instruct:free',
}

LOCAL_OSS_PROVIDERS = {'llama_cpp', 'vllm', 'mlx_lm'}
PROVIDER_ORDER = ['ollama', 'gemini', 'groq', 'openrouter', 'openai_compatible']
API_PROVIDERS = ['gemini', 'groq', 'openrouter']

# 자체 학습 연구 모델(vendor/research-adapter) — 로컬 OpenAI 호환 서버.
# 일반 대화·페르소나·기억을 처리하지 못하고 '큰 수/작은 수/짝수 선택: A=n, B=m' 형식만 답한다.
# 그래서 자동 후보에 절대 넣지 않고, HARU_ENABLE_RESEARCH=1 + 명시 선택일 때만 부른다.
RESEARCH_PROVIDER = 'openai_compatible'
RESEARCH_DEFAULT_URL = 'http://127.0.0.1:8766'
RESEARCH_DEFAULT_MODEL = 'haru-tiny-ab-v02'
RESEARCH_MAX_TOKENS = 4
RESEARCH_OFF_MESSAGE = (
    '연구용 로컬 모델이 꺼져 있어요. 서버 환경변수에 HARU_ENABLE_RESEARCH=1을 넣고 '
    '설정에서 이 모델을 직접 고를 때만 쓸 수 있습니다(일반 대화용이 아닙니다).'
)
RESEARCH_DOWN_MESSAGE = (
    '연구용 로컬 모델이 꺼져 있습니다. `python serve.py --checkpoint continued.pt`로 켜 주세요: %s'
)

BLOCKED_PROVIDERS = {'openai', 'anthropic', 'claude', 'azure', 'azure-openai'}

SYSTEM_PROMPT = (
    "너는 사용자의 폰에서 돌아가는 개인 에이전트 '하루' v0.1이다. "
    "한국어로 짧고 담백하게 답한다. 모르는 것은 모른다고 말하고, 하지 않은 일을 했다고 말하지 않는다. "
    "사용자가 승인하기 전에는 결제·예약·메시지 발송 같은 외부 행동을 제안만 하고 실행하지 않는다. "
    "목록은 3개 이내로 짧게, 필요한 경우에만 단계를 나눈다."
)

EXTERNAL_BLOCKED_MESSAGE = (
    '외부 AI 호출이 꺼져 있어요. 대화는 이 컴퓨터의 로컬 모델로만 나갑니다. '
    '외부 무료 API를 쓰려면 서버 환경변수에 HARU_ALLOW_EXTERNAL=1을 넣고 다시 시작하세요.'
)
# API 경계(app.py /api/chat)가 외부 제공자 직접 선택을 거절할 때 붙이는 기계용 code.
EXTERNAL_BLOCKED_CODE = 'external_not_allowed'
RUNTIME_EXTERNAL_BLOCKED_MESSAGE = '이 앱의 대화와 작업에서 외부 모델 API를 직접 선택할 수 없습니다.'


class ProviderError(Exception):
    def __init__(self, message, status=502, code=None):
        super().__init__(message)
        self.status = status
        self.code = code


# ---- 로컬 provider 주소 제한(v0.3.0) --------------------------------------
# loopback이 아닌 로컬 주소는 "외부로 나가는 길"이다. HARU_ALLOW_EXTERNAL과 무관하게 설정 시점에 막는다.
LOOPBACK_LOCAL_HOSTS = frozenset({'127.0.0.1', '::1', 'localhost'})
LOCAL_ENDPOINT_CODE = 'local_endpoint_not_loopback'
LOCAL_ENDPOINT_MESSAGE = (
    '로컬 모델 주소가 이 컴퓨터(loopback)가 아니어서 사용하지 않았어요: %s. '
    '로컬 모델은 127.0.0.1 · ::1 · localhost로만 부를 수 있습니다. '
    '정말 그 주소를 쓰려면 HARU_LOCAL_ENDPOINTS에 호스트를 명시해 주세요.'
)


def configured_local_endpoints():
    """명시 허용 목록(HARU_LOCAL_ENDPOINTS, 쉼표 구분). 호스트 또는 URL을 받고 호스트만 쓴다."""
    hosts = set()
    for item in (os.environ.get('HARU_LOCAL_ENDPOINTS') or '').split(','):
        text = item.strip().lower().rstrip('/')
        if not text:
            continue
        if '://' in text:
            text = (urllib.parse.urlsplit(text).hostname or '').lower()
        if text:
            hosts.add(text)
    return hosts


def local_endpoint_allowed(url):
    """이 주소가 이 컴퓨터(loopback) 또는 명시 허용 목록인가."""
    try:
        host = (urllib.parse.urlsplit(url or '').hostname or '').strip().lower()
    except ValueError:
        return False
    if not host:
        return False
    if host in LOOPBACK_LOCAL_HOSTS:
        return True
    return host in configured_local_endpoints()


def local_endpoint_problem(url):
    """주소가 로컬로 볼 수 없으면 사람이 읽을 문장, 아니면 None."""
    if local_endpoint_allowed(url):
        return None
    return LOCAL_ENDPOINT_MESSAGE % (url or '(빈 주소)')


def local_endpoint_settings():
    """지금 설정된 로컬 provider 주소(검사 전 원문) — 진단용."""
    return {
        'ollama': (os.environ.get('OLLAMA_HOST') or OLLAMA_DEFAULT_HOST).strip().rstrip('/'),
        'research': (os.environ.get('HARU_RESEARCH_URL') or RESEARCH_DEFAULT_URL).strip().rstrip('/'),
    }


def local_endpoint_report():
    """health용 — 로컬 주소가 모두 loopback·허용 목록인지, 아니면 무엇이 문제인지."""
    problems = []
    for name, url in local_endpoint_settings().items():
        problem = local_endpoint_problem(url)
        if problem:
            problems.append('%s: %s' % (name, problem))
    return {'localEndpointOk': not problems, 'localEndpointIssues': problems}


def local_endpoint_ok():
    return local_endpoint_report()['localEndpointOk']


# ---- 로컬 호출의 탈출구 봉인(v0.4.0) ------------------------------------------
# loopback 검사만으로는 부족하다. urllib은 ①환경 프록시(http_proxy 등)를 읽어 그 프록시로 요청을
# 보낼 수 있고 ②3xx를 만나면 Location으로 **따라간다**. 둘 다 "이 컴퓨터 안"이라는 전제를 깨므로
# 로컬 호출만은 프록시 맵을 비우고(환경변수 무시) 리다이렉트를 금지한 opener를 쓴다.
LOCAL_REDIRECT_CODE = 'local_endpoint_redirected'
LOCAL_REDIRECT_MESSAGE = (
    '로컬 모델 주소가 다른 곳으로 리다이렉트(3xx)를 보내 요청을 중단했어요: %s. '
    '로컬 모델은 이 컴퓨터에서 직접 답해야 하며, 리다이렉트를 따라 밖으로 나가는 요청은 보내지 않습니다.'
)

# 모델 호출 소켓 타임아웃(초) — 응답 없는 hang이 호출 스레드를 영원히 남기지 않게 항상 유한한 값을 건다.
DEFAULT_HTTP_TIMEOUT = 60.0
MIN_HTTP_TIMEOUT = 1.0
MAX_HTTP_TIMEOUT = 600.0

# ---- 스트리밍 완료 신호 fail-closed(v0.4.2) ----------------------------------
# NDJSON의 `"done": true`(ollama)와 `data: [DONE]`(OpenAI 호환)만이 "생성이 끝났다"는 증거다.
# 연결이 끊겨 스트림이 그냥 끝나면 그때까지 온 조각은 **부분 응답**이고 정상 결과가 아니다.
# 부분 조각을 성공으로 내보내면 사용자는 잘린 답을 완성된 답으로 읽고, 그 턴이 이력에 남는다.
STREAM_INCOMPLETE_CODE = 'stream_ended_before_done'
STREAM_INCOMPLETE_MESSAGE = (
    '모델의 스트리밍 응답이 완료 신호(done) 없이 끝났어요. '
    '끊긴 데까지 온 부분(%d조각·%d자)은 정상 결과로 저장하지 않았습니다. 다시 시도해 주세요.'
)

# 로컬 모델을 부를 수 없을 때의 코드 — "데몬이 꺼짐"과 "모델 미설치"를 앱이 구분할 수 있게 한다.
LOCAL_UNREACHABLE_CODE = 'local_model_unreachable'
MODEL_NOT_INSTALLED_CODE = 'model_not_installed'


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """리다이렉트를 따라가지 않는다 — 3xx는 HTTPError로 올라와 오류가 된다."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def local_opener():
    """로컬 호출 전용 opener — 프록시 없음(환경변수 무시) + 리다이렉트 금지.

    `ProxyHandler({})`는 매핑이 비어 있어 환경변수(http_proxy·https_proxy)를 읽지 않는다
    (NO_PROXY=*를 강제한 것과 같은 효과 — 프록시가 하나도 등록되지 않는다).
    """
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirect(),
    )


def _socket_timeout(default=DEFAULT_HTTP_TIMEOUT):
    """호출 소켓 타임아웃. HARU_PROVIDER_TIMEOUT이 있으면 그 값(1~600초)으로 덮는다."""
    raw = (os.environ.get('HARU_PROVIDER_TIMEOUT') or '').strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if value != value or value <= 0:
        return default
    return max(MIN_HTTP_TIMEOUT, min(value, MAX_HTTP_TIMEOUT))


def _open(req, timeout, local=False):
    """urlopen 대신 — 로컬 주소면 프록시·리다이렉트를 막은 opener로 연다."""
    if local:
        return local_opener().open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _http_error(err, local=False):
    """HTTPError → ProviderError. 로컬 주소의 3xx는 추종 대신 오류(코드)로 끝낸다."""
    detail = ''
    try:
        detail = err.read().decode('utf-8', 'replace')[:300]
    except Exception:
        detail = ''
    if 300 <= err.code < 400:
        location = ''
        try:
            if err.headers is not None:
                location = (err.headers.get('Location') or '').strip()[:200]
        except Exception:
            location = ''
        if local:
            error = ProviderError(LOCAL_REDIRECT_MESSAGE % (location or ('HTTP %s' % err.code)),
                                  status=502, code=LOCAL_REDIRECT_CODE)
        else:
            error = ProviderError('제공자가 리다이렉트(%s)로 응답했어요: %s'
                                  % (err.code, location or '-'), status=502)
        error.provider_status = err.code
        error.detail = detail
        return error
    if err.code in (401, 403):
        return ProviderError('제공자 인증에 실패했어요. 키를 확인해 주세요.', status=502)
    if err.code == 429:
        return ProviderError('무료 한도에 걸렸어요. 잠시 뒤 다시 시도해 주세요.', status=429)
    error = ProviderError('제공자 오류 %s %s' % (err.code, detail), status=502)
    error.provider_status = err.code
    error.detail = detail
    return error


def external_allowed():
    """외부 AI API를 써도 되는지. 명시적으로 켜지 않으면 꺼진 상태다.

    이 플래그는 **개발·검수 전용**이다(개인 runtime_* 경계는 직접 외부 API 선택을 차단한다). 켜지 않으면 외부 제공자를
    직접 골라도 거절하고, 자동 선택은 플래그와 상관없이 로컬만 고른다(choose).
    """
    return (os.environ.get('HARU_ALLOW_EXTERNAL') or '').strip().lower() in ('1', 'true', 'yes', 'on')


def external_selection_requested(provider):
    """요청이 **외부 API 제공자를 직접 골랐는지**(무료 API 목록에 있을 때만 True).

    auto('')·로컬(ollama)·연구용(openai_compatible)은 해당하지 않는다. 유료 제공자(openai 등)도
    해당하지 않는다 — 그쪽은 호출 경로 자체가 없어 별도 400을 낸다(BLOCKED_PROVIDERS).
    """
    return isinstance(provider, str) and provider.strip() in FREE_MODELS


def _require_runtime_provider(provider):
    """Personal runtime cannot opt into dev provider APIs via old env flags."""
    if external_selection_requested(provider):
        raise ProviderError(RUNTIME_EXTERNAL_BLOCKED_MESSAGE, status=403,
                            code=EXTERNAL_BLOCKED_CODE)


def _runtime_unreachable(err):
    """Do not direct personal runtime callers to the development external switch."""
    return ProviderError('로컬 모델(ollama) 연결을 확인해 주세요. 개인 런타임은 외부 모델 API 직접 선택을 차단합니다.',
                         status=err.status, code=err.code)


def runtime_chat(context, provider='', model=''):
    """Block direct external API selection; not an endpoint or daemon egress proof."""
    _require_runtime_provider(provider)
    try:
        return chat(context, provider=provider, model=model)
    except ProviderError as err:
        if err.code == LOCAL_UNREACHABLE_CODE:
            raise _runtime_unreachable(err) from err
        raise


def runtime_stream_chat(context, provider='', model=''):
    """Reject direct external selection before the first runtime streaming request."""
    _require_runtime_provider(provider)
    try:
        yield from stream_chat(context, provider=provider, model=model)
    except ProviderError as err:
        if err.code == LOCAL_UNREACHABLE_CODE:
            raise _runtime_unreachable(err) from err
        raise


def research_enabled():
    """연구용 로컬 모델을 쓸 수 있게 열었는지. 기본은 꺼짐(opt-in)."""
    return (os.environ.get('HARU_ENABLE_RESEARCH') or '').strip().lower() in ('1', 'true', 'yes', 'on')


def research_url():
    url = (os.environ.get('HARU_RESEARCH_URL') or RESEARCH_DEFAULT_URL).strip().rstrip('/')
    problem = local_endpoint_problem(url)
    if problem:
        raise ProviderError(problem, status=400, code=LOCAL_ENDPOINT_CODE)
    return url


def research_model():
    name = (os.environ.get('HARU_RESEARCH_MODEL') or RESEARCH_DEFAULT_MODEL).strip()
    if not name or len(name) > 120:
        raise ProviderError('연구용 모델 이름이 올바르지 않아요.', status=400)
    return name


def ollama_host():
    """로컬 ollama 주소. loopback(또는 명시 허용 목록)이 아니면 400 local_endpoint_not_loopback.

    HARU_ALLOW_EXTERNAL이 꺼져 있어도 OLLAMA_HOST를 원격 URL로 바꾸면 대화가 밖으로 나간다
    — 설정값을 쓰는 바로 이 지점에서 막는다(v0.3.0).
    """
    url = (os.environ.get('OLLAMA_HOST') or OLLAMA_DEFAULT_HOST).strip().rstrip('/')
    problem = local_endpoint_problem(url)
    if problem:
        raise ProviderError(problem, status=400, code=LOCAL_ENDPOINT_CODE)
    return url


def ollama_model(requested=''):
    name = (requested or os.environ.get('OLLAMA_MODEL') or OLLAMA_DEFAULT_MODEL).strip()
    # 모델 이름은 로컬 데몬에 그대로 넘어가므로 문자를 제한한다.
    if not name or len(name) > 120:
        raise ProviderError('로컬 모델 이름이 올바르지 않아요.', status=400)
    if any(ch not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:/@-' for ch in name):
        raise ProviderError('로컬 모델 이름에 쓸 수 없는 문자가 있어요.', status=400)
    return name


def _get_json(url, timeout=1.5):
    """짧은 상태 확인용 GET — health가 오래 붙잡히지 않도록 타임아웃을 늘리지 않는다(HARU_PROVIDER_TIMEOUT 미적용).

    **로컬(loopback·허용 목록) 주소에만 요청을 보낸다**(v0.4.1). v0.4.0은 `local_endpoint_allowed(url)`이
    False인 주소를 프록시를 읽는 `urlopen`으로 보냈다 — `OLLAMA_HOST`를 원격 URL로 바꾸면 health 확인이
    환경 프록시를 거쳐 밖으로 나갔다(로컬 전용 전제 위반). 이제는 정책 오류(`local_endpoint_not_loopback`)를
    내고 요청을 만들지 않는다. 허용된 주소라도 프록시·리다이렉트를 막은 `local_opener()`로만 연다.
    """
    problem = local_endpoint_problem(url)
    if problem:
        raise ProviderError(problem, status=400, code=LOCAL_ENDPOINT_CODE)
    req = urllib.request.Request(url, method='GET')
    req.add_header('accept', 'application/json')
    with local_opener().open(req, timeout=timeout) as res:
        return json.loads(res.read().decode('utf-8', 'replace'))


def ollama_status():
    """로컬 데몬이 살아 있는지, 어떤 모델이 받아져 있는지.

    주소가 loopback이 아니면(설정 위반) 부르지 않고 unreachable로 본다 — health가 죽지 않게 하고,
    실제 정책 거절은 이 주소로 요청을 보내는 ollama_host()가 400으로 낸다.
    """
    try:
        host = ollama_host()
    except ProviderError:
        return {'reachable': False, 'models': []}
    try:
        data = _get_json(host + '/api/tags')
    except Exception:
        return {'reachable': False, 'models': []}
    models = []
    for item in data.get('models') or []:
        if isinstance(item, dict):
            name = item.get('name') or item.get('model')
            if isinstance(name, str) and name:
                models.append(name)
    return {'reachable': True, 'models': models[:30]}


def key_for(provider):
    env_name = ENV_KEYS.get(provider)
    if not env_name:
        return ''
    return os.environ.get(env_name, '').strip()


def available():
    """지금 바로 쓸 수 있는 제공자. 외부는 허용된 경우에만 목록에 들어간다."""
    names = []
    if ollama_status()['reachable']:
        names.append('ollama')
    if external_allowed():
        names.extend(name for name in API_PROVIDERS if key_for(name))
    return names


def status():
    """health 응답용. 키는 존재 여부만, 로컬은 접속 여부와 모델 목록만."""
    info = {name: bool(key_for(name)) for name in API_PROVIDERS}
    info['ollama'] = ollama_status()
    try:
        research_model_name = research_model() if research_enabled() else RESEARCH_DEFAULT_MODEL
    except ProviderError:
        research_model_name = RESEARCH_DEFAULT_MODEL
    info[RESEARCH_PROVIDER] = {
        'enabled': research_enabled(),
        # 주소가 허용 범위가 아니면 설정값을 그대로 내보내지 않는다(외부 주소 노출·오해 방지).
        'url': local_endpoint_settings()['research'] if local_endpoint_ok() else None,
        'model': research_model_name,
        'autoEligible': False,
    }
    return info


def pick_model(provider, requested_model=''):
    models = FREE_MODELS[provider]
    if requested_model:
        if requested_model not in models:
            raise ProviderError(
                '허용되지 않은 모델입니다: %s (무료 목록에 있는 모델만 쓸 수 있어요)' % requested_model,
                status=400,
            )
        return requested_model
    env_default = os.environ.get('%s_MODEL' % ENV_KEYS[provider].replace('_API_KEY', ''), '').strip()
    if env_default in models:
        return env_default
    return DEFAULT_MODEL[provider]


def _auto_ollama():
    """로컬이 살아 있고 모델이 하나라도 있으면 그걸 첫 후보로 쓴다."""
    info = ollama_status()
    if not info['reachable'] or not info['models']:
        return None
    want = ollama_model()
    if want in info['models']:
        return ('ollama', want)
    if os.environ.get('HARU_REQUIRE_CONFIGURED_MODEL') == '1':
        raise ProviderError('지정한 로컬 모델이 설치되지 않았어요. 다른 모델로 자동 전환하지 않습니다.',
                            status=503, code=MODEL_NOT_INSTALLED_CODE)
    return ('ollama', info['models'][0])


def oss_local_config(provider, requested=''):
    # One explicitly configured engine, numeric loopback only, no implicit fallback.
    if os.environ.get('HARU_OSS_LOCAL_ENGINE') != provider or provider not in LOCAL_OSS_PROVIDERS:
        raise ProviderError('로컬 OSS 엔진이 활성화되지 않았어요.', status=403)
    if os.environ.get('HARU_OSS_LOCAL_EGRESS_BLOCKED') != '1':
        raise ProviderError('로컬 엔진의 외부 연결 차단 확인이 필요해요.', status=403)
    raw = os.environ.get('HARU_OSS_LOCAL_PORT', '')
    try:
        port = int(raw)
        if not 1 <= port <= 65535: raise ValueError
    except ValueError:
        raise ProviderError('로컬 엔진 포트 설정 오류', status=400)
    model = os.environ.get('HARU_OSS_LOCAL_MODEL', '').strip()
    if not model or len(model)>120 or any(ch not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:/@-' for ch in model) or 'cloud' in model.lower():
        raise ProviderError('명시적인 로컬 모델 설정이 필요해요.', status=400)
    if requested and requested != model:
        raise ProviderError('설정된 로컬 모델만 사용할 수 있어요.', status=400)
    return 'http://127.0.0.1:%d' % port, model


def choose(user_provider='', user_model=''):
    """지정한 제공자가 있으면 그걸, 없으면 로컬만 고른다.

    외부 API는 HARU_ALLOW_EXTERNAL=1이 있을 때만 **직접 지정**할 수 있다(개발·검수 전용).
    자동 선택(auto)은 플래그와 상관없이 항상 로컬이다 — 외부로 자동 전환하지 않는다.
    어느 경로도 실패 시 다른 제공자로 폴백하지 않는다.
    """
    if user_provider == 'ollama':
        return 'ollama', ollama_model(user_model)

    if user_provider in LOCAL_OSS_PROVIDERS:
        _, selected = oss_local_config(user_provider, user_model)
        return user_provider, selected

    if user_provider == RESEARCH_PROVIDER:
        # 명시적으로 골랐을 때만, 그리고 열려 있을 때만. 자동 후보에는 절대 없다.
        if not research_enabled():
            raise ProviderError(RESEARCH_OFF_MESSAGE, status=403)
        return RESEARCH_PROVIDER, research_model()

    if user_provider:
        if user_provider in BLOCKED_PROVIDERS:
            raise ProviderError('유료 제공자는 이 앱에서 호출하지 않습니다: %s' % user_provider, status=400)
        if user_provider not in FREE_MODELS:
            raise ProviderError('알 수 없는 제공자입니다: %s' % user_provider, status=400)
        if not external_allowed():
            raise ProviderError(EXTERNAL_BLOCKED_MESSAGE, status=403)
        if not key_for(user_provider):
            raise ProviderError('%s 키가 서버에 없습니다.' % ENV_KEYS[user_provider], status=503)
        return user_provider, pick_model(user_provider, user_model)

    # auto는 로컬 고정이다. HARU_ALLOW_EXTERNAL이 켜져 있어도 외부로 자동 전환하지 않는다
    # (모델·요금·데이터가 사용자 의사 없이 바깥으로 나가지 않게). 외부는 직접 지정했을 때만.
    local = _auto_ollama()
    if local:
        return local
    # 로컬 주소 자체가 정책 위반이면 "연결 실패"가 아니라 설정 오류로 알린다(400).
    problem = local_endpoint_problem((os.environ.get('OLLAMA_HOST') or OLLAMA_DEFAULT_HOST).strip().rstrip('/'))
    if problem:
        raise ProviderError(problem, status=400, code=LOCAL_ENDPOINT_CODE)
    raise ProviderError(
        '로컬 모델(ollama)에 연결하지 못했어요. ollama가 켜져 있는지 확인해 주세요: %s\n'
        '(자동 선택은 로컬만 씁니다. 외부 무료 API는 설정에서 그 제공자를 직접 고를 때만 씁니다 — '
        '개발·검수용 HARU_ALLOW_EXTERNAL=1 필요)' % ollama_host(),
        status=503, code=LOCAL_UNREACHABLE_CODE,
    )


# ---------------------------------------------------------------- 요청 본문

def wire_messages(context):
    """제공자와 상관없이 같은 system + messages 목록."""
    messages = [{'role': 'system', 'content': context.get('system', SYSTEM_PROMPT)}]
    for item in context.get('messages') or []:
        messages.append({'role': item['role'], 'content': item['content']})
    return messages


def build_payload(provider, model, context):
    """제공자별 요청 본문. 네트워크 없이 검사할 수 있게 분리해 둔다."""
    if provider == RESEARCH_PROVIDER:
        # 연구 모델은 system·history를 받지 않는다(넣으면 400). 마지막 사용자 메시지만 보낸다.
        last_user = ''
        for item in reversed(context.get('messages') or []):
            if item.get('role') == 'user':
                last_user = item.get('content') or ''
                break
        return {
            'model': model,
            'messages': [{'role': 'user', 'content': last_user}],
            'stream': False,
            'temperature': 0,
            'max_tokens': RESEARCH_MAX_TOKENS,
        }

    wire = wire_messages(context)

    if provider == 'ollama':
        return {
            'model': model,
            'messages': wire,
            'stream': False,
            'options': {'temperature': 0.6, 'num_predict': 900},
        }
    if provider in LOCAL_OSS_PROVIDERS:
        return {'model': model, 'messages': wire, 'stream': False,
                'temperature': 0.6, 'max_tokens': 900}
    if provider in ('groq', 'openrouter'):
        return {
            'model': model,
            'messages': wire,
            'temperature': 0.6,
            'max_tokens': 900,
        }
    if provider == 'gemini':
        contents = [
            {'role': 'model' if m['role'] == 'assistant' else 'user',
             'parts': [{'text': m['content']}]}
            for m in context.get('messages') or []
        ]
        return {
            'systemInstruction': {'parts': [{'text': context.get('system', SYSTEM_PROMPT)}]},
            'contents': contents,
            'generationConfig': {'temperature': 0.6, 'maxOutputTokens': 900},
        }
    raise ProviderError('지원하지 않는 제공자입니다: %s' % provider, status=400)


# ---------------------------------------------------------------- 호출

def _open_stream(url, payload, headers, timeout=180, local=False):
    """POST로 열고 응답 스트림을 돌려준다(줄 단위로 읽는다). 연결 실패는 ProviderError.

    스트리밍 호출은 첫 next()에서 이 함수가 열리므로, 연결·인증·모델 없음 같은 오류는
    아직 응답 헤더를 보내기 전에 ProviderError로 올라온다(/v1 핸들러가 HTTP 상태로 돌려준다).
    local=True면 프록시·리다이렉트를 막은 opener로 연다(v0.4.0).
    """
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST')
    req.add_header('content-type', 'application/json')
    req.add_header('accept', 'text/event-stream, application/x-ndjson, application/json')
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        return _open(req, _socket_timeout(timeout), local=local)
    except urllib.error.HTTPError as err:
        raise _http_error(err, local=local)
    except urllib.error.URLError as err:
        raise ProviderError('제공자에 연결하지 못했어요: %s' % err.reason, status=502)
    except TimeoutError:
        raise ProviderError('제공자 응답이 너무 늦어요.', status=504)


def _post_json(url, payload, headers, timeout=45, local=False):
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST')
    req.add_header('content-type', 'application/json')
    for key, value in headers.items():
        req.add_header(key, value)

    try:
        with _open(req, _socket_timeout(timeout), local=local) as res:
            body = res.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as err:
        raise _http_error(err, local=local)
    except urllib.error.URLError as err:
        raise ProviderError('제공자에 연결하지 못했어요: %s' % err.reason, status=502)
    except TimeoutError:
        raise ProviderError('제공자 응답이 너무 늦어요.', status=504)

    try:
        return json.loads(body)
    except ValueError:
        raise ProviderError('제공자 응답을 해석하지 못했어요.', status=502)


def _gemini(model, payload):
    key = key_for('gemini')
    if not key:
        raise ProviderError('GEMINI_API_KEY가 없습니다.', status=503)

    url = (
        'https://generativelanguage.googleapis.com/v1beta/models/'
        + model
        + ':generateContent'
    )
    # 키는 쿼리스트링이 아니라 헤더로 보낸다(로그에 남지 않게).
    data = _post_json(url, payload, {'x-goog-api-key': key})

    candidates = data.get('candidates') or []
    if not candidates:
        raise ProviderError('모델이 빈 응답을 보냈어요.', status=502)
    parts = (candidates[0].get('content') or {}).get('parts') or []
    text = ''.join(p.get('text', '') for p in parts).strip()
    if not text:
        raise ProviderError('모델 응답이 비어 있어요.', status=502)

    usage = data.get('usageMetadata') or {}
    return {
        'reply': text,
        'usage': {
            'input': usage.get('promptTokenCount'),
            'output': usage.get('candidatesTokenCount'),
        },
    }


def _openai_compatible(provider, model, payload, base_url, extra_headers=None):
    key = key_for(provider)
    if not key:
        raise ProviderError('%s가 없습니다.' % ENV_KEYS[provider], status=503)
    if provider == 'openrouter' and not model.endswith(':free'):
        raise ProviderError('OpenRouter는 :free 모델만 호출합니다.', status=400)

    headers = {'authorization': 'Bearer ' + key}
    if extra_headers:
        headers.update(extra_headers)

    data = _post_json(base_url, payload, headers)
    choices = data.get('choices') or []
    if not choices:
        raise ProviderError('모델이 빈 응답을 보냈어요.', status=502)
    text = ((choices[0].get('message') or {}).get('content') or '').strip()
    if not text:
        raise ProviderError('모델 응답이 비어 있어요.', status=502)

    usage = data.get('usage') or {}
    return {
        'reply': text,
        'usage': {
            'input': usage.get('prompt_tokens'),
            'output': usage.get('completion_tokens'),
        },
    }


def _ollama(model, payload):
    try:
        data = _post_json(ollama_host() + '/api/chat', payload, {}, timeout=180, local=True)
    except ProviderError as err:
        message = str(err)
        if '연결하지 못했어요' in message:
            # 데몬이 꺼져 있을 때 — 앱은 계속 동작해야 한다.
            raise ProviderError(
                '로컬 모델(ollama)에 연결하지 못했어요. ollama가 켜져 있는지 확인해 주세요: %s'
                % ollama_host(),
                status=503, code=LOCAL_UNREACHABLE_CODE,
            )
        if '404' in message:
            raise ProviderError(
                '로컬에 \'%s\' 모델이 없어요. ollama pull %s 로 받아 주세요.' % (model, model),
                status=503, code=MODEL_NOT_INSTALLED_CODE,
            )
        raise

    text = ((data.get('message') or {}).get('content') or '').strip()
    if not text:
        # 모델을 아직 받지 않은 경우 ollama가 404를 준다.
        raise ProviderError('로컬 모델 응답이 비어 있어요. ollama pull %s 로 모델을 받아 주세요.' % model, status=503)

    return {
        'reply': text,
        'usage': {
            'input': data.get('prompt_eval_count'),
            'output': data.get('eval_count'),
        },
    }


def _research_error_text(detail):
    """연구 서버의 400 본문(OpenAI 모양 error.message)에서 사람이 읽을 문장만 꺼낸다."""
    try:
        parsed = json.loads(detail)
        if isinstance(parsed, dict):
            err = parsed.get('error')
            if isinstance(err, dict) and isinstance(err.get('message'), str):
                return err['message'][:300]
            if isinstance(err, str):
                return err[:300]
    except (TypeError, ValueError):
        pass
    return (detail or '').strip()[:300] or '이유가 전달되지 않았어요.'


def _research(model, payload):
    """연구용 로컬 모델 호출. 실패해도 다른 제공자로 폴백하지 않는다."""
    url = research_url() + '/v1/chat/completions'
    try:
        data = _post_json(url, payload, {}, timeout=30, local=True)
    except ProviderError as err:
        provider_status = getattr(err, 'provider_status', None)
        if provider_status == 400:
            # 지원 밖 요청은 연구 서버가 400으로 거절한다 — 그 문장을 사용자에게 보여준다.
            raise ProviderError(
                '연구용 모델이 이 요청을 지원하지 않아요: %s' % _research_error_text(getattr(err, 'detail', '')),
                status=400,
            )
        if '연결하지 못했어요' in str(err) or '너무 늦어요' in str(err):
            raise ProviderError(RESEARCH_DOWN_MESSAGE % research_url(), status=503)
        raise

    choices = data.get('choices') or []
    if not choices:
        raise ProviderError('연구용 모델이 빈 응답을 보냈어요.', status=502)
    text = ((choices[0].get('message') or {}).get('content') or '').strip()
    if not text:
        raise ProviderError('연구용 모델 응답이 비어 있어요.', status=502)
    usage = data.get('usage') or {}
    return {
        'reply': text,
        'usage': {'input': usage.get('prompt_tokens'), 'output': usage.get('completion_tokens')},
    }


def _stream_incomplete(partial, cause=None):
    """완료 신호 없이 끝난 스트림의 오류. 부분 조각 수·길이는 증거(메타)로만 남긴다.

    부분 응답 원문은 오류 문구에도 넣지 않는다 — 잘린 답을 사용자에게 완성처럼 보여 주지 않고,
    원문 취급은 result에만 둔다는 규칙(evidence)을 지킨다.
    """
    chunks = int((partial or {}).get('chunks') or 0)
    chars = int((partial or {}).get('chars') or 0)
    error = ProviderError(STREAM_INCOMPLETE_MESSAGE % (chunks, chars), status=502,
                          code=STREAM_INCOMPLETE_CODE)
    error.partial_chunks = chunks
    error.partial_chars = chars
    if cause is not None:
        error.stream_cause = '%s: %s' % (type(cause).__name__, str(cause)[:200])
    return error


def stream_chat(context, provider='', model=''):
    """대화 1회를 스트리밍으로. context는 context.build_context 결과.

    제너레이터가 차례로 내보내는 것:
      ('meta', {'provider','model','external'})  — 첫 next()에서 연결을 열고, 성공하면 한 번
      ('delta', '글자 조각')                      — 여러 번
      ('done', {'usage': {'input','output'} or {}}) — 마지막

    연결·정책·모델 오류는 첫 next()에서 ProviderError로 올라온다(응답 헤더를 보내기 전).
    ollama(NDJSON)와 groq/openrouter(OpenAI SSE)는 실제 생성 조각을 그대로 흘리고,
    gemini·연구 모델은 형식이 달라 한 번에 받아 한 덩어리로 흘린다(계약은 같다).
    실패해도 다른 제공자로 폴백하지 않는다.

    **완료는 완료 신호를 받았을 때만**(v0.4.2): `done: true` 또는 `data: [DONE]`을 실제로 받지 못한
    스트림은 `ProviderError(502, code=stream_ended_before_done)`이다. 연결이 끊겨 그냥 끝난 부분
    응답은 `done` 이벤트를 내보내지 않으므로 호출자는 그것을 성공으로 저장할 수 없다(fail-closed).
    완료 신호 뒤에 더 오는 데이터는 무시한다(그 시점에 읽기를 멈춘다).
    """
    provider, model = choose(provider, model)
    payload = build_payload(provider, model, context)

    if provider == 'ollama':
        payload = dict(payload)
        payload['stream'] = True
        try:
            res = _open_stream(ollama_host() + '/api/chat', payload, {}, local=True)
        except ProviderError as err:
            message = str(err)
            if '연결하지 못했어요' in message:
                raise ProviderError(
                    '로컬 모델(ollama)에 연결하지 못했어요. ollama가 켜져 있는지 확인해 주세요: %s'
                    % ollama_host(),
                    status=503, code=LOCAL_UNREACHABLE_CODE,
                )
            if '404' in message:
                raise ProviderError(
                    "로컬에 '%s' 모델이 없어요. ollama pull %s 로 받아 주세요." % (model, model),
                    status=503, code=MODEL_NOT_INSTALLED_CODE,
                )
            raise
        yield ('meta', {'provider': provider, 'model': model, 'external': False})
        usage = {}
        seen_done = False
        partial = {'chunks': 0, 'chars': 0}
        try:
            for raw in res:
                line = raw.decode('utf-8', 'replace').strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item, dict):
                    continue
                message = item.get('message')
                if message is not None and not isinstance(message, dict):
                    raise _stream_incomplete(partial)
                piece = message.get('content') if message is not None else None
                if piece is not None and not isinstance(piece, str):
                    raise _stream_incomplete(partial)
                if piece:
                    partial['chunks'] += 1
                    partial['chars'] += len(piece)
                    yield ('delta', piece)
                if isinstance(item, dict) and item.get('done') is True:
                    # 완료 신호를 실제로 받았다 — 여기서 확정하고, 뒤에 오는 데이터는 읽지 않는다.
                    seen_done = True
                    usage = {'input': item.get('prompt_eval_count'), 'output': item.get('eval_count')}
                    break
        except (OSError, http.client.HTTPException) as err:
            # 중간에 끊긴 연결(IncompleteRead·reset·소켓 타임아웃)도 "완료 신호 없이 끝남"이다.
            raise _stream_incomplete(partial, err)
        finally:
            try:
                res.close()
            except Exception:
                pass
        if not seen_done:
            raise _stream_incomplete(partial)
        yield ('done', {'usage': usage})
        return

    if provider in ('groq', 'openrouter'):
        key = key_for(provider)
        if not key:
            raise ProviderError('%s가 없습니다.' % ENV_KEYS[provider], status=503)
        if provider == 'openrouter' and not model.endswith(':free'):
            raise ProviderError('OpenRouter는 :free 모델만 호출합니다.', status=400)
        headers = {'authorization': 'Bearer ' + key}
        if provider == 'openrouter':
            headers['x-title'] = 'haru-v0.1'
            url = 'https://openrouter.ai/api/v1/chat/completions'
        else:
            url = 'https://api.groq.com/openai/v1/chat/completions'
        payload = dict(payload)
        payload['stream'] = True
        res = _open_stream(url, payload, headers)
        yield ('meta', {'provider': provider, 'model': model, 'external': True})
        usage = {}
        seen_done = False
        partial = {'chunks': 0, 'chars': 0}
        try:
            for raw in res:
                line = raw.decode('utf-8', 'replace').strip()
                if not line.startswith('data:'):
                    continue
                data = line[5:].strip()
                if data == '[DONE]':
                    # OpenAI 호환 스트림의 완료 신호 — 이때만 완료를 확정한다.
                    seen_done = True
                    break
                try:
                    item = json.loads(data)
                except ValueError:
                    continue
                if not isinstance(item, dict):
                    continue
                choices = item.get('choices') or []
                delta = (choices[0].get('delta') or {}) if choices else {}
                piece = delta.get('content') if isinstance(delta, dict) else ''
                if isinstance(piece, str) and piece:
                    partial['chunks'] += 1
                    partial['chars'] += len(piece)
                    yield ('delta', piece)
                if isinstance(item.get('usage'), dict):
                    usage = {'input': item['usage'].get('prompt_tokens'),
                             'output': item['usage'].get('completion_tokens')}
        except (OSError, http.client.HTTPException) as err:
            raise _stream_incomplete(partial, err)
        finally:
            try:
                res.close()
            except Exception:
                pass
        if not seen_done:
            raise _stream_incomplete(partial)
        yield ('done', {'usage': usage})
        return

    # gemini·연구 모델은 스트리밍 형식이 달라 한 번에 받아 한 덩어리로 내보낸다.
    result = chat(context, provider=provider, model=model)
    yield ('meta', {'provider': result['provider'], 'model': result['model'], 'external': result['external']})
    yield ('delta', result['reply'])
    yield ('done', {'usage': result.get('usage')})


def _oss_local_chat(provider, model, payload):
    url, _ = oss_local_config(provider, model)
    data = _post_json(url + '/v1/chat/completions', payload, {}, timeout=180, local=True)
    choices = data.get('choices') if isinstance(data, dict) else None
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ProviderError('로컬 모델 응답 형식 오류', status=502)
    choice = choices[0]
    msg = choice.get('message')
    if choice.get('finish_reason') != 'stop' or not isinstance(msg, dict) or msg.get('tool_calls'):
        raise ProviderError('로컬 모델 응답이 완료되지 않았어요.', status=502, code=STREAM_INCOMPLETE_CODE)
    text = msg.get('content')
    if not isinstance(text, str) or not text.strip():
        raise ProviderError('로컬 모델 응답이 비어 있어요.', status=502)
    usage = data.get('usage')
    usage = usage if isinstance(usage, dict) else {}
    return {'reply': text, 'usage': {'input': usage.get('prompt_tokens'), 'output': usage.get('completion_tokens')}}


def chat(context, provider='', model=''):
    """대화 1회. context는 context.py의 build_context 결과."""
    provider, model = choose(provider, model)
    payload = build_payload(provider, model, context)

    if provider == 'ollama':
        result = _ollama(model, payload)
    elif provider in LOCAL_OSS_PROVIDERS:
        result = _oss_local_chat(provider, model, payload)
    elif provider == 'gemini':
        result = _gemini(model, payload)
    elif provider == 'groq':
        result = _openai_compatible(
            'groq', model, payload, 'https://api.groq.com/openai/v1/chat/completions'
        )
    elif provider == 'openrouter':
        result = _openai_compatible(
            'openrouter',
            model,
            payload,
            'https://openrouter.ai/api/v1/chat/completions',
            {'x-title': 'haru-v0.1'},
        )
    elif provider == RESEARCH_PROVIDER:
        result = _research(model, payload)
    else:
        raise ProviderError('지원하지 않는 제공자입니다: %s' % provider, status=400)

    # 응답에 적히는 제공자·모델은 실제로 호출한 경로와 같아야 한다.
    result['provider'] = provider
    result['model'] = model
    result['external'] = provider != 'ollama' and provider not in LOCAL_OSS_PROVIDERS
    return result
