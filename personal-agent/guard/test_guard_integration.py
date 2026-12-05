import json
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock

from guarded_dispatch import guarded_dispatch, TrustedContext
from split_audit import audit_split, compile_aliases, normalize_skeleton

ENTITIES = {"hospital": ["별빛병원", "햇살병원"], "person": ["김별빛", "이햇살"],
            "place": ["가상성수공원", "가상두루공원"]}
READY = TrustedContext(condition_ok=True, has_evidence=True, abstain_prob=0.1,
                       calibrated_threshold=0.5, allow_auto_read=True)


def raw(intent="memo_search", slots=None, need_confirm=False):
    return json.dumps({"intent": intent, "slots": {"query": "합성 메모"} if slots is None else slots,
                       "need_confirm": need_confirm, "abstain_reason": None})


class DispatchTest(TestCase):
    def setUp(self):
        self.read = Mock(return_value=["합성 메모"])

    def assertAbstain(self, proposal, flags=READY):
        decision, payload = guarded_dispatch(proposal, flags, local_memo_read=self.read)
        self.assertEqual(decision.action, "abstain")
        self.assertIsNone(payload)
        self.read.assert_not_called()

    def test_only_calibrated_grounded_opt_in_read(self):
        decision, payload = guarded_dispatch(raw(), READY, local_memo_read=self.read)
        self.assertEqual((decision.action, payload), ("execute", ["합성 메모"]))
        self.read.assert_called_once_with("합성 메모")

    def test_untuned_probability_defaults_to_no_action(self):
        self.assertAbstain(raw(), TrustedContext(condition_ok=True, has_evidence=True, abstain_prob=0.1))

    def test_unresolved_condition_supersedes_proposal(self):
        self.assertAbstain(raw(), replace(READY, condition_ok=False))

    def test_model_cannot_supply_trust_flags(self):
        altered = json.loads(raw()); altered["has_evidence"] = True
        self.assertAbstain(json.dumps(altered))
        self.assertAbstain(raw(), {"condition_ok": True, "has_evidence": True})
        self.assertAbstain(raw(), replace(READY, has_evidence=1))

    def test_no_grounding_no_handler_call(self):
        self.assertAbstain(raw(), replace(READY, has_evidence=False))

    def test_nonfinite_malformed_or_missing_confidence(self):
        for p in (None, "0.1", True, float("nan"), float("inf"), -1, 1.1, 0.5):
            with self.subTest(p=p):
                self.assertAbstain(raw(), replace(READY, abstain_prob=p))

    def test_disabled_auto_read_and_no_handler(self):
        self.assertAbstain(raw(), replace(READY, allow_auto_read=False))
        self.assertEqual(guarded_dispatch(raw(), READY)[0].action, "abstain")

    def test_write_and_external_can_only_confirm_even_when_model_says_execute(self):
        proposals = [
            raw("schedule_create", {"title":"합성 일정","datetime":"2026-12-06T12:00:00+09:00"}),
            raw("schedule_cancel", {"target":"합성 일정"}),
            raw("external_send", {"recipient":"합성 상대","body":"합성 본문"}),
        ]
        for proposal in proposals:
            self.assertEqual(guarded_dispatch(proposal, READY, local_memo_read=self.read)[0].action, "confirm")
        self.read.assert_not_called()

    def test_bad_slot_duplicate_key_and_unknown_intent(self):
        for proposal in ("plain text", raw(slots={"query":["합성"]}), raw(slots={"query": "x", "arg": "y"}),
                         raw(slots={}), raw("unknown", {}), raw("abstain", {}),
                         raw("schedule_create", {"title":"합성","datetime":"내일"}),
                         raw().replace('"slots": {', '"intent": "external_send", "slots": {')):
            with self.subTest(proposal=proposal):
                self.assertAbstain(proposal)


class SplitTest(TestCase):
    def test_masks_all_categories_and_delimiters(self):
        a = compile_aliases(ENTITIES)
        text = normalize_skeleton("내일 오후 3시 김별빛에게 별빛병원에서 가상성수공원으로 이동 안내", a)
        self.assertEqual(text, "<DATE> <TIME> <PERSON>에게 <HOSPITAL>에서 <PLACE>으로 이동 안내")

    def test_changed_proper_names_still_leak(self):
        r = audit_split(["별빛병원에서 김별빛과 가상성수공원 이동"],
                        ["햇살병원에서 이햇살과 가상두루공원 이동", "숫자 합 비교"], ENTITIES)
        self.assertEqual(r["exact_skeleton_overlap"], 0.5)
        self.assertEqual(r["leaked_row_numbers"], [1])
        self.assertFalse(r["passed"])

    def test_zero_overlap_is_only_pass_and_empty_is_not_pass(self):
        self.assertTrue(audit_split(["가상성수공원 방문"], ["별빛병원 안내"], ENTITIES)["passed"])
        self.assertFalse(audit_split([], ["별빛병원 안내"], ENTITIES)["passed"])
        self.assertFalse(audit_split(["가상성수공원 방문"], [], ENTITIES)["passed"])

    def test_alias_prefix_does_not_hide_longer_unregistered_names(self):
        a = compile_aliases(ENTITIES)
        self.assertNotIn("<PERSON>", normalize_skeleton("김별빛나에게 안내", a))
