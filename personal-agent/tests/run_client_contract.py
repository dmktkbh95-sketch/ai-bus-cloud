"""Start actual v0.1.1 server and fake Ollama; run Node fetch client, no external APIs."""
import os, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from smoke_test import FakeOllama
ROOT=Path(__file__).resolve().parent.parent
fake=FakeOllama(); fake.start()
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
base=f'http://127.0.0.1:{port}'
try:
    with tempfile.TemporaryDirectory() as tmp:
        token='test-only-local-contract-token'
        env={**os.environ,'HARU_HOST':'127.0.0.1','HARU_PORT':str(port),'HARU_TOKEN':token,'HARU_DB':str(Path(tmp)/'db.sqlite'),'OLLAMA_HOST':fake.base,'HARU_ALLOW_EXTERNAL':'0','HARU_ENABLE_RESEARCH':'0','TEST_HARU_BASE':base,'TEST_HARU_TOKEN':token}
        proc=subprocess.Popen([sys.executable,'server/app.py'],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for i in range(80):
                try: urllib.request.urlopen(base,timeout=.4).close();break
                except OSError: time.sleep(.1)
            else: raise RuntimeError('server failed to start')
            major=int(subprocess.check_output(['node','--version'], text=True).lstrip('v').split('.')[0])
            flags=[] if major >= 24 else ['--experimental-default-type=module']
            subprocess.run(['node',*flags,'tests/client_contract.mjs'],cwd=ROOT,env=env,check=True,timeout=30)
            assert len(fake.received)==2
            assert any('커피는 아메리카노' in m['content'] for m in fake.received[0]['messages'])
            assert any(m['content']=='내 커피 취향은?' for m in fake.received[1]['messages'])
            print('Additional provider capture checks: 3/3 passed.')
        finally: proc.terminate();proc.wait(timeout=10)
finally: fake.stop()
