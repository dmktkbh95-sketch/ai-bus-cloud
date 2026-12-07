import unittest

from mt_split_audit import audit, skeleton


def row(text, template, intent="memo_search", answerable=True, slot=None):
    tags = [0] * len(text.encode("utf-8"))
    if slot:
        start = text.encode("utf-8").index(slot.encode("utf-8"))
        size = len(slot.encode("utf-8"))
        tags[start:start + size] = [7] + [8] * (size - 1)
    return {"text": text, "template": template, "intent_name": intent,
            "answerable": answerable, "slots": tags}


class AuditTests(unittest.TestCase):
    def test_same_syntax_different_template_ids_still_leaks(self):
        result = audit([row("첫 기록 찾아줘", "T1", slot="첫")],
                       [row("첫 확인해줘", "T2", slot="첫")],
                       [row("둘 기록 찾아줘", "T3", slot="둘")])
        self.assertEqual(result["overlap"]["train_test"]["skeleton_overlap_rows"], 1)
        self.assertEqual(result["overlap"]["train_test"]["family_overlap"], 0)
        self.assertFalse(result["independent_split"])

    def test_disjoint_syntax_passes(self):
        result = audit([row("첫 기록 찾아줘", "T1", slot="첫")],
                       [row("둘 알려줘", "T2", slot="둘")],
                       [row("셋 기억 검색", "T3", slot="셋")])
        self.assertTrue(result["independent_split"])
        self.assertFalse(result["evaluation_ready"])

    def test_balanced_disjoint_gate(self):
        a = [row("첫 메모 검색", "T1", answerable=True),
             row("누락된 검색", "T2", answerable=False)]
        b = [row("둘 기억 확인", "T3", answerable=True),
             row("불명확한 확인", "T4", answerable=False)]
        c = [row("셋 기록 부탁", "T5", answerable=True),
             row("근거 없는 부탁", "T6", answerable=False)]
        self.assertTrue(audit(a, b, c)["evaluation_ready"])

    def test_orphan_and_utf8_split_rejected(self):
        bad = row("한", "T")
        bad["slots"][0] = 8
        with self.assertRaisesRegex(ValueError, "orphan"):
            skeleton(bad)
        bad["slots"] = [7, 0, 0]
        with self.assertRaises(UnicodeDecodeError):
            skeleton(bad)

    def test_empty_and_unbalanced_metadata(self):
        with self.assertRaisesRegex(ValueError, "all three splits"):
            audit([], [row("둘", "T2")], [row("셋", "T3")])
        bad = row("첫", "T1")
        bad["answerable"] = 1
        with self.assertRaisesRegex(ValueError, "metadata"):
            audit([bad], [row("둘", "T2")], [row("셋", "T3")])


if __name__ == "__main__":
    unittest.main()
