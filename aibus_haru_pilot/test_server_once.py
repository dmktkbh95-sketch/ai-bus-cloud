import json,tempfile,unittest
from pathlib import Path
from . import pilot,server_once
ENV={'AIBUS_SERVER_ENABLE':'1','AIBUS_PAID_MODE':'off'}
class ServerOnceTests(unittest.TestCase):
 def setUp(self):
    t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.p=Path(t.name)
 def fixture(self,*args): return pilot.FixtureModels()
 def never(self,*args): self.fail('model preflight unexpectedly invoked')
 def test_disabled_default(self):
    self.assertEqual(server_once.run(self.p,{},self.never)['reason'],'server_operator_enable_required')
 def test_paid_never_dispatches(self):
    self.assertEqual(server_once.run(self.p,{**ENV,'AIBUS_PAID_MODE':'on'},self.never)['externalPaidCalls'],0)
    self.assertEqual(pilot.Store(self.p/'job.sqlite').state()[0],'new')
 def test_completed_repeat_no_provider(self):
    first=server_once.run(self.p,ENV,self.fixture)
    self.assertEqual(first['status'],'ready_for_human_review')
    self.assertEqual(server_once.run(self.p,ENV,self.never),first)
    self.assertEqual(json.loads((self.p/'result.json').read_text()),first)
 def test_receipt_recovery(self):
    first=server_once.run(self.p,ENV,self.fixture);(self.p/'result.json').unlink()
    self.assertEqual(server_once.run(self.p,ENV,self.never),first)
    self.assertEqual(json.loads((self.p/'result.json').read_text()),first)
 def test_incomplete_record_not_replayed(self):
    self.assertTrue(pilot.Store(self.p/'job.sqlite').claim())
    self.assertEqual(server_once.run(self.p,ENV,self.never)['reason'],'previous_claim_incomplete_manual_review')
 def test_state_dir_must_be_existing(self):
    with self.assertRaises(pilot.Blocked): server_once.run('scratch',ENV,self.never)
