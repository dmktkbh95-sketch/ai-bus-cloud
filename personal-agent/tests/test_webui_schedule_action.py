"""Real HARU HTTP/SQLite with synthetic staged schedules and WebUI callbacks."""
import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integrations' / 'open_webui'))
import haru_schedule_action
from test_approval_server import READY, app, approvals, jobs, proposal

ROOM = hashlib.sha256(json.dumps(['owner', 'room']).encode()).hexdigest()


class WebUIApproval(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = patch.object(app, 'DB_PATH', Path(folder.name) / 'fixture.db')
        db.start()
        self.addCleanup(db.stop)
        app.init_db()
        server = ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        env = patch.dict(os.environ, HARU_WEBUI_USER_ID='owner', HARU_TOKEN='fixture-only',
                         HARU_WEBUI_URL=f'http://127.0.0.1:{server.server_port}')
        env.start()
        self.addCleanup(env.stop)
        self.interact = AsyncMock()
        self.notify = AsyncMock()

    def stage(self, room=ROOM, title='독서 모임', cancel=False):
        with app.connect() as con:
            job, _ = jobs.create(con, message='합성 작업', conversation_id=room)
        with app.connect() as con:
            action = (proposal('schedule_cancel', {'target': title}) if cancel else
                      proposal(slots={'title': title, 'datetime': '2026-12-08T18:30:00+09:00'}))
            return approvals.stage_action(con, job['id'], action, READY)

    async def click(self, owner='owner'):
        return await haru_schedule_action.Action().action({'chat_id': 'room'}, {'id': owner},
                                                         self.interact, self.notify)

    def counts(self):
        with app.connect() as con:
            return (con.execute('SELECT COUNT(*) FROM local_schedules WHERE active=1').fetchone()[0],
                    con.execute('SELECT COUNT(*) FROM job_approvals').fetchone()[0])

    async def test_decline_preserves_pending_and_discloses_schedule_before_approval(self):
        job = self.stage()
        self.interact.return_value = False
        await self.click()
        self.assertEqual(self.counts(), (0, 0))
        with app.connect() as con:
            self.assertEqual(jobs.get(con, job['id'])['state'], 'pending_approval')
        prompt = self.interact.await_args.args[0]
        self.assertEqual(prompt['type'], 'confirmation')
        self.assertIn('독서 모임', prompt['data']['message'])
        self.assertIn('2026-12-08T18:30:00+09:00', prompt['data']['message'])

    async def test_create_once_and_cancel_an_existing_schedule(self):
        self.stage()
        self.interact.return_value = True
        await self.click()
        await self.click()
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(self.interact.await_count, 1)
        self.stage(cancel=True)
        await self.click()
        self.assertEqual(self.counts(), (0, 2))
        self.assertEqual(self.interact.await_args.args[0]['data']['title'], 'HARU 내부 일정 취소')

    async def test_room_account_and_explicit_selection(self):
        self.stage(room='other')
        await self.click()
        with self.assertRaises(ValueError):
            await self.click(owner='other')
        self.interact.assert_not_awaited()
        first = self.stage(title='첫 번째')
        self.stage(title='두 번째')
        self.interact.side_effect = [str(first['id']), True]
        await self.click()
        self.assertEqual(self.interact.await_args_list[0].args[0]['type'], 'input')
        with app.connect() as con:
            self.assertEqual([row[0] for row in con.execute('SELECT title FROM local_schedules')], ['첫 번째'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
