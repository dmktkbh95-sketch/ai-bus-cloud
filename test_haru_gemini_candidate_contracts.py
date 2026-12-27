import copy
import json
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "personal-agent" / "server"))
from gemini_candidate_contracts import validate_contracts, simulate_provider_contract

class GeminiCandidateContractsTests(unittest.TestCase):
    def setUp(self):
        base = ROOT / "personal-agent" / "backlog"
        self.catalog = json.loads((base / "HARU_FUNCTIONAL_PACKAGES_78.json").read_text())
        self.manifest = json.loads((base / "GEMINI_BATCH04_05_CONTRACTS.json").read_text())

    def test_exact_canonical_coverage(self):
        self.assertEqual(validate_contracts(self.catalog, self.manifest["batch04"])["items"], 171)
        self.assertEqual(validate_contracts(self.catalog, self.manifest["batch05"])["items"], 45)
        rows = self.manifest["batch04"] + self.manifest["batch05"]
        self.assertEqual(validate_contracts(self.catalog, rows), {"packages": 46, "items": 216, "implementation_verified": False})

    def test_duplicate_package_rejected(self):
        rows = self.manifest["batch04"]
        with self.assertRaises(ValueError):
            validate_contracts(self.catalog, rows + [rows[0]])

    def test_tampered_item_or_claim_rejected(self):
        for change in ({"item_ids": ["unknown"]}, {"implementation_verified": True},
                       {"independent_review_confirmed": True}):
            row = dict(self.manifest["batch04"][0], **change)
            with self.assertRaises(ValueError):
                validate_contracts(self.catalog, [row])

    def test_offline_simulation_is_never_authority(self):
        r = simulate_provider_contract(self.manifest["batch05"][0], estimated_cost_krw=0,
                                       remaining_quota=1, latency_ms=100)
        self.assertEqual(r["state"], "offline_fixture_eligible")
        self.assertIs(r["runtime_authorized"], False)

    def test_invalid_simulation_inputs_fail_closed(self):
        for change in ({"estimated_cost_krw": -1}, {"estimated_cost_krw": float("nan")},
                       {"remaining_quota": True}, {"remaining_quota": 0},
                       {"latency_ms": -1}, {"latency_ms": 20000}, {"offline_mode": False}):
            kw = dict({"estimated_cost_krw": 0, "remaining_quota": 1, "latency_ms": 100}, **change)
            self.assertEqual(simulate_provider_contract(self.manifest["batch05"][0], **kw)["state"], "blocked")

if __name__ == "__main__":
    unittest.main()
