import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from mac_live_publisher import collect,make_event,merge

class MacLiveTests(unittest.TestCase):
    def test_no_raw_output_or_secrets(self):
        x={"job_id":"MAC-TEST","kind":"unit_economics","team_id":"REVENUE","status":"completed","finished_at_utc":"2026-12-04T13:00:00Z","output":{"secret":"private"}}
        e=make_event(x)
        self.assertEqual(e["title"],"상품 예상 수익 계산")
        self.assertNotIn("private",json.dumps(e))
        self.assertIsNone(make_event(dict(x,job_id="../secret")))
    def test_local_start_not_completed(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"live-starts").mkdir();(root/"results").mkdir()
            row={"job_id":"MAC-TEST","kind":"ga4_demo","team_id":"BUSINESS","started_at_utc":"2026-12-04T13:00:00Z"}
            (root/"live-starts"/"MAC-TEST.json").write_text(json.dumps(row))
            now=dt.datetime.fromisoformat("2026-12-04T13:00:30+00:00")
            self.assertEqual(collect(root,now)[0]["kind"],"started")
            self.assertEqual(collect(root,now+dt.timedelta(minutes=3)),[])
            row.update(status="completed",finished_at_utc="2026-12-04T13:00:20Z")
            (root/"results"/"RESULT_MAC-TEST.json").write_text(json.dumps(row))
            self.assertEqual([e["kind"] for e in collect(root,now)],["completed"])
    def test_merge_preserves_existing_evidence(self):
        e={"id":"MAC-TEST","time":"2026-12-04T13:00:00Z","summary":"verified"}
        self.assertEqual(merge({"version":1,"events":[e]},[dict(e,summary="local only")])["events"],[e])
