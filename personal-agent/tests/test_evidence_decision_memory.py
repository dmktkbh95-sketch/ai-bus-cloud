"""Exercise decision memory using only synthetic FactStore files."""
import hashlib
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from canonical_fact_store import FactStore
from evidence_decision_memory import decision_snapshot


class EvidenceDecisionMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'facts.db'
        self.store = FactStore(self.db)
        self.store.put_verified('fixture-owner', 'route', 'A', 'fixture:source-1', 'r1', 0)
        self.store.put_verified('other-owner', 'private', 'never disclose', 'fixture:private', 'x1', 0)
        self.decision = {'owner': 'fixture-owner', 'decision_id': 'fixture-d1',
                         'rationale': 'Option A was selected from the source.',
                         'decision_source': 'fixture:decision-1',
                         'references': {'route': 1}, 'result': None}

    def query(self, **changes):
        return decision_snapshot(self.db, owner='fixture-owner', decision={**self.decision, **changes})

    def test_current_reference_and_unknown_result(self):
        before = hashlib.sha256(self.db.read_bytes()).hexdigest()
        result = self.query()
        self.assertEqual(result['rationale'], self.decision['rationale'])
        self.assertEqual(result['decision_source'], 'fixture:decision-1')
        self.assertIsNone(result['result'])
        self.assertEqual(result['result_status'], 'unknown')
        self.assertEqual(result['references']['route']['status'], 'current')
        self.assertTrue(result['all_references_current'])
        self.assertFalse(result['independent_source_verification'])
        self.assertFalse(result['execution_authorized'])
        self.assertEqual(before, hashlib.sha256(self.db.read_bytes()).hexdigest())

    def test_correction_chain_keeps_old_reason_and_result(self):
        self.store.put_verified('fixture-owner', 'route', 'B', 'fixture:correction-2', 'r2', 1)
        self.store.put_verified('fixture-owner', 'route', 'C', 'fixture:correction-3', 'r3', 2)
        result = self.query(result={'summary': 'A was tried.', 'source': 'fixture:result-1'})
        ref = result['references']['route']
        self.assertEqual(ref['status'], 'corrected')
        self.assertEqual(ref['current_revision'], 3)
        self.assertEqual(ref['history'], [
            {'revision': 1, 'value': 'A', 'source': 'fixture:source-1'},
            {'revision': 2, 'value': 'B', 'source': 'fixture:correction-2'},
            {'revision': 3, 'value': 'C', 'source': 'fixture:correction-3'}])
        self.assertTrue(ref['history_complete'])
        self.assertFalse(result['all_references_current'])
        self.assertEqual(result['result_status'], 'recorded_not_verified')
        self.assertEqual(result['result']['source'], 'fixture:result-1')
        self.assertEqual(result['rationale'], self.decision['rationale'])

    def test_missing_and_cross_owner_never_leak_values(self):
        result = self.query(references={'private': 1, 'route': 2})
        self.assertEqual(result['references']['private']['status'], 'unavailable')
        self.assertEqual(result['references']['route']['status'], 'unavailable')
        self.assertFalse(result['all_references_current'])
        self.assertNotIn('never disclose', str(result))
        with self.assertRaises(ValueError):
            self.query(owner='other-owner')

    def test_history_bound_and_missing_db(self):
        for revision in range(2, 11):
            self.store.put_verified('fixture-owner', 'route', str(revision), 'fixture:update', str(revision), revision-1)
        ref = self.query()['references']['route']
        self.assertEqual(ref['status'], 'corrected')
        self.assertEqual(ref['current_revision'], 10)
        self.assertFalse(ref['history_complete'])
        self.assertEqual(len(ref['history']), 8)
        missing = self.db.with_name('missing.db')
        with self.assertRaises(ValueError):
            decision_snapshot(missing, owner='fixture-owner', decision=self.decision)
        self.assertFalse(missing.exists())

    def test_corrupt_revision_is_not_evidence(self):
        self.store.put_verified('fixture-owner', 'route', 'B', 'fixture:correction-2', 'r2', 1)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE fact_revisions SET value='1e999' WHERE owner='fixture-owner' AND revision=2")
        self.assertEqual(self.query()['references']['route']['status'], 'unavailable')
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE fact_revisions SET revision=3 WHERE owner='fixture-owner' AND revision=2")
        self.assertEqual(self.query()['references']['route']['history'], [])

    def test_invalid_inputs_and_oversized_stored_revision(self):
        cases = [{'result': {'summary': 'missing source'}}, {'references': {'route': True}},
                 {'references': {}}, {'rationale': 'x'*2001}, {'decision_source': ' '},
                 {'references': {str(i): 1 for i in range(17)}}]
        for changes in cases:
            with self.subTest(changes=list(changes)), self.assertRaises(ValueError):
                self.query(**changes)
        self.store.put_verified('fixture-owner', 'huge', 'x'*4100, 'fixture:huge', 'huge1', 0)
        ref = self.query(references={'huge': 1})['references']['huge']
        self.assertEqual(ref['status'], 'unavailable')
        self.assertEqual(ref['history'], [])


if __name__ == '__main__':
    unittest.main()
