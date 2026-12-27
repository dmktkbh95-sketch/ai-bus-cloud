import datetime
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import Mock
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'server'))
import free_quota_reservation as quota
from budgeted_model_patch import BudgetedModelPatch, ModelRoute
from budget_ledger import BudgetError
from durable_task_queue import DurableQueue

class RecoveredIntegration(unittest.TestCase):
    def test_deep_corruption_blocks_model_dispatch(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / 'quota.json'
            original = '[' * 12000 + '0' + ']' * 12000
            p.write_text(original)
            scheduler = Mock()
            scheduler.select.return_value = ModelRoute('local', 'fixture', 0)
            scheduler.reserve_free.side_effect = lambda *_: quota.reserve(p, 'local', 1)
            with self.assertRaisesRegex(BudgetError, 'free_quota_not_reserved'):
                BudgetedModelPatch(scheduler, None)({'id':'fixture','paths':['a.py']}, {'a.py':'x'})
            scheduler.generate.assert_not_called()
            self.assertEqual(p.read_text(), original)
    def test_invalid_fence_tokens_rejected_without_mutating_lease(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(pathlib.Path(d) / 'queue.db')
            tasks = [{'id':'a','state':'candidate','paths':['a.py']}]
            q.admit(tasks, {'a'}, now=100)
            self.assertEqual(q.claim('worker', 100), ('a', 1))
            for bad in (True, 1.0, '1', 0, -1, 2**63):
                for action in (
                    lambda: q.lease_is_current('a','worker',bad,101),
                    lambda: q.heartbeat('a','worker',bad,101),
                    lambda: q.mark_publication_scope('a','worker',bad,101,f'haru/dev-a-{bad}'),
                    lambda: q.finish('a','worker',bad,101),
                    lambda: q.fail('a','worker',bad,101,'fixture')):
                    with self.subTest(token=repr(bad), action=action):
                        self.assertIs(action(), False)
                        self.assertTrue(q.lease_is_current('a','worker',1,101))
            self.assertTrue(q.finish('a','worker',1,101))
