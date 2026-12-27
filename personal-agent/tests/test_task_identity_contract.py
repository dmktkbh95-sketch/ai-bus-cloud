import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from task_identity_contract import task_identity


class TaskIdentityContract(unittest.TestCase):
    def test_equivalent_text_has_one_identity(self):
        digest = task_identity(" Review   Queue\n")
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertEqual(digest, task_identity("review queue"))
        self.assertNotEqual(digest, task_identity("rebuild queue"))

    def test_blank_and_non_text_are_rejected(self):
        for value in (" ", "", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                task_identity(value)


class VerifiedOriginContract(unittest.TestCase):
    def choose(self, rows, *, owner="owner-a", namespaces=None):
        import task_identity_contract as contract
        fn = getattr(contract, "unique_task_indices", None)
        self.assertTrue(callable(fn), "verified source identity contract is missing")
        return fn(rows, owner=owner, namespaces=namespaces if namespaces is not None else
                  {"telegram": "source-a", "drive": "source-a", "web": "source-b"})

    def row(self, channel="telegram", external_id="id-1", text="Review Queue", owner="owner-a", **extra):
        return dict(owner=owner, channel=channel, external_id=external_id, text=text, **extra)

    def test_verified_cross_channel_same_identity_is_one(self):
        rows = [self.row(), self.row(channel="drive", namespace="forged"), self.row(channel="web")]
        before = [dict(row) for row in rows]
        self.assertEqual(self.choose(rows), [0, 2])
        self.assertEqual(rows, before)

    def test_equal_text_never_merges_distinct_external_ids(self):
        self.assertEqual(self.choose([self.row(), self.row(external_id="id-2")]), [0, 1])

    def test_conflicting_payload_for_same_identity_fails_closed(self):
        for text in ("review queue", "Review  Queue", "Review Queue!", "Another task"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.choose([self.row(), self.row(channel="drive", text=text)])

    def test_wrong_owner_and_untrusted_channel_fail_closed(self):
        for row in (self.row(owner="owner-b"), self.row(channel="unknown", namespace="source-a")):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.choose([self.row(), row])

    def test_invalid_ids_and_payload_fail_closed(self):
        for row in (self.row(external_id=""), self.row(external_id=" id-1"),
                    self.row(external_id="id\u200b-1"), self.row(external_id=1),
                    self.row(text="  "), self.row(text=None)):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.choose([row])

    def test_owner_and_namespace_are_exact_and_trusted(self):
        self.assertEqual(self.choose([], owner="Owner-A"), [])
        for owner, namespaces in (("owner-a ", {"telegram":"source-a"}),
                ("owner-a", {"telegram":" source-a"}), ("owner-a", [])):
            with self.subTest(owner=owner, namespaces=namespaces), self.assertRaises(ValueError):
                self.choose([self.row()], owner=owner, namespaces=namespaces)


    def test_noncanonical_identifier_rejected_not_silently_merged(self):
        import unicodedata
        nfc = "태스크-1"
        nfd = unicodedata.normalize("NFD", nfc)
        for bad in (nfd, "id 1", "id\u00a01", "id\t1"):
            with self.subTest(identifier=bad), self.assertRaises(ValueError):
                self.choose([self.row(external_id=nfc), self.row(external_id=bad, text="other")])
        self.assertEqual(self.choose([self.row(external_id=nfc), self.row(external_id=nfc)]), [0])

    def test_unused_bad_namespace_is_not_ignored(self):
        for bad in ({"telegram":"source-a", "web":" source-b"},
                    {"telegram":"source-a", "web":123},
                    {"telegram":"source-a", "":"source-b"}):
            with self.subTest(namespaces=bad), self.assertRaises(ValueError):
                self.choose([self.row()], namespaces=bad)

    def test_behavior_bearing_metadata_is_not_silently_dropped(self):
        with self.assertRaises(ValueError):
            self.choose([self.row(priority=1), self.row(priority=2)])
