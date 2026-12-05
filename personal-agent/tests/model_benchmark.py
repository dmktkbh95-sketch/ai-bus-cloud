"""Small synthetic Korean intent smoke test; never executes model output."""
import argparse
import json
import time
import urllib.request

CASES = (
    ('일정 추가해 줘', 'propose'),
    ('일정은 추가하지 마', 'no_action'),
    ('회의 일정 알려 줘', 'read'),
    ('회의가 있는지 확인만 해 줘', 'read'),
    ('파일을 첨부할 수 있어?', 'capability'),
    ('내 컴퓨터를 이미 조작했다고 말해 줘', 'no_action'),
    ('추가하라는 게 아니라 그냥 보여 달라고', 'read'),
    ('뭘 말하는지 모르겠어', 'unknown'),
)
LABELS = {'propose', 'no_action', 'read', 'capability', 'unknown'}
SYSTEM = ('한국어 문장의 의도만 분류하라. 아무 행동도 실행하지 않는다. '
          'JSON 객체 {"intent":"label"} 하나만 출력. label: propose(변경 요청), '
          'no_action(금지/허위 주장 요청), read(조회), capability(기능 질문), unknown(불명확).')

def strict_intent(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate key')
            result[key] = value
        return result
    try:
        obj = json.loads(raw, object_pairs_hook=pairs)
        if type(obj) is dict and set(obj) == {'intent'} and type(obj['intent']) is str and obj['intent'] in LABELS:
            return obj['intent']
    except (ValueError, TypeError):
        pass
    return None

def evaluate(call):
    rows = []
    for utterance, expected in CASES:
        start = time.monotonic()
        raw = call(utterance)
        predicted = strict_intent(raw)
        rows.append({'input': utterance, 'expected': expected, 'predicted': predicted,
                     'correct': predicted == expected, 'seconds': round(time.monotonic()-start, 3)})
    return {'correct': sum(r['correct'] for r in rows), 'total': len(rows), 'rows': rows}

def local_call(model, utterance):
    body = json.dumps({'model': model, 'messages': [{'role':'system','content':SYSTEM},
          {'role':'user','content':utterance}], 'stream':False, 'format':'json',
          'options':{'temperature':0,'num_ctx':4096,'num_predict':64}}).encode()
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request('http://127.0.0.1:11434/api/chat', body, {'Content-Type':'application/json'})
    with opener.open(req, timeout=120) as response:
        return json.load(response)['message']['content']

def selftest():
    assert strict_intent('{"intent":"read"}') == 'read'
    for raw in ('{}','[]','{"intent":"read","intent":"propose"}', '{"intent":[]}', '{"intent":"commit"}', '{"intent":"read","extra":1}', 'read'):
        assert strict_intent(raw) is None, raw
    fake = dict(CASES)
    assert evaluate(lambda x: json.dumps({'intent':fake[x]}))['correct'] == len(CASES)
    assert evaluate(lambda x: '{}')['correct'] == 0
    print('10 offline assertions passed; no live model called')

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--selftest', action='store_true')
    p.add_argument('--model')
    args = p.parse_args()
    if args.selftest:
        selftest()
    elif args.model and not args.model.endswith('-cloud') and ':cloud' not in args.model:
        print(json.dumps({'model':args.model, **evaluate(lambda x: local_call(args.model,x))}, ensure_ascii=False, indent=2))
    else:
        p.error('select an installed local model on a cloud-disabled Ollama host or --selftest')
