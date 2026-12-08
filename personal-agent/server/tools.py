"""도구 호출 — 로컬 모델이 부를 수 있는 도구 스펙과, 모델 글에서 그 호출을 꺼내는 파서.

왜 글에서 꺼내나: 이 서버는 제공자마다 다른 도구 호출 규약(Ollama `tools`, OpenAI
`tool_calls`, Gemini `functionCall`)을 각각 배선하지 않고 **한 가지 글 모양**만 약속한다.
모델이 아래 모양의 JSON 블록을 내면 도구 호출로 읽고, 그 밖의 글은 평소 답변으로 그대로 둔다.

    ```json
    {"tool": "create_task", "arguments": {"text": "월요일 보고서 초안", "due_at": "2026-12-08T09:00:00+09:00"}}
    ```

<tool_call>...</tool_call>로 감싸도 되고, 답변 전체가 JSON 하나여도 된다(코드블록 없이).
배열로 여러 개를 한 번에 내도 된다.

안전 규칙
  - 스펙을 벗어난 호출(모르는 도구·필수 인자 없음·형식 오류)은 **오류가 아니라 일반 답변**으로 처리한다.
    모델의 말이 조금 어긋났다고 대화를 실패시키지 않는다.
  - 상태를 바꾸는 도구(create_task·create_reminder)는 여기서 실행하지 않는다. 호출 하나가
    기존 승인 경로의 작업(jobs, `pending_approval`) 하나가 될 뿐이고, 사용자가 앱에서 승인해야
    실행된다. 승인 없이는 아무것도 만들어지지 않는다.
  - list_tasks는 읽기만 하므로 그 자리에서 실행해 결과를 돌려준다(새 작업을 만들지 않는다).
  - web_search는 **스텁**이다. 스펙만 있고 실제 검색은 하지 않으며 `not_configured`를 돌려준다
    (외부 API 호출 금지 — 이 서버는 표준 라이브러리·로컬 모델만 쓴다).
"""

import json
import re

STATUS_AVAILABLE = 'available'
STATUS_STUB = 'stub'

# 순서가 곧 health·문서에 보이는 순서다.
TOOL_SPECS = (
    {
        'name': 'create_task',
        'description': '사용자를 대신해 할 일 하나를 만든다. 실행은 사용자가 승인한 뒤에만 된다.',
        'parameters': {
            'type': 'object',
            'properties': {
                'text': {'type': 'string', 'description': '할 일 내용'},
                'due_at': {'type': 'string', 'description': '마감 시각(ISO 8601, 선택)'},
            },
            'required': ['text'],
        },
        'requiresApproval': True,
        'status': STATUS_AVAILABLE,
    },
    {
        'name': 'create_reminder',
        'description': '정한 시각에 챙길 일을 만든다. 실행은 사용자가 승인한 뒤에만 된다.',
        'parameters': {
            'type': 'object',
            'properties': {
                'text': {'type': 'string', 'description': '알릴 내용'},
                'at': {'type': 'string', 'description': '알림 시각(ISO 8601)'},
            },
            'required': ['text', 'at'],
        },
        'requiresApproval': True,
        'status': STATUS_AVAILABLE,
    },
    {
        'name': 'list_tasks',
        'description': '지금 남아 있는 작업(승인 대기·실행 중)을 읽는다. 상태를 바꾸지 않는다.',
        'parameters': {'type': 'object', 'properties': {}, 'required': []},
        'requiresApproval': False,
        'status': STATUS_AVAILABLE,
    },
    {
        'name': 'web_search',
        'description': '웹을 검색한다. 아직 연결되지 않았다(스텁).',
        'parameters': {
            'type': 'object',
            'properties': {'query': {'type': 'string', 'description': '검색어'}},
            'required': ['query'],
        },
        'requiresApproval': False,
        'status': STATUS_STUB,
    },
)

