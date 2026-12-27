import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))


class ContactResolutionContract(unittest.TestCase):
    def resolve(self, rows, *, owner="owner-a", entity="entity-1"):
        self.assertIsNotNone(importlib.util.find_spec("verified_contact_contract"),
                             "contact resolution contract is missing")
        from verified_contact_contract import resolve_contact
        return resolve_contact(rows, owner=owner, entity=entity)

    def row(self, *, address="person@alpha.example", **changes):
        row = dict(owner="owner-a", entity="entity-1", address=address,
                   source_id="source-1", evidence_id="ev-1", verified=True)
        row.update(changes)
        return row

    def test_one_verified_contact_retains_provenance(self):
        row = self.row()
        original = row.copy()
        self.assertEqual(self.resolve([row]), {
            "state": "resolved", "address": "person@alpha.example",
            "evidence": [{"source_id": "source-1", "evidence_id": "ev-1"}],
        })
        self.assertEqual(row, original)

    def test_unverified_and_absent_evidence_does_not_invent_address(self):
        for rows in ([], [self.row(verified=False)], [self.row(verified="true")],
                     [self.row(verified=1)], [self.row(verified=None)]):
            with self.subTest(rows=rows):
                self.assertEqual(self.resolve(rows), {"state": "unresolved"})

    def test_other_owner_and_entity_cannot_supply_contact(self):
        rows = [self.row(owner="owner-b"), self.row(entity="entity-2")]
        self.assertEqual(self.resolve(rows), {"state": "unresolved"})
        self.assertEqual(self.resolve(rows + [self.row()]), self.resolve([self.row()]))

    def test_duplicate_evidence_is_idempotent(self):
        self.assertEqual(self.resolve([self.row(), self.row()]), self.resolve([self.row()]))

    def test_agreeing_sources_have_order_independent_provenance(self):
        one = self.row()
        two = self.row(source_id="source-2", evidence_id="ev-2")
        expected = {"state": "resolved", "address": "person@alpha.example",
                    "evidence": [{"source_id": "source-1", "evidence_id": "ev-1"},
                                 {"source_id": "source-2", "evidence_id": "ev-2"}]}
        self.assertEqual(self.resolve([two, one]), expected)
        self.assertEqual(self.resolve([one, two]), expected)

    def test_conflicting_verified_addresses_are_ambiguous_without_leakage(self):
        other = self.row(address="someone@beta.example", source_id="source-2",
                         evidence_id="ev-2")
        self.assertEqual(self.resolve([self.row(), other]), {"state": "ambiguous"})
        self.assertEqual(self.resolve([other, self.row()]), {"state": "ambiguous"})

    def test_conflicting_same_evidence_id_is_ambiguous(self):
        for other in (self.row(address="someone@beta.example"),
                      self.row(source_id="source-2")):
            with self.subTest(other=other):
                self.assertEqual(self.resolve([self.row(), other]), {"state": "ambiguous"})

    def test_invalid_verified_address_poisoning_is_fail_closed(self):
        for value in ("person@alpha.example\r\nBcc: other@beta.example", " person@alpha.example",
                      "Person <person@alpha.example>", "person@alpha", "person@alpha..example",
                      "person@-alpha.example", "p..erson@alpha.example", "pérson@alpha.example",
                      "person@@alpha.example", "person@alpha.example\u200b", None, 1):
            with self.subTest(value=value):
                bad = self.row(address=value, evidence_id="ev-2")
                self.assertEqual(self.resolve([bad]), {"state": "invalid_evidence"})
                self.assertEqual(self.resolve([self.row(), bad]), {"state": "invalid_evidence"})

    def test_invalid_source_and_evidence_id_are_not_accepted(self):
        for row in (self.row(source_id=""), self.row(source_id="src 1"),
                    self.row(evidence_id=" ev-1"), self.row(evidence_id=1),
                    self.row(evidence_id="ev\u200b1")):
            with self.subTest(row=row):
                self.assertEqual(self.resolve([row]), {"state": "invalid_evidence"})

    def test_opaque_request_keys_cannot_be_blank_or_aliases(self):
        for owner, entity in (("", "entity-1"), ("owner-a ", "entity-1"),
                              ("owner-a", "entity 1"), ("owner-a", "e\u0301")):
            with self.subTest(owner=owner, entity=entity), self.assertRaises(ValueError):
                self.resolve([], owner=owner, entity=entity)

    def test_unsupported_metadata_on_verified_record_is_fail_closed(self):
        self.assertEqual(self.resolve([self.row(recipients=["someone@beta.example"])]),
                         {"state": "invalid_evidence"})

    def test_non_snapshot_input_is_rejected(self):
        for value in (None, {"verified": True}, "bad"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.resolve(value)

    def test_malformed_verified_identity_cannot_hide_conflicting_evidence(self):
        for row in (self.row(owner="owner-a "), self.row(entity="entity 1"),
                    self.row(entity="e\u0301"), self.row(owner=None)):
            with self.subTest(row=row):
                self.assertEqual(self.resolve([self.row(), row]), {"state": "invalid_evidence"})

    def test_nonrecord_inside_snapshot_fails_closed(self):
        self.assertEqual(self.resolve([self.row(), None]), {"state": "invalid_evidence"})

    def test_conservative_public_tld_syntax(self):
        for value in ("person@alpha.x", "person@alpha.1a", "person@alpha.a-b",
                      "person@alpha.xn--", "person@alpha.xn---a"):
            with self.subTest(value=value):
                self.assertEqual(self.resolve([self.row(address=value)]), {"state": "invalid_evidence"})
        for value in ("person@alpha.kr", "person@alpha.example", "person@alpha.xn--p1ai"):
            with self.subTest(value=value):
                self.assertEqual(self.resolve([self.row(address=value)])["state"], "resolved")

    def test_reject_subclass_values_before_comparison(self):
        class EvilStr(str):
            def __eq__(self, other):
                return True
            def __ne__(self, other):
                return False
            __hash__ = str.__hash__
        for field, value in (("owner", EvilStr("owner-evil")), ("entity", EvilStr("entity-evil")),
                             ("source_id", EvilStr("source-1")), ("evidence_id", EvilStr("ev-1")),
                             ("address", EvilStr("person@alpha.example"))):
            with self.subTest(field=field):
                self.assertEqual(self.resolve([self.row(**{field: value})]), {"state": "invalid_evidence"})
        with self.assertRaises(ValueError):
            self.resolve([], owner=EvilStr("owner-a"))

    def test_reject_custom_containers_and_mapping_keys(self):
        class EvilList(list): pass
        class EvilTuple(tuple): pass
        class EvilDict(dict):
            def get(self, *args):
                return True
        class EvilKey(str): pass
        for rows in (EvilList([self.row()]), EvilTuple([self.row()])):
            with self.subTest(rows=type(rows)), self.assertRaises(ValueError):
                self.resolve(rows)
        self.assertEqual(self.resolve([EvilDict(self.row())]), {"state": "invalid_evidence"})
        row = {EvilKey(k): v for k, v in self.row().items()}
        self.assertEqual(self.resolve([row]), {"state": "invalid_evidence"})
