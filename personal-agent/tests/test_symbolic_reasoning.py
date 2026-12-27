"""Synthetic symbolic contracts, not a natural-language model benchmark."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reasoning.logic_ir import Atom, Rule, infer, MAX_FACTS


class ReasoningContract(unittest.TestCase):
    def test_sixteen_condition_pairs(self):
        # Eight distinct entities, two rule polarities, two premise states.
        # A missing premise never proves the opposite of a consequent.
        for entity in ("pump", "archive", "sensor", "lamp", "queue",
                       "worker", "index", "cache"):
            p = Atom("ready", entity)
            for negated in (False, True):
                q = Atom("available", entity, negated)
                rule = Rule((p,), q)
                with self.subTest(entity=entity, polarity=negated, premise=True):
                    self.assertEqual(infer((p,), (rule,), q).verdict, "entailed")
                with self.subTest(entity=entity, polarity=negated, premise=False):
                    self.assertEqual(infer((p.opposite(),), (rule,), q).verdict, "unknown")

    def test_negative_consequent_is_not_a_failed_inference(self):
        p = Atom("enabled", "sample")
        q = Atom("running", "sample", True)
        r = Rule((p,), q)
        self.assertEqual(infer((p,), (r,), q).verdict, "entailed")
        self.assertEqual(infer((p,), (r,), q.opposite()).verdict, "contradicted")

    def test_no_inverse_inference_or_contraposition(self):
        p, q = Atom("enabled", "sample"), Atom("running", "sample")
        r = Rule((p,), q)
        self.assertEqual(infer((q,), (r,), p).verdict, "unknown")
        self.assertEqual(infer((q.opposite(),), (r,), p.opposite()).verdict, "unknown")

    def test_multi_hop_and_conjunction_proof(self):
        a, b, c, d = (Atom(x, "sample") for x in ("a", "b", "c", "d"))
        rules = (Rule((b, c), d), Rule((a,), b))
        result = infer((a, c), rules, d)
        self.assertEqual(result.verdict, "entailed")
        self.assertEqual(set(result.proof), {"fact:0", "fact:1", "rule:0", "rule:1"})
        self.assertEqual(infer((a,), rules, d).verdict, "unknown")

    def test_unrelated_entity_and_predicate_do_not_match(self):
        a, b = Atom("ready", "one"), Atom("done", "one")
        rule = Rule((a,), b)
        for other in (Atom("ready", "two"), Atom("enabled", "one")):
            self.assertEqual(infer((other,), (rule,), b).verdict, "unknown")

    def test_unrelated_opposite_polarity_is_not_a_conflict(self):
        p = Atom("ready", "sample")
        a, b = Atom("running", "sample"), Atom("locked", "sample", True)
        rules = (Rule((p,), a), Rule((p,), b))
        self.assertEqual(infer((p,), rules, a).verdict, "entailed")
        self.assertEqual(infer((p,), rules, b).verdict, "entailed")

    def test_direct_and_late_conflicts_abstain(self):
        a, b, c = (Atom(x, "sample") for x in ("a", "b", "c"))
        self.assertEqual(infer((a, a.opposite()), (), b).reason, "conflicting_facts")
        rules = (Rule((a,), b), Rule((b,), c), Rule((c,), b.opposite()))
        result = infer((a,), rules, c)
        self.assertEqual((result.verdict, result.reason, result.proof),
                         ("unknown", "conflicting_derivations", ()))

    def test_cycles_without_seed_do_not_create_evidence(self):
        a, b = Atom("a", "sample"), Atom("b", "sample")
        rules = (Rule((a,), b), Rule((b,), a))
        self.assertEqual(infer((), rules, b).verdict, "unknown")
        self.assertEqual(infer((a,), rules, b).verdict, "entailed")

    def test_reject_invalid_input(self):
        a = Atom("a", "sample")
        for constructor in (lambda: Atom("a", "sample", 1),
                            lambda: Atom("", "sample"),
                            lambda: Rule((), a),
                            lambda: Rule((a, a), a),
                            lambda: Rule((a, a.opposite()), a),
                            lambda: infer((a,) * (MAX_FACTS + 1), (), a),
                            lambda: infer([a], (), a)):
            with self.subTest(constructor=constructor), self.assertRaises(ValueError):
                constructor()


if __name__ == "__main__":
    unittest.main()