MUTATING_TOOLS = ('create_task', 'create_reminder')
READONLY_TOOLS = ('list_tasks', 'web_search')
MAX_CALLS = 5
MAX_TEXT = 4000
MAX_TIME = 64

_BY_NAME = {spec['name']: spec for spec in TOOL_SPECS}
_TOOL_CALL_BLOCK = re.compile(r'<tool_call>\s*(.*?)\s*</tool_call>', re.S)
_FENCE_BLOCK = re.compile(r'```(?:json|tool_call|tool)?\s*\r?\n?(.*?)```', re.S)


def names():
    return [spec['name'] for spec in TOOL_SPECS]


def specs():
    """health·문서에 그대로 싣는 사본(호출자가 고쳐도 원본이 흔들리지 않게)."""
    return json.loads(json.dumps(TOOL_SPECS, ensure_ascii=False))


def health_list():
    """`/api/health`의 `tools` — 이름·상태·승인 필요 여부를 한눈에."""
    return [{'name': spec['name'], 'status': spec['status'],
             'requiresApproval': spec['requiresApproval'],
             'description': spec['description']} for spec in TOOL_SPECS]


def prompt_block():
    """모델에게 도구 스펙을 알려 주는 짧은 안내. 시스템 메시지 끝에 붙는다.

    스펙 전체를 그대로 넣지 않고 이름·인자만 적는다(프롬프트가 길어지면 로컬 모델이 흔들린다).
    """
    lines = [
        '',
        '[도구] 필요하면 아래 도구를 부를 수 있다. 부를 때는 답변 안에 ```json 코드블록 하나로',
        '{"tool": "<이름>", "arguments": {<인자>}} 만 쓰고, 실행은 사용자가 승인한다는 것을 안다.',
    ]
    for spec in TOOL_SPECS:
        if spec['status'] == STATUS_STUB:
            continue
        params = spec['parameters'].get('properties') or {}
        required = spec['parameters'].get('required') or []
        args = ', '.join('%s%s' % (name, '' if name in required else '?') for name in params)
        lines.append('- %s(%s): %s' % (spec['name'], args, spec['description']))
    lines.append('인자를 지어내지 말고, 모르면 도구를 부르지 않는다.')
    return '\n'.join(lines)


# ---------------------------------------------------------------- 파싱

def _as_call(item):
    """dict 하나를 {'name','arguments'}로 정규화한다. 모양이 다르면 None."""
    if not isinstance(item, dict):
        return None
    name = item.get('tool') if isinstance(item.get('tool'), str) else item.get('name')
    args = item.get('arguments', item.get('args', item.get('parameters')))
    function = item.get('function')
    if isinstance(function, dict):
        if not isinstance(name, str) and isinstance(function.get('name'), str):
            name = function.get('name')
        if args is None and 'arguments' in function:
            args = function.get('arguments')
    if not isinstance(name, str) or not name.strip():
        return None
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return None
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return None
    return {'name': name.strip(), 'arguments': args}


def _candidate_spans(text):
    """(시작, 끝, 본문) — 도구 호출일 수 있는 JSON 조각의 위치."""
    spans = []
    taken = []
    for pattern in (_TOOL_CALL_BLOCK, _FENCE_BLOCK):
        for match in pattern.finditer(text):
            if any(start <= match.start() < end for start, end in taken):
                continue
            spans.append((match.start(), match.end(), match.group(1)))
            taken.append((match.start(), match.end()))
    stripped = text.strip()
    if (stripped.startswith('{') or stripped.startswith('[')) and not spans:
        spans.append((0, len(text), stripped))
    return spans


