import json,unittest
from multi_runner import parse_openai_output,bounded_text
class MultiRunnerTests(unittest.TestCase):
 def test_no_cost_and_expected_completion(self):
  raw='\n'.join(json.dumps(e) for e in [{"type":"step_start"},{"type":"text","part":{"text":"answer"}},{"type":"step_finish","part":{"reason":"stop","cost":0}}])
  self.assertEqual(parse_openai_output(raw),"answer")
 def test_cost_and_tools_fail_closed(self):
  for bad in [{"type":"step_finish","part":{"reason":"stop","cost":1}},{"type":"tool_use","part":{"tool":"shell"}},{"type":"error"}]:
   raw='\n'.join(json.dumps(e) for e in [{"type":"text","part":{"text":"answer"}},bad])
   with self.assertRaises(ValueError):parse_openai_output(raw)
 def test_bounded_korean(self):
  self.assertLessEqual(len(bounded_text("가"*10000).encode()),7000)
