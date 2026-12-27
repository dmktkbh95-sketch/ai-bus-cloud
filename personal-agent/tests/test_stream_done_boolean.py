"""스트림 완료 신호는 JSON 불리언 true만 인정한다 (보류 #12 선별 포팅).

staging 구현(providers.stream_chat)은 이미 `done is True`로 엄격하지만,
smoke는 done 없음/False/True만 덮는다. Ollama 호환 서버가 문자열 "false"나
숫자 1 같은 truthy 비불리언을 보내고 스트림을 닫으면 부분 응답이 완료로
저장될 수 있어, 그 회귀를 여기서 고정한다. 합성 NDJSON만 사용한다.
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

SERVER = Path(__file__).resolve().parents[1] / "server"
sys.path.insert(0, str(SERVER))
import providers  # noqa: E402

CTX = {"system": "s", "messages": [{"role": "user", "content": "x"}],
       "memories": [], "persona": {"id": "default", "version": 1}}


class FakeStream:
    def __init__(self, items):
        self.lines = [(json.dumps(item, ensure_ascii=False) + "\n").encode()
                      for item in items]
        self.consumed = 0

    def __iter__(self):
        for line in self.lines:
            self.consumed += 1
            yield line

    def close(self):
        pass


def run_stream(items):
    stream = FakeStream(items)
    events = []
    with mock.patch.object(providers, "_open_stream", lambda *a, **k: stream):
        try:
            for kind, data in providers.stream_chat(CTX, provider="ollama"):
                events.append((kind, data))
        except providers.ProviderError as err:
            return events, err, stream
    return events, None, stream


class StreamDoneBooleanTests(unittest.TestCase):
    def test_truthy_non_boolean_done_is_not_completion(self):
        for marker in ("false", "true", 1, [True], {"done": True}):
            with self.subTest(marker=repr(marker)):
                events, err, _ = run_stream([
                    {"message": {"role": "assistant", "content": "부분 응답"},
                     "done": marker},
                ])
                self.assertIsNotNone(err)
                self.assertEqual(err.code, providers.STREAM_INCOMPLETE_CODE)
                self.assertNotIn("done", [kind for kind, _ in events])
                self.assertEqual(getattr(err, "partial_chunks", None), 1)

    def test_boolean_true_done_completes_and_stops_reading(self):
        events, err, stream = run_stream([
            {"message": {"role": "assistant", "content": "완성"}, "done": False},
            {"message": {"role": "assistant", "content": ""}, "done": True,
             "prompt_eval_count": 3, "eval_count": 2},
            {"message": {"role": "assistant", "content": "무시"}, "done": False},
        ])
        self.assertIsNone(err)
        self.assertEqual([kind for kind, _ in events], ["meta", "delta", "done"])
        self.assertEqual(events[-1][1], {"usage": {"input": 3, "output": 2}})
        self.assertEqual(stream.consumed, 2)

    def test_non_boolean_then_boolean_true_still_completes(self):
        events, err, _ = run_stream([
            {"message": {"role": "assistant", "content": "조각"}, "done": "false"},
            {"message": {"role": "assistant", "content": ""}, "done": True},
        ])
        self.assertIsNone(err)
        self.assertEqual([kind for kind, _ in events], ["meta", "delta", "done"])


if __name__ == "__main__":
    unittest.main()
