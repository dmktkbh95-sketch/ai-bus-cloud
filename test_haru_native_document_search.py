"""Execute native document search fixtures in the existing offline CI."""
from pathlib import Path
import sys
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent
TESTS = ROOT/'personal-agent'/'tests'

class NativeDocumentOfflineTests(unittest.TestCase):
    def test_native_http_and_browser(self):
        commands=([sys.executable,str(TESTS/'test_native_document_search.py')],
                  ['node','--test','--test-reporter=tap',str(TESTS/'test_native_document_search_client.mjs')])
        for cmd in commands:
            with self.subTest(program=cmd[0]):
                result=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,timeout=45)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
