"""Synthetic verified local document retrieval; no provider or runtime calls."""
import hashlib
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from document_search import document_search_reply, search_extracted_text
from document_qa_context import prepare_document_context

class SearchDepthTests(unittest.TestCase):
    def test_matches_later_verified_original_while_context_stays_bounded(self):
        owner='token_'+'a'*16
        aid='b'*32
        source='가'*21000+'\n프로젝트 승인: 4월 24일'
        raw=source.encode()
        with tempfile.TemporaryDirectory() as root, sqlite3.connect(':memory:') as db:
            folder=Path(root)/aid
            folder.mkdir()
            (folder/'original.txt').write_bytes(raw)
            db.execute('CREATE TABLE attachments(id TEXT, owner TEXT, filename TEXT, ext TEXT, size INTEGER, sha256 TEXT)')
            db.execute('INSERT INTO attachments VALUES (?,?,?,?,?,?)',
                (aid,owner,'fixture.txt','.txt',len(raw),hashlib.sha256(raw).hexdigest()))
            payload={'model':'haru-document-search','stream':False,'haru_attachments':[aid],
                     'messages':[{'role':'user','content':'프로젝트 승인'}]}
            result=document_search_reply(db,root,payload,owner)
            self.assertTrue(result['matched'])
            self.assertFalse(result['truncated'])
            self.assertEqual(result['snippets'][0],{'line':2,'text':'프로젝트 승인: 4월 24일'})
            context=prepare_document_context(db,root,dict(payload,model='haru'),owner)
            self.assertTrue(context['context']['attachmentInfo']['truncated'])
            self.assertEqual(context['context']['attachmentInfo']['chars'],20000)
            with self.assertRaises(ValueError):
                document_search_reply(db,root,payload,'token_'+'c'*16)
            (folder/'original.txt').write_bytes(b'x'*len(raw))
            with self.assertRaises(ValueError):
                document_search_reply(db,root,payload,owner)

    def test_extracted_search_cap_is_explicit_and_never_claims_full_document(self):
        text='x'*200001+'\n비공개 식별자'
        result=search_extracted_text('식별자',text)
        self.assertFalse(result['matched'])
        self.assertTrue(result['truncated'])
        self.assertIn('200,000자',result['answer'])
        self.assertNotIn('비공개 식별자',result['answer'])

    def test_late_extracted_text_matches_with_exact_line_and_output_bound(self):
        text='x'*21000+'\n'+'\n'.join(f'프로젝트 {i}' for i in range(100))
        result=search_extracted_text('프로젝트',text)
        self.assertEqual(len(result['snippets']),3)
        self.assertEqual(result['snippets'][0],{'line':2,'text':'프로젝트 0'})
        self.assertFalse(result['truncated'])

if __name__ == '__main__': unittest.main()
