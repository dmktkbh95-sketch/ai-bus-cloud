from pathlib import Path
import shutil, sys, re
source, app = map(Path, sys.argv[1:3])
def change(name, old, new):
    p = app / name
    s = p.read_text()
    if s.count(old) != 1: raise RuntimeError(f'Missing or ambiguous change in {name}')
    p.write_text(s.replace(old, new))
shutil.copyfile(source/'offline.mjs', app/'src/lib/offline.mjs')
change('src/lib/haru-runtime.mjs', "import * as api from './legacy-api.mjs';",
       "import * as api from './legacy-api.mjs';\nimport { offlineRequest } from './offline.mjs';")
change('src/lib/haru-runtime.mjs', '    const c = getSession();',
       "    const c = { token: 'mock-only', origin: 'https://localhost', model: 'auto' };")
change('src/lib/haru-runtime.mjs', '    const c = cfg();\n    return api.request(c.origin, path, method, body, ms, c.token);',
       '    return offlineRequest(path, method, body);')
change('src/lib/haru-runtime.mjs', "  hasToken: () => !!readStoredSession()?.token,", "  hasToken: () => true,")
change('src/lib/haru-runtime.mjs', "name: 'HARU AWS API',\n          status: 'connected',",
       "name: '오프라인 예시 데이터',\n          status: 'disconnected',")
change('src/lib/haru-runtime.mjs', "name: 'HARU 실행 워커'", "name: '예시 워커 (미연결)'")
change('src/lib/haru-runtime.mjs', "full_name: 'HARU', email: readStoredSession()?.origin || api.DEFAULT_HARU_ORIGIN", "full_name: '오프라인 체험', email: ''")
change('src/lib/haru-runtime.mjs', "  if (!browser()) throw Error('브라우저에서 연결하세요.');", "  if (true) throw Error('오프라인 체험에서는 서버 연결을 지원하지 않습니다.');")
change('src/components/shell/AppShell.jsx','        {children}', '''        <div className="bg-amber-100 px-4 py-2 text-center text-xs font-semibold text-amber-950">오프라인 체험 · 예시 화면 · 실제 서버 미연결</div>
        {children}''')
(app/'src/components/auth/LoginPage.jsx').write_text('''export function LoginPage() { return <main className="mx-auto max-w-md p-8"><h1>HARU 오프라인 체험</h1><p>실서버에 연결하지 않습니다.</p><a href="/">코드 없이 체험 시작</a></main>; }
''')
for f in ('index.html', 'src/routes/__root.jsx'):
    p=app/f
    s=p.read_text()
    if f=='index.html':
        s=re.sub(r'<link rel="stylesheet" href="https://cdn\.jsdelivr\.net/[^"]+">','',s)
        s=s.replace('<head>', '<head><meta http-equiv="Content-Security-Policy" content="connect-src \'none\'; form-action \'none\'; object-src \'none\'">')
    else:
        s=re.sub(r'      \{\s*rel: "stylesheet",\s*href: "https://cdn\.jsdelivr\.net/[^"]+",\s*\},','',s)
    p.write_text(s)
