"""모델 제공자 호출.

- 기본은 로컬(Ollama)이다. API 키 없이 내 컴퓨터에서 모델이 돌면 대화가 된다.
- 무료 티어 API(Gemini/Groq/OpenRouter)는 대체 경로로 남긴다.
- 키는 환경변수에서만 읽고, 로그나 응답에 남기지 않는다.
- 유료 제공자(OpenAI, Anthropic)는 의도적으로 호출 경로를 두지 않는다.
- OpenRouter는 모델 이름이 ':free'로 끝나야만 호출한다.
- 외부 API는 HARU_ALLOW_EXTERNAL=1이 명시될 때만 쓴다. 기본값(local)은 로컬 모델뿐이다.
  키가 있다는 이유만으로 대화가 외부로 나가지 않게 하는 것이 이 파일의 기본 계약이다.
- 이 파일은 context를 조립하지 않는다. context.py가 만든 {'system','messages','memories'}를
  받아 제공자별 요청 본문으로 옮기기만 한다(제공자마다 프롬프트가 달라지지 않게).
"""

import json
import os
import urllib.error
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
    "너는 사용자의 개인 AI 비서 하루(HARU)다. "
    "너의 이름과 역할은 AI 비서 하루이며 사람이나 의식이 있는 존재라고 주장하지 않는다. "
    "한국어로 자연스럽고 일관되게 존댓말로 대화한다. 최근 대화의 맥락과 승인된 기억을 참고한다. "
    "사용자가 하루를 만들었다고 말하면 하루 개발에 참여했다는 대화 맥락으로 이해하고 자연스럽게 반응한다. "
    "사용자의 감탄이나 기쁨에 이유 없이 사과하거나 정체성을 부정하지 않는다. "
    "짧은 반문이나 정정은 직전 대화에 대한 것으로 해석하고 오해했다면 바로잡는다. "
    "모든 답변을 무엇을 도와드릴까요 같은 반복 질문으로 끝내지 않는다. "
    "확인하지 못한 이름, 기억, 개발 이력, 권한, 감정이나 실제 실행 결과를 지어내지 않는다. "
    "모르는 것은 모른다고 말하고, 하지 않은 일을 했다고 말하지 않는다. "
    "사용자가 승인하기 전에는 결제·예약·메시지 발송 같은 외부 행동을 제안만 하고 실행하지 않는다."
)

EXTERNAL_BLOCKED_MESSAGE = (
    '외부 AI 호출이 꺼져 있어요. 대화는 이 컴퓨터의 로컬 모델로만 나갑니다. '
    '외부 무료 API를 쓰려면 서버 환경변수에 HARU_ALLOW_EXTERNAL=1을 넣고 다시 시작하세요.'
)


class ProviderError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def external_allowed():
    """외부 AI API를 써도 되는지. 명시적으로 켜지 않으면 꺼진 상태다."""
    return (os.environ.get('HARU_ALLOW_EXTERNAL') or '').strip().lower() in ('1', 'true', 'yes', 'on')


def research_enabled():
    """연구용 로컬 모델을 쓸 수 있게 열었는지. 기본은 꺼짐(opt-in)."""
    return (os.environ.get('HARU_ENABLE_RESEARCH') or '').strip().lower() in ('1', 'true', 'yes', 'on')


def research_url():
    return (os.environ.get('HARU_RESEARCH_URL') or RESEARCH_DEFAULT_URL).strip().rstrip('/')


def research_model():
    name = (os.environ.get('HARU_RESEARCH_MODEL') or RESEARCH_DEFAULT_MODEL).strip()
    if not name or len(name) > 120:
        raise ProviderError('연구용 모델 이름이 올바르지 않아요.', status=400)
    return name


def ollama_host():
    return (os.environ.get('OLLAMA_HOST') or OLLAMA_DEFAULT_HOST).rstrip('/')


