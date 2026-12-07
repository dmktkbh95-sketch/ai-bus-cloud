import unittest
from unittest.mock import Mock
from oss_local_services import probe, infer_fixture, request, ServiceError, MAX_BYTES

class LocalServiceTests(unittest.TestCase):
    def test_probe_shapes(self):
        for service, path, payload, expected in (
            ("Ollama","/api/tags",{"models":[]},{"model_count":0}),
            ("llama.cpp","/v1/models",{"data":[{}]},{"model_count":1}),
            ("vLLM","/v1/models",{"data":[]},{"model_count":0}),
            ("MLX-LM","/v1/models",{"data":[]},{"model_count":0}),
            ("Qdrant","/collections",{"result":{"collections":[]}},{"collection_count":0}),
            ("Open WebUI","/health",{"status":True},{"healthy":True})):
            with self.subTest(service=service):
                call=Mock(return_value=payload)
                self.assertEqual(probe(service,1234,call),expected)
                call.assert_called_once_with(1234,path)

    def test_ollama_complete(self):
        call=Mock(side_effect=[{"models":[{"name":"qwen:14b"}]},
                              {"done":True,"message":{"content":"HARU"}}])
        self.assertEqual(infer_fixture("Ollama",11434,"qwen:14b",call),
                         {"nonempty":True,"expected_word":True})
        self.assertEqual(call.call_args.args[1],"/api/chat")
        self.assertIs(call.call_args.args[2]["stream"],False)

    def test_no_remote_or_unlisted_model(self):
        for model, rows in [("unknown",[]),("test",[{"name":"test","remote_host":"x"}])]:
            call=Mock(return_value={"models":rows})
            with self.assertRaises(ServiceError):
                infer_fixture("Ollama",11434,model,call)
            self.assertEqual(call.call_count,1)
        call=Mock()
        with self.assertRaises(ServiceError):
            infer_fixture("Ollama",11434,"qwen-cloud",call)
        call.assert_not_called()

    def test_completion_requires_boolean_true(self):
        for done in ("true", 1, False, None):
            call=Mock(side_effect=[{"models":[{"name":"qwen"}]},
                                  {"done":done,"message":{"content":"HARU"}}])
            with self.assertRaises(ServiceError):
                infer_fixture("Ollama",11434,"qwen",call)

    def test_compatible_complete(self):
        for service in ("llama.cpp","vLLM","MLX-LM"):
            call=Mock(side_effect=[{"data":[{"id":"local"}]},
                         {"choices":[{"finish_reason":"stop","message":{"content":"HARU"}}]}])
            self.assertTrue(infer_fixture(service,8000,"local",call)["expected_word"])
            self.assertEqual(call.call_args.args[1],"/v1/chat/completions")

    def test_compatible_incomplete(self):
        call=Mock(side_effect=[{"data":[{"id":"local"}]},
                         {"choices":[{"finish_reason":"length","message":{"content":"HARU"}}]}])
        with self.assertRaises(ServiceError):
            infer_fixture("vLLM",8000,"local",call)

    def test_invalid_port(self):
        for port in (0,65536,True,"11434"):
            with self.assertRaises(ServiceError):
                request(port,"/health")

    def test_no_inference_on_other_services(self):
        call=Mock()
        with self.assertRaises(ServiceError):
            infer_fixture("Qdrant",6333,"local",call)
        call.assert_not_called()

if __name__ == "__main__":
    unittest.main()
