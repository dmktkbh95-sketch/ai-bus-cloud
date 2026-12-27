"""승인 토큰 해시 저장(#5 선별 포팅) — DB에는 원문이 아니라 sha256 해시만 남는다.

DB·백업이 새어도 저장값만으로는 실행을 열 수 없어야 하고, 해시 도입 전
평문으로 저장된 토큰은 fail-closed로 거부돼 다시 승인이 필요하다.
"""
import hashlib
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1] / "server"
sys.path.insert(0, str(SERVER))
import jobs


class ApprovalTokenHashTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.con = sqlite3.connect(Path(directory.name) / "jobs.db")
        self.addCleanup(self.con.close)
        self.con.row_factory = sqlite3.Row
        self.con.executescript((SERVER / "schema.sql").read_text())

    def _approved(self):
        with self.con:
            job, _ = jobs.create(self.con, title="fixture", payload={"message": "fixture"})
            job, token, _ = jobs.approve(self.con, job["id"], job["actionHash"])
        return job, token

    def _stored(self, job_id):
        return self.con.execute(
            "SELECT approval_token FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]

    def test_only_hash_is_stored_and_token_runs_once(self):
        job, token = self._approved()
        stored = self._stored(job["id"])
        self.assertNotEqual(stored, token)
        self.assertEqual(stored, hashlib.sha256(token.encode("utf-8")).hexdigest())
        with self.con:
            ran = jobs.run(self.con, job["id"], token)
        self.assertEqual(ran["state"], "running")
        self.assertIsNone(self._stored(job["id"]))
        # 1회용 — 같은 토큰 재사용은 거부된다.
        with self.assertRaises(jobs.JobError):
            with self.con:
                jobs.run(self.con, job["id"], token)

    def test_stored_hash_itself_is_not_a_token(self):
        job, token = self._approved()
        with self.assertRaises(jobs.JobError) as error:
            with self.con:
                jobs.run(self.con, job["id"], self._stored(job["id"]))
        self.assertEqual(error.exception.status, 403)
        # 틀린 토큰은 승인을 지우지 않는다(정당한 토큰은 여전히 유효).
        with self.con:
            self.assertEqual(jobs.run(self.con, job["id"], token)["state"], "running")

    def test_legacy_plaintext_row_fails_closed(self):
        job, token = self._approved()
        with self.con:
            self.con.execute("UPDATE jobs SET approval_token = ? WHERE id = ?",
                             (token, job["id"]))
        with self.assertRaises(jobs.JobError) as error:
            with self.con:
                jobs.run(self.con, job["id"], token)
        self.assertEqual(error.exception.status, 403)

    def test_reapproval_rotates_hash_and_invalidates_old_token(self):
        job, old_token = self._approved()
        with self.con:
            fresh = jobs.get(self.con, job["id"])
            _, new_token, _ = jobs.approve(self.con, job["id"], fresh["actionHash"])
        self.assertNotEqual(self._stored(job["id"]),
                            hashlib.sha256(old_token.encode("utf-8")).hexdigest())
        with self.assertRaises(jobs.JobError):
            with self.con:
                jobs.run(self.con, job["id"], old_token)
        with self.con:
            self.assertEqual(jobs.run(self.con, job["id"], new_token)["state"], "running")


if __name__ == "__main__":
    unittest.main()

