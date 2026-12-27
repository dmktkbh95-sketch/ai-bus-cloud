from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from conversation_style_contract import explicit_conversation_style


class ConversationStyleContract(unittest.TestCase):
    def test_preserves_explicit_nonempty_user_choice(self):
        self.assertEqual(explicit_conversation_style("  natural and brief ", "formal"),
                         "natural and brief")
        self.assertEqual(explicit_conversation_style("호칭을 자연스럽게", "neutral"),
                         "호칭을 자연스럽게")

    def test_unset_or_nontext_choice_keeps_existing_preference(self):
        for value in (None, {}, "   ", True):
            self.assertEqual(explicit_conversation_style(value, "existing"), "existing")


    def test_exact_plain_string_before_method_invocation(self):
        class BadStr(str):
            def strip(self):
                raise AssertionError("untrusted method")
        current = object()
        self.assertIs(explicit_conversation_style(BadStr("x"), current), current)
        self.assertIs(explicit_conversation_style("\u3000", current), current)
        self.assertEqual(explicit_conversation_style("  a  b\n\u1100\u1161\u200d  ", None), "a  b\n\u1100\u1161\u200d")
