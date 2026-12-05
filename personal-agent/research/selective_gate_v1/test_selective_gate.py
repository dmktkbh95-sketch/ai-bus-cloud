import unittest
from selective_gate import evaluate, select, upper, measure

def rows(prefix,n,neg=0.1,pos=0.99):
    return [dict(id=f'{prefix}{i}',family=f'{prefix}f{i//2}',answerable=bool(i%2),p_answerable=pos if i%2 else neg) for i in range(n*2)]

class TestGate(unittest.TestCase):
    def test_zero_bound(self): self.assertAlmostEqual(upper(0,100,.05),1-.05**.01)
    def test_all_bad(self): self.assertEqual(upper(5,5,.05),1)
    def test_no_samples(self): self.assertEqual(upper(0,0,.05),1)
    def test_small_sample_fails(self): self.assertIsNone(select(rows('v',12))['threshold'])
    def test_many_clean_families(self): self.assertTrue(evaluate(rows('v',150),rows('t',150))['test_gate_pass'])
    def test_test_shift(self):
        a=evaluate(rows('v',150),rows('t',150,neg=1)); self.assertFalse(a['test_gate_pass']); self.assertEqual(a['test']['false_accepts'],150)
    def test_test_does_not_choose_threshold(self):
        self.assertEqual(evaluate(rows('v',150),rows('t',150))['policy'],evaluate(rows('v',150),rows('t',150,neg=1))['policy'])
    def test_family_overlap(self):
        a=rows('v',3); b=rows('t',3); b[0]['family']=a[0]['family']; self.assertRaises(ValueError,evaluate,a,b)
    def test_duplicate_id(self):
        a=rows('v',3); a[1]['id']=a[0]['id']; self.assertRaises(ValueError,select,a)
    def test_nan(self):
        a=rows('v',3); a[0]['p_answerable']=float('nan'); self.assertRaises(ValueError,select,a)
    def test_gold_type(self):
        a=rows('v',3); a[0]['answerable']=0; self.assertRaises(ValueError,select,a)
    def test_one_class(self): self.assertRaises(ValueError,select,[rows('v',1)[0]])
    def test_paraphrases_not_independent(self):
        a=rows('v',150); [r.update(family='one') for r in a]; self.assertIsNone(select(a)['threshold'])
    def test_any_negative_counts(self):
        a=rows('v',2); a[2]['family']=a[0]['family']; a[2]['p_answerable']=1; m=measure(a,.9,.05); self.assertEqual((m['negative_families'],m['failed_negative_families']),(1,1))
    def test_nonzero_exact(self): self.assertAlmostEqual(upper(1,10,.05),.3941633024,places=8)

if __name__=='__main__': unittest.main()
