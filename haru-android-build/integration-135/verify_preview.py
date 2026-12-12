from pathlib import Path
import sys
root = Path(sys.argv[1])
for name in ('site-handoff.html', 'site-handoff.css', 'js/site-handoff-page.mjs', 'js/site-handoff.mjs', 'js/site-handoff-native-return.mjs'):
    assert (root / name).is_file(), f'missing #135 web asset: {name}'
assert '<a href="./index.html">' in (root/'site-handoff.html').read_text(), 'return does not lead to Base44'
assert any(b'/site-handoff.html' in p.read_bytes() and '로그인 이어하기'.encode() in p.read_bytes() for p in (root/'assets').glob('*.js')), 'missing reachable link in Base44 bundle'
