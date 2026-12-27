"""Actual loopback HTTP round-trip with synthetic actor identities only."""
import json
from pathlib import Path
import secrets
import tempfile
import threading
import time
import unittest
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))

class LiveBusTests(unittest.TestCase):
    def setUp(self):
        from live_event_bus import LiveEventBus,make_server
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name).resolve()/'events.sqlite';self.tokens={x:secrets.token_urlsafe(32) for x in ('dot','muse','gemini')}
        self.bus=LiveEventBus(self.path,self.tokens);self.server=make_server(self.bus,0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.shutdown)
    def shutdown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
    def request(self,actor,path,payload=None,token=None):
        headers={'Authorization':'Bearer '+(token or self.tokens[actor]),'Content-Type':'application/json'}
        req=Request('http://127.0.0.1:'+str(self.server.server_address[1])+path,headers=headers,data=None if payload is None else json.dumps(payload).encode())
        try:
            with urlopen(req,timeout=5) as r:return r.status,json.load(r)
        except HTTPError as e:
            with e:return e.code,json.load(e)
    def test_three_actor_delivery_cursor_idempotence_and_ack(self):
        ping={'id':'ping-1','to':'muse','kind':'ping','task':'synthetic','replyTo':None,'digest':None}
        code,first=self.request('dot','/events',ping);self.assertEqual(code,201);seq=first['event']['seq']
        self.assertEqual(first['event']['from'],'dot')
        self.assertEqual(self.request('dot','/events',ping)[1]['event'],first['event'])
        self.assertEqual(self.request('dot','/events',{**ping,'to':'gemini'})[0],409)
        self.assertEqual(self.request('gemini','/events?after=0&wait=0')[1]['events'],[])
        self.assertEqual(self.request('muse','/events?after=0&wait=0')[1]['events'],[first['event']])
        ack={'id':'ack-1','to':'dot','kind':'ack','task':'synthetic','replyTo':'ping-1','digest':None}
        self.assertEqual(self.request('gemini','/events',ack)[0],409)
        self.assertEqual(self.request('muse','/events',ack)[0],201)
        read=self.request('dot',f'/events?after={seq}&wait=0')[1];self.assertEqual(read['events'][0]['from'],'muse')
        self.assertEqual(read['events'][0]['replyTo'],'ping-1')
        p2={**ping,'id':'ping-2','to':'gemini'};self.assertEqual(self.request('dot','/events',p2)[0],201)
        ack2={**ack,'id':'ack-2','replyTo':'ping-2'};self.assertEqual(self.request('gemini','/events',ack2)[0],201)
        self.assertEqual(len(self.request('dot','/events?after=0&wait=0')[1]['events']),4)
    def test_real_long_poll_wakes_immediately_and_auth_fails_closed(self):
        results=[];t=threading.Thread(target=lambda:results.append(self.request('gemini','/events?after=0&wait=3')));t.start();time.sleep(.1)
        start=time.monotonic();self.request('dot','/events',{'id':'ping-3','to':'gemini','kind':'ping','task':'synthetic','replyTo':None,'digest':None})
        t.join(2);self.assertFalse(t.is_alive());self.assertLess(time.monotonic()-start,2)
        self.assertEqual(results[0][1]['events'][0]['id'],'ping-3')
        self.assertEqual(self.request('gemini','/events?after=0&wait=0',token='invalid')[0],401)
        self.assertEqual(self.request('gemini','/events',{'id':'bad','to':'muse','from':'dot','kind':'ping','task':'synthetic','replyTo':None,'digest':None})[0],400)
        self.assertEqual(self.request('dot','/events?after=-1&wait=0')[0],400)
    def test_cursor_page_and_evidence_binding(self):
        for i in range(52):
            self.assertEqual(self.request('dot','/events',{'id':f'p-{i}','to':'gemini','kind':'ping','task':'fixture','replyTo':None,'digest':None})[0],201)
        first=self.request('gemini','/events?after=0&wait=0')[1]
        self.assertEqual(len(first['events']),50);self.assertTrue(first['more'])
        second=self.request('gemini',f"/events?after={first['nextAfter']}&wait=0")[1]
        self.assertEqual(len(second['events']),2);self.assertFalse(second['more'])
        self.assertEqual(self.request('gemini','/events',{'id':'result','to':'dot','kind':'result','task':'fixture','replyTo':'p-0','digest':None})[0],400)
        self.assertEqual(self.request('gemini','/events',{'id':'result','to':'dot','kind':'result','task':'other','replyTo':'p-0','digest':'a'*64})[0],409)
        self.assertEqual(self.request('gemini','/events',{'id':'result','to':'dot','kind':'result','task':'fixture','replyTo':'p-0','digest':'a'*64})[0],201)
        self.assertEqual(self.request('dot','/events',{'id':'review-same','to':'gemini','kind':'review','task':'fixture','replyTo':'result','digest':'a'*64})[0],409)
        self.assertEqual(self.request('dot','/events',{'id':'review','to':'gemini','kind':'review','task':'fixture','replyTo':'result','digest':'b'*64})[0],201)
        self.assertFalse(self.request('dot','/events?after=0&wait=0')[1]['executionAuthorized'])
    def test_reject_origin_and_wrong_host(self):
        for header in ({'Origin':'https://fixture.invalid'},{'Host':'fixture.invalid'}):
            request=Request('http://127.0.0.1:'+str(self.server.server_address[1])+'/events?after=0&wait=0',headers={'Authorization':'Bearer '+self.tokens['dot'],**header})
            with self.assertRaises(HTTPError) as ctx:urlopen(request,timeout=4)
            self.assertEqual(ctx.exception.code,403);ctx.exception.close()

    def test_reopen_replays_only_visible_events_and_duplicate_tokens_rejected(self):
        from live_event_bus import LiveEventBus
        self.request('dot','/events',{'id':'ping-4','to':'muse','kind':'ping','task':'synthetic','replyTo':None,'digest':None})
        reopened=LiveEventBus(self.path,self.tokens)
        self.assertEqual(reopened.read('muse',0,0)['events'][0]['id'],'ping-4')
        self.assertEqual(reopened.read('gemini',0,0)['events'],[])
        with self.assertRaises(ValueError):LiveEventBus(self.path,{x:'a'*32 for x in ('dot','muse','gemini')})

if __name__=='__main__':unittest.main()
