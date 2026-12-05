"""Actual HTTP handler, temporary DB, fake model only. No external writes."""
import base64, json, os, sys, tempfile, threading, unittest, urllib.request, urllib.error
import hashlib
import io
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'server'))
TMP=tempfile.TemporaryDirectory(prefix='haru-unified-')
os.environ.update(HARU_DB=str(Path(TMP.name)/'test.db'), HARU_ATTACHMENTS_DIR=str(Path(TMP.name)/'attachments'), HARU_HMAC_KEY_PATH=str(Path(TMP.name)/'.hmac-key'), HARU_TOKEN='synthetic-token', HARU_V1_ATTACHMENTS='1', HARU_ALLOW_EXTERNAL='0', HARU_PROVIDER='ollama', OLLAMA_HOST='http://127.0.0.1:59999')
import app, providers, worker

class Unified(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.init_db(); cls.s=ThreadingHTTPServer(('127.0.0.1',0),app.Handler); cls.base='http://127.0.0.1:%s'%cls.s.server_port
        cls.thread=threading.Thread(target=cls.s.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.s.shutdown();cls.s.server_close();cls.thread.join();TMP.cleanup()
    def setUp(self):
        self.calls=[]
        def fake(built, **kwargs):
            self.calls.append((built,kwargs));return {'reply':'synthetic answer','provider':'ollama','model':'fixture','usage':{'input':4,'output':3}}
        self.p=patch.object(providers,'chat',fake);self.p.start();self.addCleanup(self.p.stop)
    def req(self,path,body=None,token='synthetic-token',room='doc-room'):
        h={'X-Haru-Token':token,'X-Haru-Conversation':room}
        if body is not None:h['Content-Type']='application/json'
        req=urllib.request.Request(self.base+path,data=None if body is None else json.dumps(body).encode(),headers=h)
        try:
            with urllib.request.urlopen(req,timeout=8) as r:return r.status,json.loads(r.read())
        except urllib.error.HTTPError as e:return e.code,json.loads(e.read())
    def upload(self,text='종이 공예 시연 2030-01-02',name='demo.txt'):
        status,r=self.req('/api/attachments',{'filename':name,'content_b64':base64.b64encode(text.encode()).decode()});self.assertEqual(status,201,r);return r['attachment']['id']
    def chat(self,ids,**kwargs):
        return self.req('/v1/chat/completions',{'model':'haru','messages':[{'role':'user','content':'문서를 요약해'}],'haru_attachments':ids,**kwargs})
    def count(self,table):
        with app.connect() as c:return c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]
    def test_document_route(self):
        aid=self.upload();n=self.count('jobs');status,r=self.chat([aid]);self.assertEqual(status,200,r)
        built,kw=self.calls[0];self.assertIn('종이 공예 시연',built['messages'][-1]['content']);self.assertNotIn('종이 공예 시연',built['system']);self.assertEqual(kw['provider'],'ollama');self.assertEqual(r['x_haru']['documentEvidence'][0]['id'],aid);self.assertEqual(self.count('jobs'),n)
        with app.connect() as c:
            rows=c.execute("SELECT content FROM messages WHERE conversation_id='doc-room' AND role='user'").fetchall();self.assertEqual(rows[-1][0],'문서를 요약해')

    def stream_document(self, attachment_id, room, records):
        body = {'model': 'haru', 'stream': True, 'haru_attachments': [attachment_id],
                'messages': [{'role': 'user', 'content': '문서를 요약해'}]}
        request = urllib.request.Request(
            self.base + '/v1/chat/completions', data=json.dumps(body).encode(),
            headers={'Content-Type': 'application/json', 'X-Haru-Token': 'synthetic-token',
                     'X-Haru-Conversation': room})
        ndjson = b''.join(json.dumps(record).encode() + b'\n' for record in records)
        with patch.object(providers, '_open_stream', return_value=io.BytesIO(ndjson)) as upstream:
            with urllib.request.urlopen(request, timeout=8) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get_content_type(), 'text/event-stream')
                self.assertEqual(response.headers['X-Haru-Conversation'], room)
                frames = response.read().decode().strip().split('\n\n')
        self.assertEqual(frames.pop(), 'data: [DONE]')
        self.assertTrue(all(frame.startswith('data: ') for frame in frames))
        upstream.assert_called_once()
        return [json.loads(frame[6:]) for frame in frames], upstream.call_args.args[1]

    def test_document_stream_completes_with_excerpt_evidence(self):
        source = '합성 첨부 문장' * 200
        aid = self.upload(source)
        room = 'stream-complete'
        frames, payload = self.stream_document(aid, room, [
            {'message': {'content': '요약'}, 'done': False},
            {'message': {'content': ' 완료'}, 'done': True,
             'prompt_eval_count': 4, 'eval_count': 2},
        ])
        excerpt = source[:1200]
        self.assertIn(excerpt, payload['messages'][-1]['content'])
        self.assertNotIn(source, payload['messages'][-1]['content'])
        evidence = frames[0]['x_haru']['documentEvidence']
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]['id'], aid)
        self.assertTrue(evidence[0]['truncated'])
        self.assertEqual(evidence[0]['excerptSha256'], hashlib.sha256(excerpt.encode()).hexdigest())
        self.assertNotIn('excerpt', evidence[0])
        choices = [frame['choices'][0] for frame in frames]
        self.assertEqual(''.join(choice['delta'].get('content', '') for choice in choices), '요약 완료')
        self.assertEqual(choices[-1]['finish_reason'], 'stop')
        self.assertEqual(frames[-1]['usage']['total_tokens'], 6)
        with app.connect() as con:
            rows = con.execute('SELECT role, content FROM messages WHERE conversation_id=? ORDER BY id',
                               (room,)).fetchall()
        self.assertEqual([tuple(row) for row in rows],
                         [('user', '문서를 요약해'), ('assistant', '요약 완료')])

    def test_document_stream_requires_boolean_completion(self):
        aid = self.upload()
        for room, marker in [('stream-string', 'false'), ('stream-number', 1)]:
            with self.subTest(marker=marker):
                frames, _ = self.stream_document(aid, room, [
                    {'message': {'content': '부분 응답'}, 'done': marker},
                ])
                self.assertEqual(frames[-1].get('error', {}).get('code'), 'stream_ended_before_done')
                self.assertFalse(any(choice['finish_reason'] == 'stop'
                                     for frame in frames for choice in frame.get('choices', [])))
                with app.connect() as con:
                    count = con.execute('SELECT COUNT(*) FROM messages WHERE conversation_id=?',
                                        (room,)).fetchone()[0]
                self.assertEqual(count, 0)
    def test_unreadable(self):
        aid=self.upload('not an image','demo.png');status,r=self.chat([aid]);self.assertEqual(status,422,r);self.assertEqual(r['error']['code'],'attachment_body_unavailable');self.assertFalse(self.calls)
    def test_wrong_owner(self):
        aid=self.upload();
        with app.connect() as c:c.execute('UPDATE attachments SET owner=? WHERE id=?',('other',aid))
        status,r=self.chat([aid]);self.assertEqual(status,403,r);self.assertFalse(self.calls)
    def test_duplicate_and_unknown(self):
        aid=self.upload();self.assertEqual(self.chat([aid,aid])[0],400);self.assertEqual(self.chat(['0'*32])[0],404);self.assertFalse(self.calls)
    def test_disabled(self):
        aid=self.upload();
        with patch.dict(os.environ,{'HARU_V1_ATTACHMENTS':'0'}):self.assertEqual(self.chat([aid])[0],403)
        self.assertFalse(self.calls)
    def test_external_denied(self):
        aid=self.upload();self.assertEqual(self.chat([aid],model='gemini')[0],403);self.assertFalse(self.calls)
    def test_no_room(self):
        aid=self.upload();req=urllib.request.Request(self.base+'/v1/chat/completions',data=json.dumps({'messages':[{'role':'user','content':'read'}],'haru_attachments':[aid]}).encode(),headers={'X-Haru-Token':'synthetic-token','Content-Type':'application/json'})
        with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(req,timeout=8)
        self.assertEqual(e.exception.code,400);self.assertFalse(self.calls)
    def test_nonascii_auth(self):self.assertEqual(self.req('/v1/models',token='café')[0],401)
    def test_proposal_approval_claim_replay(self):
        with patch.object(providers,'chat',lambda *a,**k:{'reply':'{"tool":"create_task","arguments":{"text":"synthetic report"}}','provider':'ollama','model':'fixture'}):
            status,r=self.req('/api/chat',{'message':'synthetic report','conversationId':'approval-room'})
        self.assertEqual(status,200,r);job=r['toolCalls'][0];self.assertEqual(job['state'],'pending_approval');jid=job['jobId'];root='/api/jobs/'+str(jid)
        with app.connect() as c:self.assertIsNone(worker.claim(c))
        status,a=self.req(root+'/approve',{'expectedActionHash':job['actionHash']});self.assertEqual(status,200,a)
        self.assertEqual(self.req(root+'/run',{'approvalToken':a['approvalToken'],'expectedActionHash':job['actionHash']})[0],200)
        with app.connect() as c:self.assertEqual(worker.claim(c),jid);self.assertIsNone(worker.claim(c))
        self.assertEqual(self.req(root+'/run',{'approvalToken':a['approvalToken']})[0],409)

if __name__=='__main__':unittest.main(verbosity=2)
