import json
import unittest
from .engine import Capability, Grant, Router
from .adapters import experimental_capabilities


def request(tool, resource='demo_event'):
    return json.dumps({'tool':tool,'arguments':{'resource_id':resource}})


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        def reader(r):
            self.calls.append(r)
            return {'title':'fixture'}
        self.grant = Grant('test-user','test-room',frozenset({'demo_event'}),frozenset({'read','mutate'}))
        self.router = Router((Capability('read','read','test',reader),Capability('mutate','proposal','haru')))
    def test_read(self):
        r=self.router.route(request('read'), self.grant)
        self.assertEqual(r['status'],'ok'); self.assertEqual(self.calls,['demo_event']); self.assertEqual(r['trust'],'untrusted_adapter_data')
    def test_proposal_no_execution(self):
        r=self.router.route(request('mutate'),self.grant)
        self.assertEqual(r['status'],'requires_existing_approval'); self.assertFalse(r['executed']); self.assertEqual(self.calls,[])
        self.assertNotIn('approvalToken',r)
    def test_unknown(self):
        self.assertEqual(self.router.route(request('shell'),self.grant)['code'],'not_granted')
    def test_resource_scope(self):
        self.assertEqual(self.router.route(request('read','other'),self.grant)['code'],'resource_not_granted'); self.assertFalse(self.calls)
    def test_no_grant(self):
        self.assertEqual(self.router.route(request('read'),None)['code'],'missing_trusted_context')
    def test_capability_scope(self):
        g=Grant('u','c',frozenset({'demo_event'}),frozenset())
        self.assertEqual(self.router.catalog(g),[]); self.assertEqual(self.router.route(request('read'),g)['code'],'not_granted')
    def test_duplicate_json(self):
        self.assertEqual(self.router.route('{"tool":"read","tool":"mutate","arguments":{}}',self.grant)['code'],'invalid_json')
    def test_injected_authority(self):
        p=json.loads(request('read'));p['approved']=True
        self.assertEqual(self.router.route(json.dumps(p),self.grant)['code'],'invalid_proposal')
    def test_injected_argument(self):
        p=json.loads(request('read'));p['arguments']['url']='https://example.com'
        self.assertEqual(self.router.route(json.dumps(p),self.grant)['code'],'invalid_arguments')
    def test_nonfinite(self):
        self.assertEqual(self.router.route('{"tool":"read","arguments":{"resource_id":NaN}}',self.grant)['code'],'invalid_json')
    def test_oversize(self):
        self.assertEqual(self.router.route(' '*9000,self.grant)['code'],'invalid_size')
    def test_error_redaction(self):
        def broken(_): raise RuntimeError('secret-example')
        r=Router((Capability('read','read','test',broken),)).route(request('read'),self.grant)
        self.assertEqual(r['code'],'adapter_error');self.assertNotIn('secret-example',str(r))
    def test_reject_mutating_handler(self):
        with self.assertRaises(ValueError): Router((Capability('mutate','proposal','test',lambda x: x),))
    def test_bad_adapter_result(self):
        r=Router((Capability('read','read','test',lambda _: {'v':float('nan')}),)).route(request('read'),self.grant)
        self.assertEqual(r['status'],'failed')
    def test_actual_browser(self):
        g=Grant('u','c',frozenset({'demo_event'}),frozenset({'read_browser_fixture'}))
        r=Router(experimental_capabilities()).route(request('read_browser_fixture'),g)
        self.assertEqual(r['status'],'ok',r);self.assertEqual(r['result']['title'],'종이 공예 시연');self.assertEqual(r['result']['startsAt'],'2030-01-02T15:00:00+09:00')
    def test_actual_speech(self):
        g=Grant('u','c',frozenset({'demo_event'}),frozenset({'speak_fixture'}))
        r=Router(experimental_capabilities()).route(request('speak_fixture'),g)
        self.assertEqual(r['status'],'ok',r);self.assertGreater(r['result']['frames'],0)

if __name__=='__main__':unittest.main()
