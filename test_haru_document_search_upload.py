"""Run synthetic document upload contracts in the existing offline gate."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parent
TESTS=ROOT/'personal-agent'/'tests'

class DocumentSearchUploadOffline(unittest.TestCase):
    def test_local_upload_and_client(self):
        for cmd in ([sys.executable,str(TESTS/'test_document_search_upload.py')],
                    ['node','--test','--test-reporter=tap',str(TESTS/'test_document_search_upload_client.mjs')]):
            with self.subTest(program=cmd[0]):
                result=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,timeout=45)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
