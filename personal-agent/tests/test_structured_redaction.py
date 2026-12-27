"""Synthetic tests: public fields and values must come from a reviewed policy."""
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import structured_redaction as redaction


class Redaction(unittest.TestCase):
    def setUp(self):
        self.policy = {'stage': ('ready', 'reviewed'), 'count_bucket': (0, 10, 20)}
        self.record = {'stage': 'ready', 'count_bucket': 10,
                       'person': 'fixture-private', 'details': {'token': 'fixture-secret'}}

    def test_only_approved_fields_and_values_cross_boundary(self):
        result = redaction.project(self.record, self.policy)
        self.assertEqual(json.loads(result), {'stage': 'ready', 'count_bucket': 10})
        self.assertNotIn(b'fixture', result)
        self.assertTrue(redaction.verify(result, self.record, self.policy))
        self.assertFalse(redaction.verify(result + b' ', self.record, self.policy))
        self.assertFalse(redaction.verify(b'{"stage":"ready","person":"fixture-private"}', self.record, self.policy))

    def test_unapproved_values_return_no_artifact(self):
        for value in ['fixture-secret', {'hidden': 'fixture-secret'}, ['ready'], None, True]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, '^unapproved_value$'):
                redaction.project({**self.record, 'stage': value}, self.policy)
        with self.assertRaisesRegex(ValueError, '^unapproved_value$'):
            redaction.project({**self.record, 'count_bucket': False}, self.policy)
        self.assertFalse(redaction.verify(b'{}', {**self.record, 'stage': 'fixture-secret'}, self.policy))

    def test_missing_required_public_field_fails_closed(self):
        with self.assertRaisesRegex(ValueError, '^missing_public_field$'):
            redaction.project({'stage': 'ready', 'private': 'fixture-private'}, self.policy)

    def test_policy_must_be_explicit_flat_and_nonempty(self):
        for policy in [{}, {'stage': 'ready'}, {'stage': ()}, {'stage': ({'nested': 1},)},
                       {'bad key': ('ready',)}, {'stage': (1.0,)}, {'stage': (None,)}]:
            with self.subTest(policy=policy), self.assertRaisesRegex(ValueError, '^invalid_policy$'):
                redaction.project(self.record, policy)
        self.assertFalse(redaction.verify(b'{}', self.record, {}))
    
    def test_order_does_not_change_bytes(self):
        self.assertEqual(redaction.project(self.record, self.policy),
                         redaction.project(dict(reversed(list(self.record.items()))),
                                           dict(reversed(list(self.policy.items())))))

    def test_invisible_or_surrogate_policy_values_rejected(self):
        for value in ['ready\u200b', 'ready\n', '\ud800']:
            with self.subTest(value=repr(value)), self.assertRaisesRegex(ValueError, '^invalid_policy$'):
                redaction.project({'stage': value}, {'stage': (value,)})

if __name__ == '__main__':
    unittest.main()
