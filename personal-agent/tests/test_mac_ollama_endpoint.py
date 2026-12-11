import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import haru_dev_service as dev
import haru_mac_development as mac


class MacOllamaEndpointTests(unittest.TestCase):
    def test_inventory_and_inference_share_explicit_loopback_port(self):
        opener = Mock()
        opener.open.side_effect = [
            io.BytesIO(b'{"models":[{"model":"writer"},{"model":"reviewer"}]}'),
            io.BytesIO(b'{"model":"writer","done":true,"message":{"content":"{}"}}'),
        ]
        with patch.object(dev.providers, "local_opener", return_value=opener):
            route = mac.MacOllamaRuntime(port=19493, keep_alive_seconds=90, cpu_only=True)
            scheduler = Mock(author_models=("writer",), review_model="reviewer")
            self.assertEqual(dev.require_local_models(scheduler, inventory=route.inventory)
                             ["available_authors"], ["writer"])
            self.assertEqual(route.generate("writer", [{"role":"user","content":"{}"}],
                                            {"type":"object"}, 64, 10), "{}")
        tags, chat = opener.open.call_args_list
        self.assertEqual(tags.args[0], "http://127.0.0.1:19493/api/tags")
        self.assertEqual(chat.args[0].full_url, "http://127.0.0.1:19493/api/chat")
        payload = json.loads(chat.args[0].data)
        self.assertEqual(payload["keep_alive"], 90)
        self.assertEqual(payload["options"]["num_gpu"], 0)

    def test_defaults_preserve_existing_transport(self):
        route = mac.MacOllamaRuntime()
        with patch.object(mac, "ollama_request", return_value="{}") as send:
            route.generate("writer", [{"role":"user","content":"{}"}], {}, 64, 10)
        self.assertNotIn("keep_alive_seconds", send.call_args.kwargs)
        self.assertNotIn("num_gpu", send.call_args.kwargs["options"])

    def test_invalid_configuration_rejected_without_network(self):
        for port in ("https://127.0.0.1:11434", True, 0, 65536):
            with self.subTest(port=port), self.assertRaises(ValueError):
                mac.MacOllamaRuntime(port=port)
        for interval in (-1, True, 301, "30"):
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                mac.MacOllamaRuntime(keep_alive_seconds=interval)

    def test_failed_inventory_does_not_fall_back(self):
        route = mac.MacOllamaRuntime(port=19493)
        scheduler = Mock(author_models=("writer",), review_model="reviewer")
        opener = Mock()
        opener.open.side_effect = OSError()
        with patch.object(dev.providers, "local_opener", return_value=opener):
            with self.assertRaisesRegex(dev.WorkerPrerequisite, "ollama_unavailable"):
                dev.require_local_models(scheduler, inventory=route.inventory)
        opener.open.assert_called_once_with("http://127.0.0.1:19493/api/tags", timeout=5)


if __name__ == "__main__":
    unittest.main()
