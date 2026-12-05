import tempfile, unittest, os, json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
if __package__:
    from .pilot import Blocked, FixtureModels, LocalModels, Store, TASK, allowed_builder, run, validate_task
else:
    from pilot import Blocked, FixtureModels, LocalModels, Store, TASK, allowed_builder, run, validate_task

class Contract(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.store=Store(Path(t.name)/'ledger.sqlite')
    def test_full_fixture_handoff(self):
        r=run(self.store,FixtureModels())
        self.assertEqual((r['status'],r['checks'],r['mode']),('ready_for_human_review',5,'fixture_no_models'))
        self.assertIsNone(r['demo']['absent']['evidence'])
    def test_refuses_paid_before_claim(self):
        with self.assertRaisesRegex(Blocked,'ledger'):
            run(self.store,FixtureModels(),paid_requested=True)
        self.assertEqual(self.store.state()[0],'new')
    def test_duplicate_job_never_calls_second_model(self):
        run(self.store,FixtureModels())
        self.assertEqual(run(self.store,None)['status'],'already_recorded')
    def test_concurrent_single_claim(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            r=list(pool.map(lambda _:self.store.claim(),range(8)))
        self.assertEqual(sum(r),1)
    def test_failed_case_retries_at_most_once(self):
        class Reject(FixtureModels):
            def __call__(self,role,prompt,schema):
                return {'verdict':'revise'} if role=='reviewer' else super().__call__(role,prompt,schema)
        r=run(self.store,Reject())
        self.assertEqual((r['status'],len(r['attempts'])),('blocked',2))
    def test_transport_error_no_retry(self):
        class Error(FixtureModels):
            def __call__(self,*a): raise OSError()
        r=run(self.store,Error())
        self.assertEqual(len(r['attempts']),1)
        self.assertEqual(r['status'],'blocked')
    def test_model_extra_fields_never_run(self):
        self.assertFalse(allowed_builder({'foundLabel':'확인한 일정','unknownLabel':'확인할 수 없어요','command':'run'}))
    def test_changed_job_manifest_rejected(self):
        path=Path(self.store.db).with_suffix('.json')
        path.write_text(json.dumps({**TASK,'scope':'other'}))
        with self.assertRaisesRegex(Blocked,'scope'): validate_task(path)
    def test_live_adapter_no_cloud_without_daemon_verification(self):
        with patch.dict(os.environ,{'AIBUS_LOCAL_DAEMON_VERIFIED':'0'}):
            with self.assertRaisesRegex(Blocked,'daemon'):
                LocalModels('qwen2.5:0.5b','gemma3:1b')
    def test_same_weights_rejected_even_with_different_names(self):
        with patch.dict(os.environ,{'AIBUS_LOCAL_DAEMON_VERIFIED':'1'}),patch.object(LocalModels,'request',return_value={'models':[{'name':'a','digest':'same','size':1},{'name':'b','digest':'same','size':2}]}):
            with self.assertRaisesRegex(Blocked,'same_weights'):
                LocalModels('a','b')
    def test_local_transport_handoff_shape(self):
        tags={'models':[{'name':'a','digest':'aa','size':125},{'name':'b','digest':'bb','size':321}]}
        with patch.dict(os.environ,{'AIBUS_LOCAL_DAEMON_VERIFIED':'1'}),patch.object(LocalModels,'request',side_effect=[tags,tags,{'model':'a','done':True,'response':'{"foundLabel":"확인한 일정","unknownLabel":"확인할 수 없어요"}'},tags,{'model':'b','done':True,'response':'{"verdict":"pass"}'}]) as mt:
            result=run(self.store,LocalModels('a','b'))
        self.assertEqual(result['status'],'ready_for_human_review')
        self.assertEqual([c.args[2]['model'] for c in mt.call_args_list if c.args[0]=='POST'],['a','b'])
        self.assertTrue(all('execute' not in c.args[2].get('format',{}).get('properties',{}) for c in mt.call_args_list if c.args[0]=='POST'))
    def test_in_progress_claim_is_not_automatically_reset(self):
        self.assertTrue(self.store.claim())
        r=run(self.store,None)
        self.assertEqual(r['previous'],'running')
if __name__=='__main__': unittest.main(verbosity=2)
