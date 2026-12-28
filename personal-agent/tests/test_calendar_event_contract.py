from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'server'))
from calendar_event_contract import new_event_ids

class CalendarEventContract(unittest.TestCase):
    def test_only_explicit_confirmation(self):
        events=[{'id':'a','confirmed':1},{'id':'b','confirmed':'true'},None,
                {'confirmed':True},{'id':11,'confirmed':True},{'id':'  ','confirmed':True}]
        self.assertEqual(new_event_ids(events, []), [])
    def test_stable_uniques_without_mutation(self):
        existing=['a']
        events=[{'id':x,'confirmed':True} for x in (' z ','a','z','b',' b ')]
        self.assertEqual(new_event_ids(events, existing), ['z','b'])
        self.assertEqual(existing,['a'])
        self.assertEqual(events[0]['id'],' z ')
    def test_unconfirmed_not_consumed(self):
        self.assertEqual(new_event_ids([{'id':'q'},{'id':'q','confirmed':True}],[]),['q'])


class CalendarEventDefensiveTests(unittest.TestCase):
    def test_existing_normalized_and_exact_confirmed(self):
        events = [{'id': ' a ', 'confirmed': True},
                  {'id': 'b', 'confirmed': 1},
                  {'id': ' b ', 'confirmed': True},
                  {'id': 'B', 'confirmed': True},
                  {'id': 'b', 'confirmed': True}]
        existing = (' a ', 'unused')
        self.assertEqual(new_event_ids(events, existing), ['b', 'B'])
        self.assertEqual(existing, (' a ', 'unused'))

    def test_invalid_shapes_do_not_invoke_user_methods(self):
        class Forged(dict):
            def get(self, *args):
                raise AssertionError('untrusted method')
        class ForgedText(str):
            def strip(self):
                raise AssertionError('untrusted strip')
        class ForgedList(list):
            def __iter__(self):
                raise AssertionError('untrusted iteration')
        self.assertEqual(new_event_ids(ForgedList(), []), [])
        self.assertEqual(new_event_ids([], ForgedList()), [])
        events = [Forged(id='x', confirmed=True), {'id': ForgedText('x'), 'confirmed': True},
                  {'id': 'ok', 'confirmed': True}]
        self.assertEqual(new_event_ids(events, []), ['ok'])

    def test_unconfirmed_and_blank_do_not_claim_id(self):
        self.assertEqual(new_event_ids(({'id':'a','confirmed':False},
                                        {'id':'  ','confirmed':True},
                                        {'id':'a','confirmed':True}), set()), ['a'])

    def test_bad_top_level_scope_fails_closed(self):
        self.assertEqual(new_event_ids([{'id':'x','confirmed':True}], None), [])
        self.assertEqual(new_event_ids(None, []), [])
