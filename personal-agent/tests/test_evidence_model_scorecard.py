"""Offline synthetic evaluator receipts, no model dispatch or real credentials."""
import random
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))

KEY=b'fixture-key-not-real-credential-' + b'x'*32
OTHER=b'other-synthetic-key-' + b'x'*32
CASES={f'case-{i}': f'{100+i:064x}' for i in range(5)}
ROUTES=['model-a:version1','model-b:version1']

class ScorecardTests(unittest.TestCase):
    def rows(self, route, offset, passed=5, latency=100):
        from evidence_model_scorecard import suite_digest, sign_observation
        return [sign_observation(KEY,route,case,suite_digest(CASES),i<passed,latency,f'{offset+i:064x}')
                for i,case in enumerate(CASES)]
    def rank(self, rows, key=KEY, cases=CASES):
        from evidence_model_scorecard import rank_verified
        return rank_verified(ROUTES,cases,rows,key)
    def test_accuracy_before_speed_with_equal_denominators(self):
        result=self.rank(self.rows(ROUTES[0],1,4,1)+self.rows(ROUTES[1],20,5,500))
        self.assertEqual([row['route'] for row in result['ranked']],ROUTES[::-1])
        self.assertEqual([row['cases'] for row in result['ranked']],[5,5])
        self.assertEqual(result['excluded_incomplete'],[])
        self.assertTrue(result['advisory_only'])
    def test_incomplete_route_not_ranked_and_ties_use_speed(self):
        result=self.rank(self.rows(ROUTES[0],1)+self.rows(ROUTES[1],20)[:-1])
        self.assertEqual(result['excluded_incomplete'],[ROUTES[1]])
        result=self.rank(self.rows(ROUTES[0],1,5,100)+self.rows(ROUTES[1],20,5,10))
        self.assertEqual(result['ranked'][0]['route'],ROUTES[1])
    def test_forged_receipt_and_field_tampering_rejected(self):
        rows=self.rows(ROUTES[0],1)
        for field,value in (('passed',False),('latency_ms',0),('route',ROUTES[1]),
                            ('artifact_digest','b'*64),('receipt_mac','c'*64)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.rank([dict(rows[0],**{field:value})]+rows[1:])
        with self.assertRaises(ValueError):
            self.rank(rows,OTHER)
        with self.assertRaises(ValueError):
            self.rank([dict(rows[0],receipt_mac=None)]+rows[1:])
    def test_frozen_suite_and_duplicate_evidence(self):
        from evidence_model_scorecard import suite_digest, sign_observation
        self.assertEqual(suite_digest(CASES),suite_digest(dict(reversed(list(CASES.items())))))
        changed=dict(CASES); changed['case-0']='a'*64
        rows=self.rows(ROUTES[0],1)
        with self.assertRaises(ValueError): self.rank(rows,cases=changed)
        with self.assertRaises(ValueError): self.rank(rows+[rows[0]])
        replay=sign_observation(KEY,ROUTES[1],'case-0',suite_digest(CASES),True,50,rows[0]['artifact_digest'])
        with self.assertRaises(ValueError): self.rank(rows+[replay])
    def test_invalid_fields_fail_closed(self):
        from evidence_model_scorecard import suite_digest, sign_observation
        for passed,latency in [(1,25),(True,True),(True,-1),(True,3600001)]:
            with self.assertRaises(ValueError):
                sign_observation(KEY,ROUTES[0],'case-0',suite_digest(CASES),passed,latency,'a'*64)
        with self.assertRaises(ValueError): self.rank(self.rows(ROUTES[0],1),b'short')
        with self.assertRaises(ValueError): self.rank([],cases={'case-0':'a'*64})
        with self.assertRaises(ValueError): suite_digest({'bad id':'a'*64})
    def test_rank_and_tamper_invariants_200_generated_cases(self):
        rng=random.Random(20261226)
        for _ in range(200):
            a,b=rng.randrange(6),rng.randrange(6)
            x,y=rng.randrange(1,5000),rng.randrange(1,5000)
            rows=self.rows(ROUTES[0],1,a,x)+self.rows(ROUTES[1],20,b,y)
            rng.shuffle(rows)
            expected=sorted([(ROUTES[0],a,x),(ROUTES[1],b,y)],key=lambda v:(-v[1],v[2],v[0]))
            self.assertEqual([r['route'] for r in self.rank(rows)['ranked']],[v[0] for v in expected])
            rows[0]=dict(rows[0],passed=not rows[0]['passed'])
            with self.assertRaisesRegex(ValueError,'invalid_receipt_signature'):
                self.rank(rows)

    def test_no_evidence_is_not_success(self):
        result=self.rank([])
        self.assertEqual(result['ranked'],[])
        self.assertEqual(result['excluded_incomplete'],ROUTES)
        self.assertFalse(result.get('authorized',False))

if __name__=='__main__': unittest.main()
