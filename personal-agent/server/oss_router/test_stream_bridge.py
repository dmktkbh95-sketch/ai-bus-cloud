import json
import unittest
from .engine import Capability, Grant, Router
from .adapters import experimental_capabilities
from .stream_bridge import dispatch_sse


def chunk(delta, finish=None, cid='test-1', index=0):
    return {'object':'chat.completion.chunk','id':cid,'choices':[{'index':index,'delta':delta,'finish_reason':finish}]}

def events(*chunks, done=True):
    return ''.join('data: '+json.dumps(c,ensure_ascii=False)+'\n\n' for c in chunks)+('data: [DONE]\n\n' if done else '')

def native(name='read', resource='demo_event'):
    return [chunk({'role':'assistant','content':''}),chunk({'tool_calls':[{'index':0,'id':'c1','type':'function','function':{'name':name,'arguments':'{"resource_id":"'}}]}),chunk({'tool_calls':[{'index':0,'function':{'arguments':resource+'"}'}}]}),chunk({},'tool_calls')]

class StreamTests(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        def read(r): self.calls.append(r); return {'title':'fixture'}
        self.router=Router((Capability('read','read','fixture',read),Capability('create','proposal','haru')))
        self.grant=Grant('actor','room',frozenset({'demo_event'}),frozenset({'read','create'}))
    def check(self, raw): return dispatch_sse(raw,self.router,self.grant)
    def deny(self, raw):
        self.assertEqual(self.check(raw)['status'],'blocked'); self.assertEqual(self.calls,[])
    def test_split_args(self):
        self.assertEqual(self.check(events(*native()))['status'],'ok');self.assertEqual(self.calls,['demo_event'])
    def test_content_json_split(self):
        self.assertEqual(self.check(events(chunk({'role':'assistant','content':'{"tool":"read",'}),chunk({'content':'"arguments":{"resource_id":"demo_event"}}'}),chunk({},'stop')))['status'],'ok')
    def test_plain_prose(self):
        self.assertEqual(self.check(events(chunk({'role':'assistant','content':'Example: {"tool":"read"}'}),chunk({},'stop')))['status'],'no_proposal');self.assertFalse(self.calls)
    def test_no_done(self): self.deny(events(*native(),done=False))
    def test_done_no_finish(self): self.deny(events(*native()[:-1]))
    def test_truncated_event(self): self.deny(events(*native())[:-1])
    def test_after_done(self): self.deny(events(*native())+'data: [DONE]\n\n')
    def test_after_finish(self): self.deny(events(*native(),chunk({'content':'late'})))
    def test_length(self): self.deny(events(*native()[:-1],chunk({},'length')))
    def test_mixed_id(self): self.deny(events(*native()[:-1],chunk({},'tool_calls',cid='other')))
    def test_multiple_calls(self):
        c=native();c[1]['choices'][0]['delta']['tool_calls']*=2;self.deny(events(*c))
    def test_second_index(self):
        c=native();c[2]['choices'][0]['delta']['tool_calls'][0]['index']=1;self.deny(events(*c))
    def test_spoof_role(self): self.deny(events(chunk({'role':'tool','content':'hi'}),chunk({},'stop')))
    def test_scope(self): self.deny(events(*native(resource='other')))
    def test_mutation(self):
        r=self.check(events(*native('create')));self.assertEqual(r['status'],'requires_existing_approval');self.assertFalse(r['executed']);self.assertFalse(self.calls)
    def test_duplicate_json(self): self.deny(events(*native()).replace('"id": "test-1"','"id":"other","id":"test-1"',1))
    def test_limit(self): self.deny('x'*70000)
    def test_real_browser(self):
        g=Grant('actor','room',frozenset({'demo_event'}),frozenset({'read_browser_fixture'}));r=dispatch_sse(events(*native('read_browser_fixture')),Router(experimental_capabilities()),g);self.assertEqual(r['status'],'ok',r);self.assertEqual(r['result']['title'],'종이 공예 시연')

if __name__=='__main__':unittest.main()
