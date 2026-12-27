"""Mac model capacity regressions; mock transport only, no model calls."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from haru_mac_development import mac_ollama_request, _mac_request_budget
from budgeted_model_patch import ModelOutputRejected


class MacAdaptiveBudgetTests(unittest.TestCase):
    def messages(self, source):
        return [{"role":"system","content":"return full replacements"},
                {"role":"user","content":json.dumps({"task":{"text":"Preserve policy.\nImplementation constraints: add code"},
                                                     "source":{"a.py":source}})}]

    def test_code_generation_uses_full_existing_output_allowance(self):
        messages=self.messages("x = 1\n")
        with patch("haru_mac_development.ollama_request",return_value="{}") as transport:
            mac_ollama_request("local",messages,{"type":"object"},4096,240)
        args=transport.call_args
        self.assertEqual(args.args[3],4096)
        self.assertEqual(args.args[4],225)
        self.assertGreaterEqual(args.kwargs["options"]["num_ctx"],8192)
        self.assertIn("Preserve policy.",args.args[1][-1]["content"])

    def test_compact_edit_instructions_survive_mac_rewrite(self):
        messages = self.messages("x = 1\n")
        context = json.loads(messages[-1]["content"])
        context["edit_format"] = "search_replace"
        messages[-1]["content"] = json.dumps(context)
        messages[0]["content"] = "Return exact search/replace blocks"
        with patch("haru_mac_development.ollama_request", return_value="{}") as transport:
            mac_ollama_request("local", messages, {"type": "object"}, 4096, 240)
        self.assertEqual(transport.call_args.args[1], messages)

    def test_larger_source_selects_larger_context(self):
        short=_mac_request_budget(self.messages("x"),{},1024,code_generation=True)
        longer=_mac_request_budget(self.messages("x"*5000),{},1024,code_generation=True)
        self.assertGreater(longer[1],short[1])

    def test_oversize_blocks_before_transport(self):
        with patch("haru_mac_development.ollama_request") as transport:
            with self.assertRaisesRegex(ModelOutputRejected,"mac_context_limit_exceeded"):
                mac_ollama_request("local",self.messages("x"*20000),{},4096,240)
            transport.assert_not_called()

    def test_review_remains_small_output(self):
        messages=[{"role":"user","content":json.dumps({"diff":"fixture"})}]
        with patch("haru_mac_development.ollama_request",return_value="{}") as transport:
            mac_ollama_request("review",messages,{},64,90)
        self.assertEqual(transport.call_args.args[3],64)

    def test_timeout_does_not_retry_here(self):
        with patch("haru_mac_development.ollama_request",side_effect=TimeoutError) as transport:
            with self.assertRaisesRegex(ModelOutputRejected,"mac_local_model_timeout"):
                mac_ollama_request("local",self.messages("x"),{},1024,240)
            transport.assert_called_once()

if __name__=="__main__":
    unittest.main()
