"""Offline regression for malformed local provider NDJSON frames."""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import providers


def mocked_stream(records):
    response = io.BytesIO(b''.join(json.dumps(item).encode() + b'\n' for item in records))
    with patch.object(providers, 'choose', return_value=('ollama', 'fixture')), \
         patch.object(providers, 'build_payload', return_value={}), \
         patch.object(providers, 'ollama_host', return_value='http://127.0.0.1:11434'), \
         patch.object(providers, '_open_stream', return_value=response):
        events = []
        error = None
        try:
            for event in providers.stream_chat({}):
                events.append(event)
        except Exception as exc:
            error = exc
    return events, error, response.closed


class OllamaStreamShape(unittest.TestCase):
    def test_malformed_payload_cannot_be_completed(self):
        for item in [
            {'message': 'bad'}, {'message': [1]}, {'message': 0},
            {'message': {'content': 123}}, {'message': {'content': []}},
            {'message': {'content': False}}, {'message': {'content': {'bad': 1}}},
        ]:
            with self.subTest(item=item):
                events, error, closed = mocked_stream([
                    {'message': {'content': 'prior'}, 'done': False},
                    dict(item, done=True),
                ])
                self.assertIsInstance(error, providers.ProviderError)
                self.assertEqual(error.code, providers.STREAM_INCOMPLETE_CODE)
                self.assertEqual(events[1:], [('delta', 'prior')])
                self.assertTrue(closed)

    def test_valid_frames_and_missing_message_on_completion(self):
        events, error, closed = mocked_stream([
            {'message': {'content': 'hello'}, 'done': False},
            {'message': {'content': ' world'}, 'done': False},
            {'done': True, 'prompt_eval_count': 3, 'eval_count': 2},
        ])
        self.assertIsNone(error)
        self.assertEqual(events[1:3], [('delta', 'hello'), ('delta', ' world')])
        self.assertEqual(events[-1], ('done', {'usage': {'input': 3, 'output': 2}}))
        self.assertTrue(closed)


if __name__ == '__main__':
    unittest.main()
