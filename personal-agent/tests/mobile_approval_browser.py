"""Exercise the HARU mobile approval form against an isolated HTTP server."""
import os
from pathlib import Path
import sys
import tempfile
import threading
from contextlib import closing
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
import app
import jobs


def screenshot(page, filename):
    output = os.environ.get('HARU_SCREENSHOT_DIR')
    if output:
        directory = Path(output)
        directory.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(directory / filename))


def exercise(page, origin):
    writes = []

    def record(request):
        if request.method == 'POST':
            writes.append(request.url.removeprefix(origin))

    page.on('request', record)
    # Freeze the clock before the app registers its ten-second refresh.
    page.clock.install(time='2026-12-06T00:00:00Z')
    page.clock.pause_at('2026-12-06T00:00:01Z')
    page.goto(origin)
    assert page.evaluate('innerWidth') == 390
    assert page.evaluate('innerHeight') == 844
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == 'rgb(255, 255, 255)'
    expect(page.locator('#chatSend')).to_be_disabled()
    page.locator('[data-tab="settings"]').click()
    expect(page.locator('#localModel')).to_be_disabled()
    page.locator('#serverToken').fill('browser-fixture')
    page.locator('#testServer').click()
    expect(page.locator('#testResult')).to_have_text('서버 연결 확인')
    # Fixture has no Ollama daemon: never invent an available model.
    expect(page.locator('#localModel')).to_be_disabled()
    expect(page.locator('#chatSend')).to_be_disabled()
    page.locator('[data-tab="tasks"]').click()
    initial = page.locator('#taskList li').filter(has_text='기존 작업')
    expect(initial.get_by_role('button', name='승인하고 실행')).to_be_enabled(timeout=2000)
    page.locator('#jobInput').fill('모바일 합성 작업')
    page.locator('#jobSubmit').click()
    row = page.locator('#taskList li').filter(has_text='모바일 합성 작업')
    button = row.get_by_role('button', name='승인하고 실행')
    expect(button).to_be_enabled(timeout=2000)
    assert page.evaluate('document.documentElement.scrollWidth') == 390
    expect(button).to_be_in_viewport(ratio=1)
    screenshot(page, '01-pending.png')
    summary = row.locator('.row-meta').inner_text()
    dialogs = []

    def confirm_action(dialog, accept):
        dialogs.append((dialog.type, dialog.message))
        if accept:
            dialog.accept()
        else:
            dialog.dismiss()

    page.once('dialog', lambda dialog: confirm_action(dialog, False))
    button.click()
    expect(row.locator('.badge')).to_have_text('승인 대기')
    assert writes == ['/api/jobs'], writes
    with closing(app.connect()) as con:
        pending = con.execute('SELECT state, attempt FROM jobs WHERE title=?',
                              ('모바일 합성 작업',)).fetchone()
    assert pending['state'] == 'pending_approval' and pending['attempt'] == 0
    page.once('dialog', lambda dialog: confirm_action(dialog, True))
    button.click()
    expect(row.locator('.badge')).to_have_text('실행 중')
    with closing(app.connect()) as con:
        result = con.execute('SELECT id, state, attempt, started_at FROM jobs WHERE title=?',
                             ('모바일 합성 작업',)).fetchone()
    assert result['state'] == 'running' and result['attempt'] == 1 and result['started_at'] is None
    assert len(dialogs) == 2 and dialogs[0] == dialogs[1]
    assert dialogs[0][0] == 'confirm' and summary and summary in dialogs[0][1]
    prefix = '/api/jobs/' + str(result['id'])
    assert writes == ['/api/jobs', prefix + '/approve', prefix + '/run'], writes
    expect(initial.get_by_role('button', name='승인하고 실행')).to_be_enabled()
    expect(button).to_have_count(0)
    screenshot(page, '02-running.png')


def main():
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
        'HARU_TOKEN': 'browser-fixture', 'HARU_ALLOW_EXTERNAL': '0', 'HARU_WORKER': '0',
        'HARU_HMAC_KEY_PATH': str(Path(tmp) / 'test.key'), 'OLLAMA_HOST': 'http://127.0.0.1:1',
    }), patch.object(app, 'DB_PATH', Path(tmp) / 'test.db'):
        app.init_db()
        with closing(app.connect()) as con, con:
            jobs.create(con, title='기존 작업')
        with ThreadingHTTPServer(('127.0.0.1', 0), app.Handler) as server, sync_playwright() as pw:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE'))
                try:
                    page = browser.new_page(viewport={'width': 390, 'height': 844},
                                            is_mobile=True, has_touch=True, color_scheme='light')
                    exercise(page, f'http://127.0.0.1:{server.server_port}')
                    print(f'PASS Chromium {browser.version}: connect, create, dismiss, approve once')
                finally:
                    browser.close()
            finally:
                server.shutdown()
                thread.join()


if __name__ == '__main__':
    main()
