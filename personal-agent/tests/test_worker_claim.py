"""Worker claim identity and process contention on a temporary SQLite database."""
import multiprocessing
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import app
import jobs
import worker

STAMP = '2026-12-05T12:00:00.123+00:00'


class NoReturning(sqlite3.Connection):
    """Use the old SQLite syntax path while retaining real database locking."""
    def execute(self, statement, *args):
        if ' RETURNING ' in statement:
            raise sqlite3.OperationalError('near "RETURNING": syntax error')
        return super().execute(statement, *args)


def connection(path, factory):
    con = sqlite3.connect(path, timeout=5, factory=factory)
    con.row_factory = sqlite3.Row
    return con


def claim_together(path, factory, barrier, output):
    with closing(connection(path, factory)) as con:
        barrier.wait(timeout=15)
        output.put(worker.claim(con, now=STAMP))


class WorkerClaim(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test.db'
        settings = patch.dict(os.environ, HARU_HMAC_KEY_PATH=str(Path(folder.name) / 'key'))
        settings.start()
        self.addCleanup(settings.stop)
        with patch.object(app, 'DB_PATH', self.path):
            app.init_db()
        self.con = connection(self.path, sqlite3.Connection)
        self.addCleanup(self.con.close)

    def job(self, name):
        with self.con:
            job, _ = jobs.create(self.con, title=name)
            return job

    def release(self, job):
        with self.con:
            _, token, expected_hash = jobs.approve(self.con, job['id'], job['actionHash'])
        with self.con:
            jobs.run(self.con, job['id'], token, expected_hash)

    def test_same_millisecond_out_of_order_approvals(self):
        earlier = self.job('first')
        later = self.job('second')
        with closing(connection(self.path, NoReturning)) as legacy:
            self.release(later)
            self.assertEqual(worker.claim(legacy, now=STAMP), later['id'])
            self.release(earlier)
            self.assertEqual(worker.claim(legacy, now=STAMP), earlier['id'])
            self.assertIsNone(worker.claim(legacy, now=STAMP))

    def test_two_processes_claim_one_approved_job(self):
        ctx = multiprocessing.get_context('spawn')
        for factory in (sqlite3.Connection, NoReturning):
            with self.subTest(factory=factory.__name__):
                job = self.job(factory.__name__)
                self.assertIsNone(worker.claim(self.con))
                self.release(job)
                barrier = ctx.Barrier(2)
                output = ctx.Queue()
                workers = [ctx.Process(target=claim_together, args=(self.path, factory, barrier, output))
                           for _ in range(2)]
                try:
                    for process in workers:
                        process.start()
                    for process in workers:
                        process.join(timeout=20)
                        self.assertEqual(process.exitcode, 0)
                    self.assertCountEqual([output.get(timeout=2) for _ in workers], [job['id'], None])
                finally:
                    for process in workers:
                        if process.is_alive():
                            process.terminate()
                            process.join(5)
                    output.close()
                    output.join_thread()
                self.assertIsNone(worker.claim(self.con))


if __name__ == '__main__':
    unittest.main(verbosity=2)
