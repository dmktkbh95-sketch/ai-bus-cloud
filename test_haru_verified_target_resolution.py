import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from verified_target_resolution import resolve_target


class TargetResolutionTests(unittest.TestCase):
    def candidate(self, **changes):
        return dict({"scope": "fixture-a", "target_type": "person",
                     "target_id": "id-1", "display_label": "Synthetic Target",
                     "source_id": "fixture-source"}, **changes)

    def resolve(self, query, rows, verifier=None):
        return resolve_target(query, rows, scope="fixture-a", target_type="person",
                              verify_source=verifier or (lambda r: r["source_id"] == "fixture-source"))

    def test_exact_normalized_match(self):
        self.assertEqual(self.resolve(" synthetic   TARGET ", [self.candidate()]),
                         {"state": "resolved", "target_id": "id-1"})

    def test_blank_and_partial(self):
        self.assertEqual(self.resolve("", [self.candidate()])["state"], "invalid_query")
        self.assertEqual(self.resolve("Synthetic", [self.candidate()])["state"], "not_found")

    def test_cross_scope_and_type(self):
        rows = [self.candidate(scope="fixture-b"), self.candidate(target_type="group")]
        self.assertEqual(self.resolve("Synthetic Target", rows)["state"], "not_found")

    def test_ambiguous_matches(self):
        rows = [self.candidate(), self.candidate(target_id="id-2")]
        self.assertEqual(self.resolve("Synthetic Target", rows)["state"], "ambiguous")

    def test_unverified_match_cannot_be_ignored(self):
        rows = [self.candidate(), self.candidate(target_id="id-2", source_id="unknown")]
        self.assertEqual(self.resolve("Synthetic Target", rows)["state"], "unknown")

    def test_self_declared_verification_is_not_authority(self):
        row = self.candidate(source_id="unknown", verified=True)
        self.assertEqual(self.resolve("id-1", [row])["state"], "unknown")

    def test_verifier_exception(self):
        def fail(_row):
            raise RuntimeError("fixture")
        self.assertEqual(self.resolve("id-1", [self.candidate()], fail)["state"], "unknown")

    def test_duplicate_same_identity(self):
        row = self.candidate()
        self.assertEqual(self.resolve("id-1", [row, dict(row)])["state"], "resolved")

    def test_label_lookup_checks_the_entire_identity(self):
        for other, state in [
            (self.candidate(display_label="Different"), "ambiguous"),
            (self.candidate(target_id="ID-1", display_label="Different"), "ambiguous"),
            (self.candidate(display_label="Different", source_id="unknown"), "unknown"),
            (self.candidate(display_label=" "), "unknown"),
        ]:
            for rows in ([other, self.candidate()], [self.candidate(), other]):
                with self.subTest(other=other, rows=rows):
                    self.assertEqual(self.resolve("Synthetic Target", iter(rows)),
                                     {"state": state, "target_id": None})

    def test_unrelated_sources_are_not_verified(self):
        seen = []
        rows = [self.candidate(scope="fixture-b"), self.candidate(target_type="group"),
                self.candidate(target_id="other", display_label="Other"), self.candidate()]
        result = self.resolve("Synthetic Target", iter(rows), lambda r: seen.append(r) is None)
        self.assertEqual(seen, [rows[-1]])
        self.assertEqual(result["target_id"], "id-1")

    def test_conflicting_id_records(self):
        rows = [self.candidate(), self.candidate(display_label="Different Label")]
        self.assertEqual(self.resolve("id-1", rows)["state"], "ambiguous")


if __name__ == "__main__":
    unittest.main()
