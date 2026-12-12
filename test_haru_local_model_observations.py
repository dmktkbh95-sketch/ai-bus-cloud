"""Offline fixtures for local model timing and adaptive selection."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from haru_mac_development import MacScheduler
from budgeted_model_patch import ModelRoute
from local_model_observations import init_timings, record_timing, model_observations, choose_author


class LocalObservationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "model.db"
        self.scheduler = MacScheduler(self.db, ("primary", "alternate"), "reviewer",
                                      transport=lambda *args: '{"file.py":"pass"}')

    def seed(self, model, durations, state="returned", prefix="haru-code:"):
        with sqlite3.connect(self.db) as db:
            for n, duration in enumerate(durations):
                ident = prefix + model + "-" + state + "-" + str(n)
                db.execute("INSERT INTO model_calls VALUES(?,?,?,?,?)",
                           (ident, model, state, None, None))
        for n, duration in enumerate(durations):
            self.assertTrue(record_timing(self.db, prefix + model + "-" + state + "-" + str(n),
                                          model, elapsed_ms=duration, observed_at=100))

    def test_timing_is_persistent_and_duplicate_does_not_replace(self):
        self.seed("primary", [100])
        init_timings(self.db)
        self.assertFalse(record_timing(self.db, "haru-code:primary-returned-0", "primary",
                                       elapsed_ms=999, observed_at=101))
        self.assertEqual(model_observations(self.db, ["primary"])["primary"]["median_return_ms"], 100)

    def test_no_unknown_or_unreserved_call_can_create_timing(self):
        self.assertFalse(record_timing(self.db, "missing", "primary",
                                       elapsed_ms=100, observed_at=100))
        self.scheduler.reserve_free("haru-code:new", ModelRoute("ollama","primary",0))
        self.assertFalse(record_timing(self.db, "haru-code:new", "primary",
                                       elapsed_ms=100, observed_at=100))

    def test_returned_vs_rejected_vs_review_metrics(self):
        self.seed("primary", [100, 200])
        self.seed("primary", [1], state="rejected")
        self.seed("primary", [999], prefix="haru-review:")
        row = model_observations(self.db, ["primary"])["primary"]
        self.assertEqual(row["observed_calls"], 3)
        self.assertEqual(row["rejected_outputs"], 1)
        self.assertEqual(row["median_return_ms"], 150)
        self.assertAlmostEqual(row["return_ratio"], 2/3)

    def test_bounded_recent_samples(self):
        self.seed("primary", list(range(1, 41)))
        row = model_observations(self.db, ["primary"])["primary"]
        self.assertEqual(row["observed_calls"], 32)
        self.assertEqual(row["median_return_ms"], 24)

    def test_adaptive_opt_in_and_retry_alternate_preserved(self):
        self.seed("primary", [1000]*3)
        self.seed("alternate", [200]*3)
        self.assertEqual(self.scheduler.select({"id":"fresh"}).model, "primary")
        self.scheduler.adaptive_authors = True
        self.assertEqual(self.scheduler.select({"id":"fresh"}).model, "alternate")
        self.scheduler.available_author_models = ("primary",)
        self.assertEqual(self.scheduler.select({"id":"fresh"}).model, "primary")
        self.scheduler.available_author_models = ("primary","alternate")
        self.scheduler.reserve_free("haru-code:retry", ModelRoute("ollama","alternate",0))
        self.assertEqual(self.scheduler.select({"id":"retry"}).model, "primary")

    def test_insufficient_and_low_quality_samples_do_not_route(self):
        self.seed("primary", [1000]*3)
        self.seed("alternate", [1]*2)
        rows = model_observations(self.db, ["primary","alternate"])
        self.assertEqual(choose_author(("primary","alternate"), rows), "primary")
        self.seed("alternate", [1]*3, state="rejected")
        rows = model_observations(self.db, ["primary","alternate"])
        self.assertEqual(choose_author(("primary","alternate"), rows), "primary")

    def test_real_scheduler_generation_records_timing(self):
        route = ModelRoute("ollama","primary",0)
        self.assertTrue(self.scheduler.reserve_free("haru-code:fixture", route))
        self.scheduler.generate("haru-code:fixture", route, {"id":"fixture"}, {"file.py":""})
        self.assertEqual(model_observations(self.db, ["primary"])["primary"]["returned_outputs"], 1)


if __name__ == "__main__":
    unittest.main()
