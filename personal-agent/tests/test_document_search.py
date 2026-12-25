"""Actual local document search path with synthetic file and in-memory DB only."""
import ast
import hashlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))


class DocumentSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / 'fixture.db'
        self.owner = 'token_'+'a'*16
        self.aid = 'b'*32
        folder = self.root / self.aid
        folder.mkdir()
        raw = '출시 일정: 4월 24일\n예산: 100만원\n일정 검토: 5월 13일'.encode()
        (folder / 'original.txt').write_bytes(raw)
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute('CREATE TABLE attachments(id TEXT, owner TEXT, filename TEXT, ext TEXT, size INTEGER, sha256 TEXT)')
            con.execute('INSERT INTO attachments VALUES(?,?,?,?,?,?)',
                        (self.aid,self.owner,'fixture.txt','.txt',len(raw),hashlib.sha256(raw).hexdigest()))
        self.body = {'model':'haru-document-search','stream':False,'haru_attachments':[self.aid],
                     'messages':[{'role':'user','content':'출시 일정'}]}

    def search(self, payload=None, owner=None):
        from document_search import document_search_reply
        with closing(sqlite3.connect(self.db)) as con:
            return document_search_reply(con,self.root,payload or self.body,owner or self.owner)

    def test_returns_exact_source_lines_and_no_generation(self):
        result = self.search()
        self.assertEqual(result['mode'],'extractive')
        self.assertTrue(result['matched'])
        self.assertEqual(result['snippets'][0],{'line':1,'text':'출시 일정: 4월 24일'})
        self.assertNotIn('100만원',result['answer'])
        self.assertIn('원문 검색',result['answer'])

    def test_no_match_is_explicit_not_hallucinated(self):
        result = self.search(dict(self.body,messages=[{'role':'user','content':'날씨'}]))
        self.assertFalse(result['matched'])
        self.assertEqual(result['snippets'],[])
        self.assertIn('찾지 못했습니다',result['answer'])

    def test_document_markup_is_displayed_as_literal_code(self):
        raw = '출시 일정 ![remote](https://example.invalid/image)'.encode()
        (self.root / self.aid / 'original.txt').write_bytes(raw)
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute('UPDATE attachments SET size=?,sha256=?',(len(raw),hashlib.sha256(raw).hexdigest()))
        result = self.search()
        self.assertIn('1행:\n\n    출시 일정 ![remote]',result['answer'])

    def test_wrong_owner_and_nonboolean_stream_are_rejected(self):
        for payload,owner in ((self.body,'token_'+'c'*16),(dict(self.body,stream=1),self.owner),
                              (dict(self.body,model='haru'),self.owner)):
            with self.subTest(payload=payload,owner=owner),self.assertRaises(ValueError):
                self.search(payload,owner)

    def test_real_handler_dispatches_only_explicit_opt_in_and_auth(self):
        source=Path(__file__).resolve().parents[1]/'server'/'app.py'
        tree=ast.parse(source.read_text()); wanted={'_handle_v1_chat','_handle_v1_document_search','_sse'}
        methods=[n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name in wanted]
        self.assertEqual({n.name for n in methods},wanted)
        import document_search
        holder={'enabled':'1','token':'fixture'}
        ns={'env_text':lambda k:holder['enabled'],'auth_token':lambda:holder['token'],
            'conversation_owner':lambda:self.owner,'connect':lambda:sqlite3.connect(self.db),
            'closing':closing,'attachments':SimpleNamespace(base_dir=lambda:self.root),
            'document_search':document_search,'sqlite3':sqlite3,'time':SimpleNamespace(time=lambda:1),
            'uuid':SimpleNamespace(uuid4=lambda:SimpleNamespace(hex='1'*32)), 'json':json}
        exec(compile(ast.Module(body=methods,type_ignores=[]),str(source),'exec'),ns)
        class Fixture:
            def __init__(self,payload):
                self.payload=payload; self.response=None; self.wfile=io.BytesIO()
                self.headers_sent={}; self.close_connection=False
            def send_response(self,status): self.response=(status,None)
            def send_header(self,key,value): self.headers_sent[key]=value
            def _cors(self): pass
            def end_headers(self): pass
            def _read_json(self): return self.payload,None
            def _json(self,status,body,headers=None): self.response=(status,body)
            def _v1_error(self,status,message,**details): self.response=(status,details)
        Fixture._handle_v1_document_search=ns['_handle_v1_document_search']
        Fixture._sse=ns['_sse']
        fixture=Fixture(self.body); ns['_handle_v1_chat'](fixture)
        status,body=fixture.response; self.assertEqual(status,200)
        self.assertEqual(body['model'],'haru-document-search')
        self.assertEqual(body['x_haru']['mode'],'extractive')
        self.assertIn('출시 일정: 4월 24일',body['choices'][0]['message']['content'])
        # Streaming must be the same literal source, not a provider-generated or saved turn.
        streamed=Fixture(dict(self.body,stream=True)); ns['_handle_v1_chat'](streamed)
        self.assertEqual(streamed.response[0],200)
        self.assertEqual(streamed.headers_sent['Content-Type'],'text/event-stream; charset=utf-8')
        self.assertEqual(streamed.headers_sent['Cache-Control'],'no-store')
        self.assertTrue(streamed.close_connection)
        frames=streamed.wfile.getvalue().decode().strip().split('\n\n')
        self.assertEqual(frames[-1],'data: [DONE]')
        chunks=[json.loads(frame[6:]) for frame in frames[:-1]]
        self.assertTrue(all(chunk['object']=='chat.completion.chunk' and chunk['model']=='haru-document-search' for chunk in chunks))
        self.assertEqual({chunk['id'] for chunk in chunks},{body['id']})
        self.assertEqual(''.join(chunk['choices'][0]['delta'].get('content','') for chunk in chunks),body['choices'][0]['message']['content'])
        self.assertEqual([chunk['choices'][0]['finish_reason'] for chunk in chunks],[None,None,'stop'])
        self.assertEqual(chunks[-1]['x_haru'],body['x_haru'])
        absent=Fixture(dict(self.body,stream=True,messages=[{'role':'user','content':'날씨'}]))
        ns['_handle_v1_chat'](absent)
        self.assertEqual(absent.response[0],200)
        self.assertIn('찾지 못했습니다',absent.wfile.getvalue().decode())
        self.assertFalse(json.loads(absent.wfile.getvalue().decode().split('\n\n')[-3][6:])['x_haru']['matched'])
        # Validation happens before any SSE bytes are emitted.
        for invalid in (dict(self.body,stream=True,haru_attachments=['c'*32]),
                        dict(self.body,stream=True,messages=[])):
            fixture=Fixture(invalid); ns['_handle_v1_chat'](fixture)
            self.assertEqual(fixture.response[0],400)
            self.assertEqual(fixture.wfile.getvalue(),b'')
        missing=dict(self.body,stream=True); del missing['haru_attachments']
        fixture=Fixture(missing); ns['_handle_v1_chat'](fixture)
        self.assertEqual(fixture.response[0],400)
        self.assertEqual(fixture.wfile.getvalue(),b'')
        class Disconnected(io.BytesIO):
            def write(self, data): raise BrokenPipeError('synthetic disconnect')
        fixture=Fixture(dict(self.body,stream=True)); fixture.wfile=Disconnected()
        ns['_handle_v1_chat'](fixture)
        self.assertTrue(fixture.close_connection)
        for key,value in (('enabled','0'),('token','')):
            original=holder[key]; holder[key]=value
            fixture=Fixture(dict(self.body,stream=True)); ns['_handle_v1_chat'](fixture)
            self.assertNotEqual(fixture.response[0],200); self.assertEqual(fixture.wfile.getvalue(),b''); holder[key]=original
        fixture=Fixture(dict(self.body,model='haru')); ns['_handle_v1_chat'](fixture)
        self.assertEqual(fixture.response[1]['code'],'attachments_not_supported')
        with closing(sqlite3.connect(self.db)) as con:
            self.assertEqual(con.execute('SELECT count(*) FROM attachments').fetchone()[0],1)
            self.assertEqual(con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),[('attachments',)])


if __name__=='__main__': unittest.main()
