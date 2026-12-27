"""Actual offline CLI with synthetic local files and caller-approved snapshots."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'server' / 'artifact_versions.py'

class ArtifactFileCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / 'fixture.txt'
        self.original = b'approved synthetic content\n'
        self.path.write_bytes(self.original)
        digest = hashlib.sha256(self.original).hexdigest()
        self.row = dict(artifact_id='fixture', version=2, approved=True,
                        sha256=digest,verified_sha256=digest)

    def run_check(self, rows=None, version='2', path=None, raw=None):
        payload = json.dumps(rows if rows is not None else [self.row]).encode() if raw is None else raw
        result = subprocess.run([sys.executable, str(SCRIPT), '--artifact-id', 'fixture',
                                 '--version', version, '--file', str(path or self.path)],
                                input=payload, capture_output=True, timeout=5)
        self.assertNotIn(self.original.strip(), result.stdout + result.stderr)
        self.assertNotIn(str(self.root).encode(), result.stdout + result.stderr)
        self.assertNotEqual(result.stdout, b'', 'CLI must return an advisory result')
        return result.returncode, json.loads(result.stdout)

    def test_exact_local_bytes_match_latest_approved_snapshot(self):
        code, result = self.run_check([self.row, dict(self.row, version=3,approved=False)])
        self.assertEqual(code,0)
        self.assertEqual(result, {'state':'match', 'advisory_only':True})

    def test_changed_bytes_cannot_use_snapshot_digest_as_proof(self):
        self.path.write_bytes(b'tampered synthetic content\n')
        code,result = self.run_check()
        self.assertNotEqual(code,0)
        self.assertEqual(result,{'state':'unknown','reason':'digest_mismatch','advisory_only':True})

    def test_stale_or_disputed_approval_is_not_a_match(self):
        code,result=self.run_check(version='1')
        self.assertNotEqual(code,0)
        self.assertEqual(result['state'],'stale')
        for rows in ([self.row,dict(self.row,approved=False)], [dict(self.row,approved=False)], []):
            code,result=self.run_check(rows)
            self.assertNotEqual(code,0)
            self.assertEqual(result['state'],'unknown')

    def test_nonregular_missing_and_oversize_files_fail_closed(self):
        link = self.root / 'linked'
        link.symlink_to(self.path)
        fifo = self.root / 'fifo'
        os.mkfifo(fifo)
        large = self.root / 'large'
        with large.open('wb') as stream: stream.truncate(32*1024*1024+1)
        for path in (link,fifo,self.root,self.root/'missing',large):
            with self.subTest(path=path.name):
                code,result=self.run_check(path=path)
                self.assertNotEqual(code,0)
                self.assertEqual(result['state'],'unknown')

    def test_malformed_or_duplicate_manifest_never_approves(self):
        for raw in (b'{',b'{}',b'[null]', b'[{"approved":false,"approved":true}]',
                    b' '*1048577, b'\xff'):
            with self.subTest(size=len(raw)):
                code,result=self.run_check(raw=raw)
                self.assertNotEqual(code,0)
                self.assertEqual(result['state'],'unknown')
        code,result=self.run_check(version='0')
        self.assertNotEqual(code,0)
        self.assertEqual(result['state'],'unknown')

if __name__=='__main__': unittest.main()
