import json,pathlib,subprocess,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).parent/"personal-agent/server"))
from offline_queue_snapshot import summarize,MAX_BYTES

def raw(**changes):
    row=dict(probe_status="mailbox_counts",pending=4,running=1,last_started_at=123,last_completed_at=None,time_status="mailbox_submission_only")
    row.update(changes);return json.dumps(row).encode()

class QueueSnapshotTests(unittest.TestCase):
    def test_submission_not_execution(self):
        out=summarize(raw())
        self.assertEqual(out["last_submission_epoch"],123)
        self.assertIsNone(out["last_completion_epoch"])
        self.assertFalse(out["live_queue_verified"])
        self.assertFalse(out["execution_authorized"])
    def test_empty_vs_unavailable(self):
        self.assertEqual(summarize(raw(pending=0,running=0))["mailbox_state"],"mailbox_empty")
        out=summarize(raw(probe_status="unavailable",pending=None,running=None,last_started_at=None,time_status="not_checked"))
        self.assertEqual(out["mailbox_state"],"unknown")
        self.assertIsNone(out["pending"])
    def test_invalid_counts_and_time(self):
        for data in (raw(pending=True),raw(running=-1),raw(last_completed_at=123),raw(time_status="not_checked"),
                     raw(probe_status="unavailable"),raw(pending=None),raw(extra="sensitive"),raw(running=2**64)):
            with self.assertRaises(ValueError):summarize(data)
    def test_strict_json(self):
        for data in (b'{}',b'\xff',b'x'*(MAX_BYTES+1),b'{"pending":0,"pending":1}',b'NaN'):
            with self.assertRaises(ValueError):summarize(data)
    def test_real_cli(self):
        p=pathlib.Path(__file__).parent/"personal-agent/server/offline_queue_snapshot.py"
        out=subprocess.run([sys.executable,str(p)],input=raw(),capture_output=True,check=True)
        self.assertEqual(json.loads(out.stdout)["pending"],4)
        fail=subprocess.run([sys.executable,str(p)],input=raw(secret="do-not-print"),capture_output=True)
        self.assertEqual(fail.returncode,2);self.assertFalse(fail.stdout);self.assertNotIn(b"do-not-print",fail.stderr)
