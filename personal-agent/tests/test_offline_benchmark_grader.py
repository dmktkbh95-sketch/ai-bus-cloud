import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from evidence_model_scorecard import rank_verified, suite_digest
from offline_benchmark_grader import freeze_fixtures, grade_runs

KEY = b'synthetic test key not for deployment!'
FIXTURES = {f'case-{i}': (f'question {i}'.encode(), str(i).encode()) for i in range(5)}

def runs(route='local-a'):
    return [{'route':route,'case_id':cid,'run_id':f'{route}-{cid}',
             'latency_ms':i+1,'output':expected}
            for i,(cid,(_,expected)) in enumerate(FIXTURES.items())]

class GraderTest(unittest.TestCase):
    def test_actual_bytes_not_self_reported_verdict(self):
        frozen = freeze_fixtures(FIXTURES)
        records = runs()
        records[0]['output'] = b'{"passed":true}'
        report = rank_verified(['local-a'], frozen,
             grade_runs(KEY, ['local-a'], frozen, FIXTURES, records), KEY)
        self.assertEqual(report['ranked'][0]['passed'], 4)
        self.assertEqual(report['ranked'][0]['cases'], 5)

    def test_changed_question_or_expected_rejected(self):
        frozen = freeze_fixtures(FIXTURES)
        for changed in [(b'changed', b'0'), (b'question 0', b'changed')]:
            fixtures = dict(FIXTURES, **{'case-0':changed})
            with self.assertRaises(ValueError):
                grade_runs(KEY, ['local-a'], frozen, fixtures, runs())

    def test_incomplete_routes_remain_excluded(self):
        frozen = freeze_fixtures(FIXTURES)
        observations = grade_runs(KEY, ['local-a','local-b'], frozen, FIXTURES,
                                  runs()+runs('local-b')[:-1])
        report = rank_verified(['local-a','local-b'], frozen, observations, KEY)
        self.assertEqual(report['excluded_incomplete'], ['local-b'])
        self.assertEqual(report['ranked'][0]['passed'], 5)

    def test_reused_run_identity_and_outside_roster_rejected(self):
        frozen = freeze_fixtures(FIXTURES)
        records = runs()
        records[1]['run_id'] = records[0]['run_id']
        for invalid in [records, runs('outside'), runs()+runs()]:
            with self.assertRaises(ValueError):
                grade_runs(KEY, ['local-a'], frozen, FIXTURES, invalid)

    def test_receipts_omit_raw_fixture_and_output(self):
        frozen = freeze_fixtures(FIXTURES)
        records = runs()
        records[0]['output'] = b'UNTRUSTED RAW TEXT'
        obs = grade_runs(KEY, ['local-a'], frozen, FIXTURES, records)
        self.assertNotIn('UNTRUSTED RAW TEXT', repr(obs))
        self.assertNotIn('question 0', repr(obs))
        self.assertEqual(obs[0]['suite_digest'], suite_digest(frozen))

    def test_bytes_and_bounds_strict(self):
        frozen = freeze_fixtures(FIXTURES)
        for invalid in [dict(output='0'), dict(output=b'x'*65537),
                        dict(latency_ms=True), dict(passed=True)]:
            records = runs()
            records[0].update(invalid)
            with self.assertRaises(ValueError):
                grade_runs(KEY, ['local-a'], frozen, FIXTURES, records)

if __name__ == '__main__':
    unittest.main()
