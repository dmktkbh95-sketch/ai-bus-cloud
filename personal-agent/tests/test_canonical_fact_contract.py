import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from canonical_fact_contract import canonical_fact, correct_fact


class CanonicalFactContract(unittest.TestCase):
    def test_fact_has_explicit_provenance_and_positive_version(self):
        self.assertEqual(canonical_fact("temperature", 8, "fixture"),
                         {"key": "temperature", "value": 8, "source": "fixture", "version": 1})

    def test_rejects_blank_provenance_and_unsupported_value(self):
        for value, source in (({"nested": True}, "fixture"), (8, "  "), (None, "fixture")):
            with self.subTest(value=value, source=source), self.assertRaises(ValueError):
                canonical_fact("temperature", value, source)

    def test_correction_increments_version_and_keeps_the_previous_record(self):
        original = canonical_fact("temperature", 8, "fixture")
        corrected = correct_fact(original, 10, "correction")
        self.assertEqual(corrected, {"key": "temperature", "value": 10,
                                     "source": "correction", "version": 2})
        self.assertEqual(original["version"], 1)
        self.assertEqual(original["value"], 8)


class CanonicalFactDefensiveTests(unittest.TestCase):
    def test_values_and_provenance_preserved(self):
        for value in ('', 0, True, False, 1.25):
            fact = canonical_fact(' k ', value, ' source ')
            self.assertEqual(fact, {'key': ' k ', 'value': value,
                                    'source': ' source ', 'version': 1})
            self.assertIs(type(fact['value']), type(value))

    def test_nonfinite_pairs_rejected(self):
        original = canonical_fact('k', 0, 'source')
        for v in (float('nan'), float('inf'), -float('inf')):
            with self.assertRaises(ValueError):
                canonical_fact('k', v, 'source')
            with self.assertRaises(ValueError):
                correct_fact(original, v, 'source')

    def test_wrong_fields_and_types(self):
        class Forged(str):
            def strip(self):
                raise AssertionError('untrusted override')
        for key, source in ((None, 's'), (' ', 's'), ('k', ''),
                            ('k', 1), (Forged('k'), 's')):
            with self.assertRaises(ValueError):
                canonical_fact(key, True, source)

    def test_malformed_previous_and_version(self):
        good = canonical_fact('k', 0, 'source')
        for previous in (None, [], {}, dict(good, version=True),
                         dict(good, version=0), dict(good, version=-1),
                         dict(good, version=1.0), dict(good, extra='x'),
                         dict(good, source=' '), dict(good, value=float('nan'))):
            with self.assertRaises(ValueError):
                correct_fact(previous, 1, 'next')

    def test_multiple_corrections_nonmutation(self):
        first = canonical_fact('k', 0, 'initial')
        second = correct_fact(first, 1, 'update')
        third = correct_fact(second, 2, 'correction')
        self.assertEqual([r['version'] for r in (first, second, third)], [1,2,3])
        self.assertEqual([r['value'] for r in (first, second, third)], [0,1,2])
        self.assertIsNot(first, second)
        self.assertIsNot(second, third)
