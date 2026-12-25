"""Exercise the real Pipe using synthetic host records, no actual Open WebUI or network."""
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / 'server'), str(root / 'integrations' / 'open_webui')]


class PipeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.owner = 'fixture-owner'
        self.record = types.SimpleNamespace(id='f1', user_id=self.owner, filename='fixture.md',
                                            data={'content':'출시 일정 4월 24일\n예산 100만원'})
        self.calls = []
        async def lookup(fid, owner):
            self.calls.append((fid, owner))
            return self.record
        filesmod = types.ModuleType('open_webui.models.files')
        filesmod.Files = types.SimpleNamespace(get_file_by_id_and_user_id=lookup)
        modules = patch.dict(sys.modules, {'open_webui':types.ModuleType('open_webui'),
                                           'open_webui.models':types.ModuleType('open_webui.models'),
                                           'open_webui.models.files':filesmod})
        env = patch.dict(os.environ, {'HARU_WEBUI_DOCUMENT_SEARCH':'1','HARU_WEBUI_USER_ID':self.owner})
        modules.start(); env.start()
        self.addCleanup(modules.stop); self.addCleanup(env.stop)
        self.body = {'messages':[{'role':'user','content':'untrusted body'}], 'stream':True}
        self.user = {'id': self.owner}
        self.files = [{'type':'file','id':'f1','content':'untrusted attachment'}]
        self.metadata = {'base_user_prompt':'출시 일정'}

    async def query(self, **changes):
        from haru_documents import Pipe
        args = dict(body=self.body, __user__=self.user, __files__=self.files,
                    __metadata__=self.metadata, __task__=None)
        args.update(changes)
        return await Pipe().pipe(**args)

    async def test_selected_record_local_answer(self):
        result = await self.query()
        self.assertEqual(self.calls,[('f1',self.owner)])
        self.assertIn('추출 텍스트 검색',result)
        self.assertIn('4월 24일',result)
        self.assertNotIn('100만원',result)
        self.assertNotIn('untrusted',result)
        self.assertIsInstance(result,str)
        self.assertEqual(await self.query(body=dict(self.body,stream=False)),result)

    async def test_rejects_disabled_wrong_user_tasks_and_invalid_question_before_lookup(self):
        for changes in ({'__user__':{'id':'other'}},{'__task__':'title_generation'},
                        {'__files__':[]},{'__metadata__':{}},{'__metadata__':{'base_user_prompt':'x'*4001}}):
            with self.assertRaises(ValueError):
                await self.query(**changes)
        with patch.dict(os.environ,{'HARU_WEBUI_DOCUMENT_SEARCH':'0'}), self.assertRaises(ValueError):
            await self.query()
        self.assertEqual(self.calls,[])

    async def test_rejects_mismatched_and_missing_records(self):
        for field,value in (('id','other'),('user_id','other'),('filename','../fixture.md')):
            old=getattr(self.record,field); setattr(self.record,field,value)
            with self.assertRaises(ValueError):
                await self.query()
            setattr(self.record,field,old)
        self.record=None
        with self.assertRaises(ValueError):
            await self.query()

    async def test_host_failure_does_not_disclose_exception_details(self):
        import open_webui.models.files as host
        async def broken(*args):
            raise RuntimeError('synthetic secret detail')
        with patch.object(host.Files,'get_file_by_id_and_user_id',broken):
            with self.assertRaises(ValueError) as err:
                await self.query()
            self.assertNotIn('synthetic secret detail',str(err.exception))
        self.record.data={'content':'invalid \ud800'}
        with self.assertRaises(ValueError):
            await self.query()

    async def test_no_match_and_truncation_explicit(self):
        self.record.data={'content':'x'*20000+'\n출시 일정 4월 24일'}
        result=await self.query()
        self.assertIn('4월 24일',result)
        self.assertNotIn('200,000자',result)
        self.record.data={'content':'x'*200000+'\n출시 일정 4월 24일'}
        result=await self.query()
        self.assertIn('찾지 못했습니다',result)
        self.assertIn('200,000자',result)
        self.assertNotIn('4월 24일',result)

    async def test_data_text_formats_use_same_owner_scoped_pipe(self):
        for ext in ('.csv', '.json', '.log'):
            self.record.filename = 'fixture' + ext
            self.record.data = {'content':'캠페인 synthetic 123'}
            result = await self.query(__metadata__={'base_user_prompt':'캠페인'})
            self.assertIn('캠페인 synthetic 123', result)
            self.assertIn('추출 텍스트 검색', result)
        self.assertEqual(self.calls, [('f1', self.owner)] * 3)

    async def test_document_markup_literal_and_no_new_persistence(self):
        self.record.data={'content':'출시 일정 ![remote](https://example.invalid/a)'}
        result=await self.query()
        self.assertIn('1행:\n\n    출시 일정 ![remote]',result)
        self.assertEqual(self.calls,[('f1',self.owner)])


if __name__ == '__main__':
    unittest.main()
