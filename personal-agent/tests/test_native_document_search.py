"""Native search entry point uses synthetic files only; no model or host startup."""
import ast
import hashlib
import sqlite3
import tempfile
import unittest
import sys
from pathlib import Path
from contextlib import closing
from types import SimpleNamespace
from urllib.parse import urlparse

SERVER = Path(__file__).resolve().parents[1] / 'server'
sys.path.insert(0, str(SERVER))
import document_search

class NativeDocumentSearchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.owner='token_0123456789abcdef'
        self.aid='a'*32
        self.db=self.root/'fixture.db'
        def connect():
            c=sqlite3.connect(self.db);c.row_factory=sqlite3.Row;return c
        self.connect=connect
        raw=b'project schedule confirmed\nother text'
        folder=self.root/self.aid;folder.mkdir();(folder/'original.txt').write_bytes(raw)
        with closing(connect()) as con, con:
            con.execute('CREATE TABLE attachments(id TEXT PRIMARY KEY, owner TEXT,filename TEXT,ext TEXT,size INTEGER,sha256 TEXT,created_at TEXT)')
            rows=[(self.aid,self.owner,'fixture.txt','.txt',len(raw),hashlib.sha256(raw).hexdigest(),'t1'),
                  ('b'*32,'token_1111111111111111','other.txt','.txt',len(raw),'a'*64,'t2'),
                  ('c'*32,'local','legacy.txt','.txt',len(raw),'a'*64,'t3'),
                  ('d'*32,self.owner,'unsupported.pdf','.pdf',len(raw),'a'*64,'t4')]
            con.executemany('INSERT INTO attachments VALUES(?,?,?,?,?,?,?)',rows)
        self.enabled=True;self.auth=True
        source=SERVER/'app.py'
        wanted={'_handle_document_search_sources','_handle_native_document_search','_handle_document_search_preview'}
        nodes=[x for x in ast.walk(ast.parse(source.read_text())) if isinstance(x,ast.FunctionDef) and x.name in wanted]
        self.assertEqual({x.name for x in nodes},wanted)
        self.ns={'auth_token':lambda:'fixture' if self.auth else '', 'env_text':lambda _: '1' if self.enabled else '0',
                 'connect':connect,'closing':closing,'sqlite3':sqlite3,'conversation_owner':lambda:self.owner,
                 'attachments':SimpleNamespace(base_dir=lambda:self.root)}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),'exec'),self.ns)

    def call(self,name,payload=None):
        result=[]
        fixture=SimpleNamespace(_json=lambda code,body:result.append((code,body)),
            _error=lambda status,message,**kw:result.append((status,kw)),
            _read_json=lambda **kw:(payload,None),
            _db_error=lambda *args:self.fail('unexpected database error'))
        self.ns[name](fixture)
        return result[0]

    def test_source_list_only_owned_eligible_metadata(self):
        code,data=self.call('_handle_document_search_sources')
        self.assertEqual(code,200)
        self.assertEqual(data['sources'],[dict(id=self.aid,filename='fixture.txt',size=len(b'project schedule confirmed\nother text'))])
        self.assertNotIn('sha256',str(data));self.assertNotIn('other.txt',str(data))

    def test_exact_search_and_refuses_tampering(self):
        code,data=self.call('_handle_native_document_search',{'attachmentId':self.aid,'query':'schedule'})
        self.assertEqual(code,200);self.assertTrue(data['matched'])
        self.assertEqual(data['snippets'][0]['text'],'project schedule confirmed')
        for wrong in ('b'*32,'c'*32,'d'*32):
            self.assertEqual(self.call('_handle_native_document_search',{'attachmentId':wrong,'query':'schedule'})[0],400)
        (self.root/self.aid/'original.txt').write_bytes(b'tampered')
        self.assertEqual(self.call('_handle_native_document_search',{'attachmentId':self.aid,'query':'schedule'})[0],400)

    def test_preview_exact_owner_digest_and_bound(self):
        route='_handle_document_search_preview'
        code,data=self.call(route,{'attachmentId':self.aid})
        self.assertEqual(code,200)
        self.assertEqual(data['preview']['text'],'project schedule confirmed\nother text')
        self.assertFalse(data['preview']['truncated'])
        for wrong in ('b'*32,'c'*32,'d'*32):
            self.assertEqual(self.call(route,{'attachmentId':wrong})[0],400)
        self.assertEqual(self.call(route,{'attachmentId':self.aid,'limit':10000})[0],400)
        raw=('가'*4001).encode(); (self.root/self.aid/'original.txt').write_bytes(raw)
        with closing(self.connect()) as con, con:
            con.execute('UPDATE attachments SET size=?,sha256=? WHERE id=?',(len(raw),hashlib.sha256(raw).hexdigest(),self.aid))
        code,data=self.call(route,{'attachmentId':self.aid})
        self.assertEqual(code,200);self.assertTrue(data['preview']['truncated'])
        self.assertEqual(len(data['preview']['text']),4000)
        (self.root/self.aid/'original.txt').write_bytes(('나'*4001).encode())
        self.assertEqual(self.call(route,{'attachmentId':self.aid})[0],400)
        self.auth=False
        self.assertEqual(self.call(route,{'attachmentId':self.aid})[0],403)

    def test_csv_preview_literal_and_bounded(self):
        route='_handle_document_search_preview'
        def put(text):
            raw=text.encode();(self.root/self.aid/'original.csv').write_bytes(raw)
            with closing(self.connect()) as con, con:
                con.execute("UPDATE attachments SET filename='fixture.csv',ext='.csv',size=?,sha256=? WHERE id=?",(len(raw),hashlib.sha256(raw).hexdigest(),self.aid))
        put('상품,설명\n"A,B","<img>\n=SUM(1,2)"\n')
        code,data=self.call(route,{'attachmentId':self.aid});self.assertEqual(code,200)
        self.assertEqual(data['preview'].get('table'),{'rows':[['상품','설명'],['A,B','<img>\n=SUM(1,2)']],'truncated':False})
        put('x,'+'가'*161+'\n'+'z,y\n'*12)
        table=self.call(route,{'attachmentId':self.aid})[1]['preview']['table']
        self.assertEqual(len(table['rows']),12);self.assertEqual(len(table['rows'][0][1]),160);self.assertTrue(table['truncated'])
        put('"malformed');self.assertIsNone(self.call(route,{'attachmentId':self.aid})[1]['preview'].get('table'))
        put('a,b\n'+('x'*200000));self.assertIsNone(self.call(route,{'attachmentId':self.aid})[1]['preview'].get('table'))
        put('a,b');(self.root/self.aid/'original.csv').write_bytes(b'bad')
        self.assertEqual(self.call(route,{'attachmentId':self.aid})[0],400)

    def test_spelling_suggestion_is_not_a_search_match(self):
        code,data=self.call('_handle_native_document_search',{'attachmentId':self.aid,'query':'scheduel'})
        self.assertEqual(code,200);self.assertFalse(data['matched']);self.assertEqual(data['snippets'],[])
        self.assertEqual(data['suggestions'],['schedule'])
        code,data=self.call('_handle_native_document_search',{'attachmentId':self.aid,'query':'schedule'})
        self.assertTrue(data['matched']);self.assertEqual(data['suggestions'],[])
        code,data=self.call('_handle_native_document_search',{'attachmentId':'b'*32,'query':'scheduel'})
        self.assertEqual(code,400)
        self.assertNotIn('suggestions',data)

    def test_disabled_and_invalid_do_not_return_data(self):
        for payload in ({'attachmentId':self.aid,'query':' '},{'attachmentId':self.aid,'query':'x','model':'other'}):
            self.assertEqual(self.call('_handle_native_document_search',payload)[0],400)
        self.enabled=False
        self.assertEqual(self.call('_handle_document_search_sources')[0],403)
        self.assertEqual(self.call('_handle_native_document_search',{})[0],403)
        self.enabled=True;self.auth=False
        self.assertEqual(self.call('_handle_document_search_sources')[0],403)

    def test_recent_list_bound_and_route_authentication(self):
        with closing(self.connect()) as con, con:
            con.executemany('INSERT INTO attachments VALUES(?,?,?,?,?,?,?)',
                [(f'{i:032x}',self.owner,f'{i}.txt','.txt',1,'a'*64,'t4') for i in range(1,61)])
        self.assertEqual(len(self.call('_handle_document_search_sources')[1]['sources']),50)
        source=SERVER/'app.py'
        nodes=[n for n in ast.walk(ast.parse(source.read_text())) if isinstance(n,ast.FunctionDef) and n.name in {'do_GET','do_POST'}]
        ns=dict(self.ns,urlparse=urlparse,time=SimpleNamespace(time=lambda:1),
                PERSONA_PATH='/api/persona',CONVERSATIONS_PATH='/api/conversations',
                CONVERSATION_SEARCH_PATH='/api/conversations/search',ATTACHMENTS_PATH='/api/attachments')
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),'exec'),ns)
        for method,path,handler in (('do_GET','/api/document-search/sources','_handle_document_search_sources'),
                                    ('do_POST','/api/document-search','_handle_native_document_search'),
                                    ('do_POST','/api/document-search/preview','_handle_document_search_preview')):
            calls=[]
            obj=SimpleNamespace(path=path,_require_auth=lambda:False,**{handler:lambda:calls.append(path)})
            ns[method](obj);self.assertEqual(calls,[])
            obj._require_auth=lambda:True
            ns[method](obj);self.assertEqual(calls,[path])

if __name__=='__main__':unittest.main()
