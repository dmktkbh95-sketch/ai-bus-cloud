"""Exercise only synthetic upload files and a temporary database."""
import ast
import base64
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlparse

SERVER=Path(__file__).resolve().parents[1]/'server'
sys.path.insert(0,str(SERVER))
import attachments
import document_search

class DocumentUploadTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)/'attachments';self.root.mkdir()
        self.db=Path(folder.name)/'fixture.db';self.owner='token_0123456789abcdef'
        self.enabled=True;self.auth=True
        def connect():
            con=sqlite3.connect(self.db);con.row_factory=sqlite3.Row;return con
        self.connect=connect
        with closing(connect()) as con,con:
            con.execute('CREATE TABLE attachments(id TEXT PRIMARY KEY,owner TEXT,filename TEXT,mime TEXT,ext TEXT,size INTEGER,sha256 TEXT,text_status TEXT,text_code TEXT,text_chars INTEGER,truncated INTEGER,created_at TEXT)')
        source=SERVER/'app.py'
        node=next(n for n in ast.walk(ast.parse(source.read_text())) if isinstance(n,ast.FunctionDef) and n.name=='_handle_document_search_upload')
        self.ns={'auth_token':lambda:'fixture' if self.auth else '',
                 'env_text':lambda _: '1' if self.enabled else '0',
                 'connect':connect,'closing':closing,'sqlite3':sqlite3,
                 'conversation_owner':lambda:self.owner,'attachments':attachments}
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),self.ns)

    def call(self,payload):
        replies=[]
        fixture=SimpleNamespace(_json=lambda status,data:replies.append((status,data)),
            _error=lambda status,msg,**kw:replies.append((status,kw)),_read_json=lambda **kw:(payload,None))
        with patch.object(attachments,'base_dir',lambda:self.root):
            self.ns['_handle_document_search_upload'](fixture)
        return replies[0]

    def test_actual_upload_and_search_exact_original(self):
        content='프로젝트 일정 confirmed'.encode()
        code,body=self.call({'filename':'test.TXT','content_b64':base64.b64encode(content).decode()})
        self.assertEqual(code,201);meta=body['source'];aid=meta['id']
        self.assertEqual(set(meta),{'id','filename','size'})
        self.assertEqual((self.root/aid/'original.txt').read_bytes(),content)
        payload={'model':'haru-document-search','stream':False,'haru_attachments':[aid],
                 'messages':[{'role':'user','content':'일정'}]}
        with closing(self.connect()) as con:
            self.assertTrue(document_search.document_search_reply(con,self.root,payload,self.owner)['matched'])
            with self.assertRaises(ValueError):
                document_search.document_search_reply(con,self.root,payload,'token_1111111111111111')

    def test_rejected_inputs_create_no_file_or_record(self):
        cases=[('a.pdf',b'abc'),('../bad.txt',b'abc'),('a.txt',b'\xff'),('a.txt',b'   '),
               ('a.txt',b'abc\x00'),('a.txt',b'a'*(2*1024*1024+1))]
        for name,content in cases:
            self.assertEqual(self.call({'filename':name,'content_b64':base64.b64encode(content).decode()})[0],400)
        self.assertEqual(self.call({'filename':'a.txt','content_b64':'YQ==','owner':'other'})[0],400)
        self.assertEqual(self.call({'filename':'a.txt','content_b64':'YQ==\n'})[0],400)
        self.enabled=False
        self.assertEqual(self.call({'filename':'a.txt','content_b64':'YQ=='})[0],403)
        self.enabled=True;self.auth=False
        self.assertEqual(self.call({'filename':'a.txt','content_b64':'YQ=='})[0],403)
        self.assertEqual(list(self.root.iterdir()),[])
        with closing(self.connect()) as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM attachments').fetchone()[0],0)

    def test_route_existing_auth_gate(self):
        source=SERVER/'app.py'
        node=next(n for n in ast.walk(ast.parse(source.read_text())) if isinstance(n,ast.FunctionDef) and n.name=='do_POST')
        ns=dict(self.ns,urlparse=urlparse,time=SimpleNamespace(time=lambda:1),ATTACHMENTS_PATH='/api/attachments')
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),ns)
        calls=[]
        obj=SimpleNamespace(path='/api/document-search/upload',_require_auth=lambda:False,
                            _handle_document_search_upload=lambda:calls.append(True))
        ns['do_POST'](obj)
        self.assertEqual(calls,[])
        obj._require_auth=lambda:True
        ns['do_POST'](obj)
        self.assertEqual(calls,[True])

if __name__=='__main__': unittest.main()
