import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import command_profile_kr as profile

class CommandProfileTests(unittest.TestCase):
    def test_ordinary_commands(self):
        examples = {"계속":"continue","ㅇㅇ":"ack","아니 기존 거":"correction",
                    "중단해":"stop","몇개지":"status","다시 체크해줘":"verify",
                    "직접 실행해":"execute","자동으로 해줘":"automation",
                    "전부 연결해":"scope","기존 거 더 개선해":"revision"}
        for message, expected in examples.items():
            with self.subTest(message=message):
                self.assertIn(expected,dict(profile.hints(message)))
    def test_unseen_surface_variants(self):
        for message, expected in (("다시 확인해","verify"),("직접 조작해","execute"),
                                  ("한 시간마다","automation"),("싹 다 연결","scope")):
            self.assertIn(expected,dict(profile.hints(message)))
    def test_negation_condition_and_quote(self):
        for message in ("실행하지 마","자동으로 하지마","실행해라고 적혀 있어",
                        "가능하다면 실행해","‘실행해’라고 했어","취소하지 않아"):
            self.assertEqual(profile.hints(message),())
    def test_exact_stop_is_not_filtered_by_negation_guard(self):
        for message in ("더 하지마","더 하지 마","멈춰","취소해"):
            with self.subTest(message=message):
                self.assertEqual(tuple(dict(profile.hints(message))),("stop",))
    def test_conditional_and_quoted_minimal_pairs(self):
        for message in ("가능하면 실행해","승인되면 실행해","문제없다면 실행해",
                        "‘실행해’","『직접 실행해』","자동으로 하지 말아줘",
                        "직접 실행해도 된다고 가정","실행해도 안 돼","더 하지마라고 쓰여 있어"):
            with self.subTest(message=message):
                self.assertEqual(profile.hints(message),())
    def test_no_authority_and_no_raw_user_text(self):
        text=profile.prompt_block("ㅇㅇ")
        self.assertIn("승인·실행 권한 없음",text)
        self.assertIn("승인 토큰을 대체하지 않는다",text)
        self.assertNotIn("PRIVATE_TEST_IDENTIFIER",profile.prompt_block("PRIVATE_TEST_IDENTIFIER"))
        self.assertEqual(profile.hints(None),())
        self.assertEqual(profile.hints("실행해"*1000),())
    def test_shared_context_integration(self):
        import context
        result=context.build_context(None,"그렇게해줘",history=[])
        self.assertIn("한국어 명령 해석 보조",result["system"])
        self.assertIn("승인 토큰을 대체하지 않는다",result["system"])
        self.assertEqual(result["messages"],[{"role":"user","content":"그렇게해줘"}])

if __name__=="__main__": unittest.main()
