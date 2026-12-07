#!/usr/bin/env python3
"""프론트엔드 정적 점검 — 브라우저 없이 할 수 있는 범위까지.

  python3 tests/verify_frontend.py

확인하는 것
  1. index.html의 id와 JS의 $('#...') 참조가 맞는지
  2. 화면(section)과 하단 탭의 이름이 맞는지
  3. ES 모듈 import 경로가 실제 파일인지
  4. HTML/JS가 쓰는 CSS 클래스가 styles.css에 있는지
  5. JS 문법 (esprima가 있으면 진짜 파서로, 없으면 괄호 짝만)
  6. 코드에 키처럼 보이는 문자열이 없는지
"""

import re
import sys
from pathlib import Path

try:
    import esprima  # 있으면 JS 파서로 문법을 검사한다
except ImportError:
    esprima = None

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / 'app'

failures = []
checks = 0


def check(name, ok, detail=''):
    global checks
    checks += 1
    if ok:
        print('  ok   %s' % name)
    else:
        print('  FAIL %s %s' % (name, detail))
        failures.append(name)


def strip_js(src):
    """문자열·주석을 지운 나머지 (괄호 짝 검사용)."""
    out = []
    i, n = 0, len(src)
    quote = None
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ''
        if quote:
            if ch == '\\':
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ('"', "'", '`'):
            quote = ch
            i += 1
            continue
        if ch == '/' and nxt == '/':
            j = src.find('\n', i)
            i = n if j == -1 else j
            continue
        if ch == '/' and nxt == '*':
            j = src.find('*/', i + 2)
            i = n if j == -1 else j + 2
            continue
        out.append(ch)
        i += 1
    return ''.join(out), quote


def main():
    html = (APP / 'index.html').read_text(encoding='utf-8')
    css = (APP / 'styles.css').read_text(encoding='utf-8')
    js_files = sorted((APP / 'js').glob('*.js'))
    js_all = '\n'.join(p.read_text(encoding='utf-8') for p in js_files)

    print('1) id 참조')
    ids = set(re.findall(r'id="([A-Za-z0-9_-]+)"', html))
    refs = set(re.findall(r"\$\('#?([A-Za-z0-9_-]+)'\)", js_all))
    missing = sorted(refs - ids)
    check('%d개 id 참조 모두 존재' % len(refs), not missing, ', '.join(missing))

    print('2) 화면과 탭')
    screens = set(re.findall(r'data-screen="([a-z]+)"', html))
    tabs = set(re.findall(r'data-tab="([a-z]+)"', html))
    check('화면 4개', screens == {'home', 'chat', 'tasks', 'settings'}, str(screens))
    check('탭과 화면 이름 일치', screens == tabs, '%s vs %s' % (screens, tabs))
    check('기본 활성 화면 1개', html.count('screen is-active') == 1)

    print('3) 모듈 경로')
    imports = set()
    for path in js_files:
        imports |= set(re.findall(r"from '(\.[^']+)'", path.read_text(encoding='utf-8')))
    for rel in sorted(imports):
        target = (APP / 'js' / rel).resolve()
        check('import %s' % rel, target.is_file(), str(target))
    script = re.search(r'<script type="module" src="([^"]+)"', html)
    check('index.html 스크립트', bool(script) and (APP / script.group(1).lstrip('./')).is_file(),
          script.group(1) if script else '없음')
    check('스타일 링크', (APP / 'styles.css').is_file())

    print('4) CSS 클래스')
    css_classes = set(re.findall(r'\.([A-Za-z][A-Za-z0-9_-]*)', css))
    used = set()
    for attr in re.findall(r'class="([^"]+)"', html):
        used |= set(attr.split())
    for m in re.findall(r"className\s*=\s*'([^']+)'", js_all):
        used |= set(m.split())
    for m in re.findall(r"classList\.(?:add|toggle)\('([^']+)'", js_all):
        used.add(m)
    used = {c for c in used if not c.endswith('-')}  # 'badge--' + status 같은 연결 조각은 제외
    unknown = sorted(c for c in used if c not in css_classes)
    check('%d개 클래스 정의됨' % len(used), not unknown, ', '.join(unknown))

    dynamic = ['badge--running', 'badge--waiting', 'badge--done', 'badge--muted',
               'msg--user', 'msg--assistant', 'msg--thinking']
    check('동적 클래스 정의됨', all(c in css_classes for c in dynamic),
          ', '.join(c for c in dynamic if c not in css_classes))

    print('5) JS 문법')
    if esprima is None:
        print('  skip esprima 없음 — 괄호 짝만 검사합니다')
    for path in js_files:
        src = path.read_text(encoding='utf-8')
        if esprima is not None:
            # esprima(py)는 ES2020 문법을 모른다. 옵셔널 체이닝·널 병합만 같은 뜻의
            # 구문으로 바꿔 검사하고, 실제 오류(괄호·따옴표·잘못된 토큰)는 그대로 잡는다.
            probe = src.replace('?.', '.').replace('??', '||')
            try:
                esprima.parseModule(probe)
                check('%s ES 모듈 파싱' % path.name, True)
            except Exception as err:
                check('%s ES 모듈 파싱' % path.name, False, str(err))
        stripped, open_quote = strip_js(src)
        pairs = {'{': '}', '(': ')', '[': ']'}
        stack = []
        ok = True
        for ch in stripped:
            if ch in pairs:
                stack.append(ch)
            elif ch in pairs.values():
                if not stack or pairs[stack.pop()] != ch:
                    ok = False
                    break
        check('%s 괄호·따옴표 짝' % path.name, ok and not stack and not open_quote,
              'stack=%s quote=%s' % (stack[:5], open_quote))
        check('%s module/require 안 씀' % path.name,
              not re.search(r'^\s*(module\.exports|require\()', src, re.M))

    print('6) 비밀키 흔적')
    secrets = re.findall(
        r'(sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{30,}|gsk_[A-Za-z0-9]{20,}|sk-or-v1-[A-Za-z0-9]{20,})',
        js_all + html)
    check('코드에 키 없음', not secrets, str(secrets))

    print('7) 로컬 전용 런타임과 서버 데이터 계약')
    check('로컬 전용 요청', "provider: 'ollama'" in js_all and 'FREE_MODELS' not in js_all)
    check('토큰 헤더', 'X-Haru-Token' in js_all)
    check('서버 conversationId 저장', 'settings.conversationId=data.conversationId' in js_all)
    check('가짜 작업 seed 제거', 'seed(' not in js_all)
    check('인격 API', "'/api/persona'" in js_all and 'personaForm' in html)
    check('기억 승인', 'consent: true' in js_all and 'approveMemory' in js_all)
    import json
    config=json.loads((ROOT/'capacitor.config.json').read_text())
    check('Android 원격 HTTPS', config['server']['cleartext'] is False and config['android']['allowMixedContent'] is False)

    print()
    if failures:
        print('실패 %d건 / 확인 %d건' % (len(failures), checks))
        return 1
    print('전부 통과 (%d개 확인)' % checks)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
