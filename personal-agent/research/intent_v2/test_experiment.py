import unittest,json
from pathlib import Path
import joblib, torch
from experiment import build, scores, MLP, ROOT, LABELS, norm, PATTERNS
class TestExperiment(unittest.TestCase):
 def test_sizes(self): self.assertEqual([len(v) for v in build().values()],[384,64,96])
 def test_ids(self):
  ids=[r['id'] for rows in build().values() for r in rows]; self.assertEqual(len(ids),len(set(ids)))
 def test_families(self):
  fs=[{r['family'] for r in rows} for rows in build().values()]; self.assertTrue(all(not a&b for i,a in enumerate(fs) for b in fs[i+1:]))
 def test_balance(self):
  for rows in build().values(): self.assertEqual([sum(r['intent']==i for r in rows) for i in range(4)],[len(rows)//4]*4)
 def test_perfect(self):
  rows=build()['test']; self.assertEqual(scores(rows,[r['intent'] for r in rows])['macro_f1'],1)
 def test_artifact_reload(self):
  for name in ['char','hybrid']:
   m=joblib.load(ROOT/f'{name}.joblib'); self.assertEqual(m.predict_proba(['일정을 취소해줘']).shape,(1,4))
  m=MLP(); m.load_state_dict(torch.load(ROOT/'mlp.pt',weights_only=True)); self.assertEqual(m(torch.zeros(1,2048)).shape,(1,4))
 def test_report_matches_predictions(self):
  report=json.loads((ROOT/'report.json').read_text()); rows=build()['test']
  for name in ['char','hybrid','mlp']:
   p=[json.loads(x) for x in (ROOT/f'{name}-test-predictions.jsonl').read_text().splitlines()]; self.assertEqual([r['id'] for r in rows],[r['id'] for r in p]); self.assertEqual(scores(rows,[r['prediction'] for r in p]),report['models'][name]['test'])
if __name__=='__main__': unittest.main()
