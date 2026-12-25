"""Owner-bound read-only search of synthetic business data, not CSV/JSON execution."""
import hashlib
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from document_search import document_search_reply
from document_qa_context import prepare_document_context
from webui_document_contract import prepare_text_upload

class TextFormatsTest(unittest.TestCase):
    def check(self, ext, source, question, *, name=None, reject=False):
        owner='token_'+'d'*16; aid='e'*32
        raw=source.encode() if isinstance(source,str) else source
        with tempfile.TemporaryDirectory() as root, sqlite3.connect(':memory:') as db:
            folder=Path(root)/aid; folder.mkdir()
            (folder/('original'+ext)).write_bytes(raw)
            db.execute('CREATE TABLE attachments(id TEXT, owner TEXT, filename TEXT, ext TEXT, size INTEGER, sha256 TEXT)')
            db.execute('INSERT INTO attachments VALUES(?,?,?,?,?,?)',
                (aid,owner,name or 'fixture'+ext,ext,len(raw),hashlib.sha256(raw).hexdigest()))
            payload={'model':'haru-document-search','stream':False,'haru_attachments':[aid],
                     'messages':[{'role':'user','content':question}]}
            if reject:
                with self.assertRaises(ValueError):
                    document_search_reply(db,root,payload,owner)
                return
            result=document_search_reply(db,root,payload,owner)
            self.assertTrue(result['matched'])
            self.assertIn(result['snippets'][0]['text'],source)
            self.assertEqual(result['mode'],'extractive')
            with self.assertRaises(ValueError):
                document_search_reply(db,root,payload,'token_'+'f'*16)
            with self.assertRaises(ValueError):
                prepare_document_context(db,root,dict(payload,model='haru'),owner)
            (folder/('original'+ext)).write_bytes(b'x'*len(raw))
            with self.assertRaises(ValueError):
                document_search_reply(db,root,payload,owner)

    def test_csv_json_log_original_search_is_literal(self):
        for ext, source, question in (
            ('.csv','campaign,revenue\nalpha,123\nformula,=1+1','alpha'),
            ('.json','{"campaign":"synthetic","value":123}','campaign'),
            ('.log','INFO synthetic\nERROR fixture','ERROR')):
            with self.subTest(ext=ext):
                self.check(ext,source,question)

    def test_binary_code_and_mismatched_filename_rejected(self):
        for ext,source,name in (('.csv',b'\xff','fixture.csv'),
                                ('.pdf','fixture','fixture.pdf'),
                                ('.py','fixture','fixture.py'),
                                ('.csv','fixture','fixture.json')):
            self.check(ext,source,'fixture',name=name,reject=True)

    def test_webui_extracted_text_projection_keeps_owner_binding(self):
        for ext in ('.csv','.json','.log'):
            row={'id':'fixture','user_id':'owner','filename':'fixture'+ext,
                 'data':{'content':'synthetic literal text'}}
            self.assertIn('content_b64',prepare_text_upload('owner','fixture',row))
            with self.assertRaises(ValueError):
                prepare_text_upload('other','fixture',row)

if __name__ == '__main__': unittest.main()