def validate(name, arguments):
    """(정규화된 인자, 문제설명 or None). 스펙 밖이면 문제설명을 돌려준다(예외 아님)."""
    spec = _BY_NAME.get(name)
    if spec is None:
        return None, 'unknown_tool'
    arguments = arguments if isinstance(arguments, dict) else {}
    properties = spec['parameters'].get('properties') or {}
    required = spec['parameters'].get('required') or []
    normalized = {}
    for key in properties:
        if key in arguments:
            normalized[key] = arguments[key]
    for key in required:
        value = normalized.get(key)
        if key in ('text', 'at', 'due_at', 'query'):
            if not isinstance(value, str) or not value.strip():
                return None, 'missing_%s' % key
            normalized[key] = value.strip()[:MAX_TEXT if key == 'text' else MAX_TIME]
        else:
            if value is None or value == '':
                return None, 'missing_%s' % key
    for key, rule in properties.items():
        if key in required or key not in normalized:
            continue
        if rule.get('type') == 'string':
            value = normalized[key]
            if not isinstance(value, str):
                return None, 'invalid_%s' % key
            normalized[key] = value.strip()[:MAX_TEXT if key == 'text' else MAX_TIME]
    # 스펙에 없는 인자는 버린다.
    return normalized, None


def parse(text):
    """모델 글에서 도구 호출을 꺼낸다.

    반환: {'calls': [{'name','arguments'}], 'cleaned': str, 'ignored': [{'reason','name'}]}
    - calls가 비면 도구 호출이 없다는 뜻이고, cleaned는 원문 그대로다.
    - 호출이 있으면 cleaned에서 그 JSON 블록을 지운 글을 준다(화면에 빈 JSON을 보이지 않게).
    """
    result = {'calls': [], 'cleaned': text if isinstance(text, str) else '', 'ignored': []}
    if not isinstance(text, str) or not text.strip():
        return result
    removals = []
    for start, end, raw in _candidate_spans(text):
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            continue
        items = payload if isinstance(payload, list) else [payload]
        accepted = []
        for item in items:
            call = _as_call(item)
            if call is None:
                result['ignored'].append({'reason': 'not_a_call', 'name': None})
                continue
            arguments, problem = validate(call['name'], call['arguments'])
            if problem:
                result['ignored'].append({'reason': problem, 'name': call['name']})
                continue
            accepted.append({'name': call['name'], 'arguments': arguments})
        if accepted:
            result['calls'].extend(accepted)
            removals.append((start, end))
    if len(result['calls']) > MAX_CALLS:
        result['ignored'].extend({'reason': 'too_many_calls', 'name': call['name']}
                                 for call in result['calls'][MAX_CALLS:])
        result['calls'] = result['calls'][:MAX_CALLS]
    if removals:
        cleaned = []
        cursor = 0
        for start, end in sorted(removals):
            cleaned.append(text[cursor:start])
            cursor = end
        cleaned.append(text[cursor:])
        result['cleaned'] = re.sub(r'\n{3,}', '\n\n', ''.join(cleaned)).strip()
    return result


# ---------------------------------------------------------------- 실행(읽기 전용)

def run_readonly(name, arguments, con, limit=20):
    """상태를 바꾸지 않는 도구만 그 자리에서 실행한다. 반환: (결과 dict, 오류 code or None)."""
    if name == 'list_tasks':
        rows = con.execute(
            'SELECT id, title, state, payload, created_at FROM jobs '
            "WHERE state IN ('pending_approval', 'running') ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        tasks = []
        for row in rows:
            summary = row['title'] or ''
            try:
                payload = json.loads(row['payload'] or '{}')
                if isinstance(payload, dict) and isinstance(payload.get('message'), str):
                    summary = payload['message'].strip() or summary
            except (TypeError, ValueError):
                pass
            tasks.append({'id': row['id'], 'title': row['title'], 'state': row['state'],
                          'summary': summary[:200], 'createdAt': row['created_at']})
        return {'tasks': tasks, 'count': len(tasks)}, None
    if name == 'web_search':
        return {'status': 'not_configured',
                'message': '웹 검색은 아직 연결되지 않았어요. 검색 도구 스펙만 있고 외부 호출은 하지 않습니다.'}, None
    return None, 'not_readonly'
