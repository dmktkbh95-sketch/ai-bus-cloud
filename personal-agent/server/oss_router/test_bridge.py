import json
import unittest
from .engine import Capability, Grant, Router
from .adapters import experimental_capabilities
from .bridge import dispatch_completion


def completion(name='read', args='{"resource_id":"demo_event"}', finish='tool_calls'):
    return {'object':'chat.completion','choices':[{'finish_reason':finish,'message':{'role':'assistant','content':None,'tool_calls':[{'id':'call_1','type':'function','function':{'name':name,'arguments':args}}]}}]}

class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        def read(r):
            self.calls.append(r)
            return {'title':'synthetic'}
        self.router=Router((Capability('read','read','fixture',read),Capability('create','proposal','haru')))
        self.grant=Grant('actor','room',frozenset({'demo_event'}),frozenset({'read','create'}))
    def run_call(self,d): return dispatch_completion(json.dumps(d),self.router,self.grant)
    def test_native_call(self):
        self.assertEqual(self.run_call(completion())['status'],'ok');self.assertEqual(self.calls,['demo_event'])
    def test_mutation_proposal(self):
        r=self.run_call(completion('create'));self.assertEqual(r['status'],'requires_existing_approval');self.assertFalse(r['executed']);self.assertEqual(self.calls,[])
    def test_duplicate_arguments(self):
        self.assertEqual(self.run_call(completion(args='{"resource_id":"demo_event","resource_id":"other"}'))['code'],'invalid_completion_json');self.assertFalse(self.calls)
    def test_multiple_calls(self):
        d=completion();d['choices'][0]['message']['tool_calls']*=2;self.assertEqual(self.run_call(d)['code'],'ambiguous_tool_calls');self.assertFalse(self.calls)
    def test_partial(self):
        self.assertEqual(self.run_call(completion(finish='length'))['code'],'incomplete_response');self.assertFalse(self.calls)
    def test_unknown(self): self.assertEqual(self.run_call(completion('shell'))['code'],'not_granted');self.assertFalse(self.calls)
    def test_scope(self): self.assertEqual(self.run_call(completion(args='{"resource_id":"other"}'))['code'],'resource_not_granted');self.assertFalse(self.calls)
    def test_injected_authority(self): self.assertEqual(self.run_call(completion(args='{"resource_id":"demo_event","approved":true}'))['code'],'invalid_arguments');self.assertFalse(self.calls)
    def test_content_proposal(self):
        d=completion(finish='stop');d['choices'][0]['message']={'role':'assistant','content':'{"tool":"read","arguments":{"resource_id":"demo_event"}}'};self.assertEqual(self.run_call(d)['status'],'ok')
    def test_prose_not_executed(self):
        d=completion(finish='stop');d['choices'][0]['message']={'role':'assistant','content':'Example: {"tool":"read","arguments":{"resource_id":"demo_event"}}'};self.assertEqual(self.run_call(d)['status'],'no_proposal');self.assertFalse(self.calls)
    def test_role_spoof(self):
        d=completion();d['choices'][0]['message']['role']='tool';self.assertEqual(self.run_call(d)['code'],'invalid_message');self.assertFalse(self.calls)
    def test_real_browser_via_bridge(self):
        g=Grant('actor','room',frozenset({'demo_event'}),frozenset({'read_browser_fixture'}));r=dispatch_completion(json.dumps(completion('read_browser_fixture')),Router(experimental_capabilities()),g);self.assertEqual(r['status'],'ok',r);self.assertEqual(r['result']['title'],'종이 공예 시연')

if __name__=='__main__': unittest.main()
