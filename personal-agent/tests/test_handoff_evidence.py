import secrets
import sqlite3
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from durable_task_queue import DurableQueue
from live_event_bus import LiveEventBus
from handoff_evidence import create_offer, observe_handoff


class HandoffEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.queue = DurableQueue(self.root / 'queue.db')
        self.queue.admit([{'id': 'task-1', 'state': 'candidate', 'paths': ['a.py']}], {'task-1'}, now=100)
        self.assertEqual(self.queue.claim('worker', 100, ttl=50), ('task-1', 1))
        self.bus = LiveEventBus(self.root / 'bus.db', {s: secrets.token_urlsafe(32) for s in ('dot', 'muse', 'gemini')})
        self.offer = create_offer(self.queue, 'task-1', 2, 'worker', 1, 'dot', 'muse', 101)

    def observe(self, offer=None, revision=2, now=102):
        return observe_handoff(self.queue, self.bus, offer or self.offer, revision, now)

    def ping(self, offer=None):
        return self.bus.publish('dot', (offer or self.offer).ping())

    def ack(self, offer=None, ident='ack-1'):
        offer = offer or self.offer
        return self.bus.publish('muse', {'id': ident, 'to': 'dot', 'kind': 'ack', 'task': 'task-1',
                                        'replyTo': offer.event_id, 'digest': None})

    def test_pending_missing_and_present_ping(self):
        self.assertEqual(self.observe()['state'], 'not_observed')
        self.ping()
        self.assertEqual(self.observe()['state'], 'pending')

    def test_exact_ack_is_receipt_only_and_no_queue_mutation(self):
        self.ping(); self.ack()
        before = (self.root / 'queue.db').read_bytes()
        result = self.observe()
        self.assertEqual(result['state'], 'acknowledged')
        self.assertEqual(result['receipt']['version'], 2)
        self.assertEqual(result['ackEventId'], 'ack-1')
        self.assertFalse(result['executionAuthorized'])
        self.assertFalse(result['completionVerified'])
        self.assertNotIn('lease_token', str(result))
        self.assertEqual(before, (self.root / 'queue.db').read_bytes())

    def test_offer_is_unique_and_ack_does_not_carry_over(self):
        self.ping(); self.ack()
        other = create_offer(self.queue, 'task-1', 2, 'worker', 1, 'dot', 'muse', 102)
        self.assertNotEqual(other.event_id, self.offer.event_id)
        self.ping(other)
        self.assertEqual(self.observe(other)['state'], 'pending')

    def test_version_and_expiry_fail_closed(self):
        self.ping(); self.ack()
        self.assertEqual(self.observe(revision=3)['state'], 'stale_revision')
        self.assertEqual(self.observe(now=150)['state'], 'stale_lease')
        with self.assertRaises(ValueError):
            create_offer(self.queue, 'task-1', 2, 'worker', 1, 'dot', 'muse', 150)

    def test_mutated_binding_and_wrong_actor_rejected(self):
        self.ping(); self.ack()
        self.assertEqual(self.observe(replace(self.offer, revision=3), revision=3)['state'], 'invalid_offer')
        self.assertEqual(self.observe(replace(self.offer, recipient='gemini'))['state'], 'invalid_offer')
        with self.assertRaises(ValueError):
            self.bus.publish('gemini', {'id': 'bad', 'to': 'dot', 'kind': 'ack', 'task': 'task-1',
                                        'replyTo': self.offer.event_id, 'digest': None})

    def test_wrong_ping_and_conflicting_rows_never_count(self):
        self.bus.publish('dot', {**self.offer.ping(), 'to': 'gemini'})
        self.assertEqual(self.observe()['state'], 'invalid_evidence')
        other = create_offer(self.queue, 'task-1', 2, 'worker', 1, 'dot', 'muse', 102)
        self.ping(other); self.ack(other)
        with sqlite3.connect(self.bus.path) as db:
            db.execute("INSERT INTO live_events(id,sender,recipient,kind,task,reply_to,digest) VALUES(?,?,?,?,?,?,?)",
                       ('duplicate', 'muse', 'dot', 'ack', 'task-1', other.event_id, None))
        self.assertEqual(self.observe(other)['state'], 'invalid_evidence')

    def test_invalid_version_time_and_unavailable_store_fail_closed(self):
        for version, now in ((True, 102), (2, float('nan')), (0, 102)):
            self.assertEqual(self.observe(revision=version, now=now)['state'], 'invalid_offer')
        self.ping()
        with sqlite3.connect(self.bus.path) as db:
            db.execute('DROP TABLE live_events')
        self.assertEqual(self.observe()['state'], 'unavailable')
