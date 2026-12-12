from pathlib import Path
import shutil
import sys

repo, ui = map(Path, sys.argv[1:3])
src = repo / 'personal-agent/app'
out = ui / 'public'
for relative in ('site-handoff.html', 'site-handoff.css', 'js/site-handoff-page.mjs', 'js/site-handoff.mjs', 'js/site-handoff-native-return.mjs'):
    p = out / relative
    p.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src / relative, p)

def replace_once(path, before, after):
    s = path.read_text()
    if s.count(before) != 1:
        raise SystemExit(f'Expected exactly one integration point in {path.name}')
    path.write_text(s.replace(before, after))

replace_once(out / 'site-handoff.html', 'href="./index.html#chat"', 'href="./index.html"')
replace_once(ui / 'src/components/connections/ConnectionsScreen.jsx', '      <PageBody>\n', '''      <PageBody>
        <section aria-label="사이트 로그인 이어하기" className="mb-4 rounded-xl border border-border bg-surface px-3.5 py-3">
          <a href="/site-handoff.html" className="flex min-h-11 items-center font-medium text-foreground underline underline-offset-4">사이트 로그인 이어하기</a>
          <p className="text-[12px] leading-relaxed text-muted-foreground">모의 테스트만 지원합니다. 실제 사이트 로그인이나 외부 작업은 실행하지 않습니다.</p>
        </section>
''')
