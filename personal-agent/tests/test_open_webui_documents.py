"""Exercise the Open WebUI Pipe against a real HARU HTTP server on loopback."""
import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integrations' / 'open_webui'))
sys.path.insert(0, str(ROOT / 'server'))

# Only the WebUI file database is a fixture. No WebUI installation is needed.
files_module = ModuleType('open_webui.models.files')
files_module.Files = SimpleNamespace()
with patch.dict(sys.modules, {'open_webui.models.files': files_module}):
    import haru_documents


class WebUIDocuments(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        env = patch.dict(os.environ, HARU_DB=str(folder / 'test.db'),
                         HARU_ATTACHMENTS_DIR=str(folder / 'files'), HARU_HMAC_KEY_PATH=str(folder / 'key'),
                         HARU_PROVIDER='ollama', OLLAMA_HOST='http://127.0.0.1:59999',
                         HARU_TOKEN='fixture-token', HARU_WEBUI_USER_ID='owner',
                         HARU_V1_ATTACHMENTS='1', HARU_ALLOW_EXTERNAL='0')
        env.start()
        cls.addClassCleanup(env.stop)
        import app
        cls.app = app
        app.init_db()
        server = ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        cls.addClassCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)
        os.environ['HARU_WEBUI_URL'] = f'http://127.0.0.1:{server.server_port}'

    def setUp(self):
        self.document = SimpleNamespace(user_id='owner', filename='일정.md',
                                        data={'content': '합성 문서의 표식은 연필-3917입니다.'})
        self.lookup = AsyncMock(return_value=self.document)
        lookup = patch.object(haru_documents.Files, 'get_file_by_id_and_user_id', self.lookup, create=True)
        lookup.start()
        self.addCleanup(lookup.stop)
        self.args = dict(body={'stream': False, 'model': 'webui-pipe',
                               'messages': [{'role': 'user', 'content': 'retrieval-modified text'}]},
                         __user__={'id': 'owner'}, __chat_id__='webui-chat',
                         __files__=[{'type': 'file', 'id': 'f1', 'content': 'untrusted client text'}],
                         __metadata__={'base_user_prompt': '표식이 뭐예요?'})

    async def ask(self, **changes):
        return await haru_documents.Pipe().pipe(**{**self.args, **changes})

    def attachment_count(self):
        with self.app.connect() as con:
            return con.execute('SELECT COUNT(*) FROM attachments').fetchone()[0]

    async def test_selected_text_reaches_model_and_temp_copy_is_removed(self):
        with patch.object(self.app.providers, 'chat', return_value={
                'reply': '연필-3917', 'provider': 'ollama', 'model': 'fixture'}) as model:
            result = await self.ask()
        self.lookup.assert_awaited_once_with('f1', 'owner')
        built = model.call_args.args[0]
        prompt = built['messages'][-1]['content']
        self.assertIn(self.document.data['content'], prompt)
        self.assertIn('표식이 뭐예요?', prompt)
        self.assertNotIn('untrusted client text', prompt)
        self.assertNotIn('retrieval-modified text', prompt)
        expected_hash = hashlib.sha256(self.document.data['content'].encode()).hexdigest()
        self.assertEqual(result['x_haru']['documentEvidence'][0]['excerptSha256'], expected_hash)
        self.assertEqual(result['choices'][0]['message']['content'], '연필-3917')
        self.assertEqual(self.attachment_count(), 0)

    async def test_forward_complete_and_incomplete_streams(self):
        for marker in [True, 'false']:
            with self.subTest(marker=marker):
                data = json.dumps({'message': {'content': '연필-3917'}, 'done': marker}).encode() + b'\n'
                with patch.object(self.app.providers, '_open_stream', return_value=io.BytesIO(data)):
                    response = await self.ask(body={'stream': True})
                    self.assertEqual(response.media_type, 'text/event-stream')
                    raw = b''.join([part async for part in response.body_iterator]).decode()
                frames = raw.strip().split('\n\n')
                self.assertEqual(frames.count('data: [DONE]'), 1)
                self.assertEqual(frames.pop(), 'data: [DONE]')
                events = [json.loads(frame.removeprefix('data: ')) for frame in frames]
                self.assertEqual(events[0]['x_haru']['documentEvidence'][0]['filename'], '일정.md')
                if marker is True:
                    self.assertEqual(events[-1]['choices'][0]['finish_reason'], 'stop')
                else:
                    self.assertEqual(events[-1]['error']['code'], 'stream_ended_before_done')
                    self.assertNotIn('"stop"', raw)
                self.assertEqual(self.attachment_count(), 0)

    async def test_rejected_completion_removes_uploaded_copy(self):
        with patch.dict(os.environ, HARU_V1_ATTACHMENTS='0'):
            with self.assertRaises(haru_documents.httpx.HTTPStatusError) as error:
                await self.ask()
        self.assertEqual(error.exception.response.status_code, 403)
        self.assertEqual(self.attachment_count(), 0)

    async def test_closing_stream_releases_its_temporary_copy(self):
        record = b'{"message":{"content":"fixture"},"done":true}\n'
        with patch.object(self.app.providers, '_open_stream', return_value=io.BytesIO(record)):
            response = await self.ask(body={'stream': True})
            first = await anext(response.body_iterator)
            self.assertIn(b'data: ', first)
            self.assertEqual(self.attachment_count(), 0)
            await response.body_iterator.aclose()
        self.assertEqual(self.attachment_count(), 0)

    async def test_file_must_belong_to_configured_user(self):
        with self.assertRaises(ValueError):
            await self.ask(__user__={'id': 'other'})
        self.lookup.assert_not_awaited()
        self.lookup.return_value = None
        with self.assertRaises(ValueError):
            await self.ask()
        self.assertEqual(self.attachment_count(), 0)

    async def test_reject_non_uploads_and_missing_extracted_text(self):
        for selection in [[], [{'type': 'url', 'url': 'file:///demo.txt'}], self.args['__files__'] * 2]:
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                await self.ask(__files__=selection)
        self.lookup.assert_not_awaited()
        self.document.data = {}
        with self.assertRaises(ValueError):
            await self.ask()
        self.assertEqual(self.attachment_count(), 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
