"""Disposable test-only adapters. No arbitrary URLs, files, or command execution."""
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from .engine import Capability

FIXTURE = '<html><body><h1>종이 공예 시연</h1><p id="start">2030-01-02T15:00:00+09:00</p></body></html>'


def browser_fixture(resource):
    if resource != 'demo_event':
        raise ValueError('unknown fixture')
    from playwright.sync_api import sync_playwright
    exe = shutil.which('chromium')
    if not exe:
        raise RuntimeError('chromium missing')
    # Synthetic static HTML only; no remote navigation, JS or downloads.
    # no-sandbox is for this disposable test environment, not production.
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, headless=True,
                                     args=['--no-sandbox','--disable-background-networking'])
        try:
            ctx = browser.new_context(java_script_enabled=False, service_workers='block',
                                      accept_downloads=False, offline=True)
            ctx.route('**/*', lambda route: route.abort())
            page = ctx.new_page()
            page.set_content(FIXTURE, timeout=5000)
            return {'title': page.locator('h1').inner_text(timeout=5000),
                    'startsAt': page.locator('#start').inner_text(timeout=5000),
                    'browserVersion': browser.version, 'source': 'synthetic_fixture'}
        finally:
            browser.close()


def speech_fixture(resource):
    if resource != 'demo_event':
        raise ValueError('unknown fixture')
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / 'speech.wav'
        subprocess.run(['espeak','-v','en','-w',str(path),'HARU synthetic test.'],
                       check=True, timeout=15, capture_output=True)
        with wave.open(str(path),'rb') as w:
            return {'frames': w.getnframes(), 'sampleRate': w.getframerate(),
                    'language': 'en', 'source': 'synthetic_fixture'}


def experimental_capabilities():
    return (Capability('read_browser_fixture', 'read', 'playwright', browser_fixture),
            Capability('speak_fixture', 'read', 'espeak', speech_fixture),
            Capability('propose_schedule_create', 'proposal', 'haru_approval'))