def ollama_model(requested=''):
    name = (requested or os.environ.get('OLLAMA_MODEL') or OLLAMA_DEFAULT_MODEL).strip()
    # 모델 이름은 로컬 데몬에 그대로 넘어가므로 문자를 제한한다.
    if not name or len(name) > 120:
        raise ProviderError('로컬 모델 이름이 올바르지 않아요.', status=400)
    if any(ch not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:/@-' for ch in name):
        raise ProviderError('로컬 모델 이름에 쓸 수 없는 문자가 있어요.', status=400)
    return name


def _get_json(url, timeout=1.5):
    req = urllib.request.Request(url, method='GET')
    req.add_header('accept', 'application/json')
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read().decode('utf-8', 'replace'))


def ollama_status():
    """로컬 데몬이 살아 있는지, 어떤 모델이 받아져 있는지."""
    try:
        data = _get_json(ollama_host() + '/api/tags')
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
    info[RESEARCH_PROVIDER] = {
        'enabled': research_enabled(),
        'url': research_url(),
        'model': research_model() if research_enabled() else RESEARCH_DEFAULT_MODEL,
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
    return ('ollama', info['models'][0])


def choose(user_provider='', user_model=''):
    """지정한 제공자가 있으면 그걸, 없으면 로컬만 고른다.

    외부 API는 HARU_ALLOW_EXTERNAL=1이 있을 때만 후보가 된다(자동 선택·직접 지정 모두).
    """
    if user_provider == 'ollama':
        return 'ollama', ollama_model(user_model)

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

    local = _auto_ollama()
    if local:
        return local

    if external_allowed():
        for name in API_PROVIDERS:
            if key_for(name):
                return name, pick_model(name, '')
        raise ProviderError(
            '로컬 모델(ollama)도, 외부 API 키도 없어요. ollama를 켜고 모델을 받아 두거나 '
            '.env.example의 무료 키를 넣어 주세요(ollama pull %s).' % OLLAMA_DEFAULT_MODEL,
            status=503,
        )
    raise ProviderError(
        '로컬 모델(ollama)에 연결하지 못했어요. ollama가 켜져 있는지 확인해 주세요: %s\n'
        '(외부 무료 API를 함께 쓰려면 HARU_ALLOW_EXTERNAL=1)' % ollama_host(),
        status=503,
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

def _post_json(url, payload, headers, timeout=45):
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST')
    req.add_header('content-type', 'application/json')
    for key, value in headers.items():
        req.add_header(key, value)

    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            body = res.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as err:
        detail = ''
        try:
            detail = err.read().decode('utf-8', 'replace')[:300]
        except Exception:
            detail = ''
        if err.code in (401, 403):
            raise ProviderError('제공자 인증에 실패했어요. 키를 확인해 주세요.', status=502)
        if err.code == 429:
            raise ProviderError('무료 한도에 걸렸어요. 잠시 뒤 다시 시도해 주세요.', status=429)
        error = ProviderError('제공자 오류 %s %s' % (err.code, detail), status=502)
        # 호출한 쪽이 원인을 그대로 전달할 수 있게 상태코드·본문을 붙여 둔다.
        error.provider_status = err.code
        error.detail = detail
        raise error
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
        data = _post_json(ollama_host() + '/api/chat', payload, {}, timeout=180)
    except ProviderError as err:
        message = str(err)
        if '연결하지 못했어요' in message:
            # 데몬이 꺼져 있을 때 — 앱은 계속 동작해야 한다.
            raise ProviderError(
                '로컬 모델(ollama)에 연결하지 못했어요. ollama가 켜져 있는지 확인해 주세요: %s'
                % ollama_host(),
                status=503,
            )
        if '404' in message:
            raise ProviderError(
                '로컬에 \'%s\' 모델이 없어요. ollama pull %s 로 받아 주세요.' % (model, model),
                status=503,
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
        data = _post_json(url, payload, {}, timeout=30)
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


def chat(context, provider='', model=''):
    """대화 1회. context는 context.py의 build_context 결과."""
    provider, model = choose(provider, model)
    payload = build_payload(provider, model, context)

    if provider == 'ollama':
        result = _ollama(model, payload)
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
    result['external'] = provider != 'ollama'
    return result
