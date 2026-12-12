import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import free_quota_reservation as quota


class FreeQuotaReservationTests(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.path = Path(area.name) / "quota.json"
        self.before = datetime(2026,12,11,14,59,59,tzinfo=timezone.utc)
        self.after = datetime(2026,12,11,15,0,tzinfo=timezone.utc)

    def seed(self, day, counts):
        self.path.write_text(json.dumps({"day": day, "counts": counts}))

    def reserve(self, when=None):
        return quota.reserve(self.path,"groq",1,now=when or self.after)

    def test_resets_at_korea_midnight_and_only_on_valid_past_state(self):
        self.seed("2026-12-11",{"groq":1})
        self.assertFalse(self.reserve(self.before))
        self.assertTrue(self.reserve())
        self.assertFalse(self.reserve())
        self.assertEqual(json.loads(self.path.read_text()),{"day":"2026-12-12","counts":{"groq":1}})

    def test_bad_or_missing_state_never_grants(self):
        self.assertFalse(self.reserve())
        for payload in ('invalid','{"day":"2026-12-12","counts":{"groq":1,"groq":0}}','{"day":"oops","counts":{}}',
                        '{"day":"2026-12-13","counts":{}}',
                        '{"day":"2026-12-11","counts":{"groq":true}}'):
            self.path.write_text(payload)
            self.assertFalse(self.reserve())
            self.assertEqual(self.path.read_text(),payload)

    def test_reaching_provider_capacity_preserves_existing_ledger(self):
        self.seed("2026-12-12", {f"p{i}": 1 for i in range(quota.MAX_PROVIDERS - 1)})
        self.assertTrue(self.reserve())
        before = self.path.read_bytes()

        self.assertFalse(quota.reserve(self.path, "extra", 2, now=self.after))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(quota.reserve(self.path, "p0", 2, now=self.after))
        self.assertFalse(quota.reserve(self.path, "p0", 2, now=self.after))

    def test_storage_error_never_grants(self):
        self.seed("2026-12-12",{})
        with patch.object(quota.os,"replace",side_effect=OSError):
            self.assertFalse(self.reserve())
        self.assertEqual(json.loads(self.path.read_text())["counts"],{})

    def test_symlink_ledger_is_rejected_without_writing_target(self):
        self.seed("2026-12-12", {})
        target = self.path.with_name("target.json")
        self.path.rename(target)
        before = target.read_bytes()
        self.path.symlink_to(target)
        self.assertFalse(self.reserve())
        self.assertEqual(target.read_bytes(), before)
        self.assertTrue(self.path.is_symlink())

    def test_concurrent_attempts_can_use_multiple_available_slots(self):
        self.seed("2026-12-12", {})
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(
                lambda _: quota.reserve(self.path, "groq", 4, now=self.after), range(4)
            ))
        self.assertEqual(sum(results), 4)
        self.assertEqual(json.loads(self.path.read_text())["counts"], {"groq": 4})

    def test_concurrent_attempts_admit_one_only(self):
        self.seed("2026-12-12",{})
        with ThreadPoolExecutor(max_workers=4) as pool:
            out=list(pool.map(lambda _:self.reserve(),range(8)))
        self.assertEqual(sum(out),1)

if __name__=="__main__":
    unittest.main()
