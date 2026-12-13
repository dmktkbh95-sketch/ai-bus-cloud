import unittest
from unittest.mock import patch
from datetime import datetime, timezone

import providers
from probe_payload import prepare_probe, SYSTEM, PROMPT

NOW = datetime(2026, 12, 13, 1, tzinfo=timezone.utc)


def record(provider="openrouter", model=None, **changes):
    result = dict(provider=provider, model=model or providers.DEFAULT_MODEL.get(provider, "example"),
                  verified_at="2026-12-13T00:00:00+00:00", expires_at="2026-12-13T02:00:00+00:00",
                  remaining_calls=1, hard_free_cap=True, paid_fallback_disabled=True, synthetic_only=True)
    result.update(changes)
    return result


class ProbePayloadTests(unittest.TestCase):
    def test_openrouter_fixed_synthetic_payload(self):
        with patch.object(providers, "chat", side_effect=AssertionError("no network")), patch.object(providers, "_post_json", side_effect=AssertionError("no network")):
            result = prepare_probe(record(), now=NOW)
        self.assertEqual(result["status"], "synthetic_payload_prepared")
        self.assertFalse(result["execution_authorized"])
        payload = result["payload"]
        self.assertEqual(payload["messages"], [{"role": "system", "content": SYSTEM}, {"role": "user", "content": PROMPT}])
        self.assertEqual(payload["max_tokens"], 8)
        self.assertEqual(payload["provider"]["max_price"], {"prompt": 0, "completion": 0})
        self.assertFalse(payload["provider"]["allow_fallbacks"])

    def test_gemini_uses_existing_wire_format(self):
        result = prepare_probe(record("gemini"), now=NOW)
        self.assertEqual(result["status"], "synthetic_payload_prepared")
        self.assertEqual(result["payload"]["generationConfig"]["maxOutputTokens"], 8)
        self.assertEqual(result["payload"]["contents"], [{"role": "user", "parts": [{"text": PROMPT}]}])
        self.assertFalse(result["execution_authorized"])

    def test_unknown_free_model_is_denied(self):
        result = prepare_probe(record(model="unknown:free"), now=NOW)
        self.assertEqual(result, {"status": "model_not_allowlisted", "execution_authorized": False})

    def test_paid_model_is_denied(self):
        self.assertEqual(prepare_probe(record(model="paid/model"), now=NOW)["status"], "model_not_allowlisted")

    def test_cloudflare_is_not_misrepresented_as_implemented(self):
        self.assertEqual(prepare_probe(record("cloudflare", "@cf/meta/example"), now=NOW)["status"], "router_adapter_missing")

    def test_stale_evidence_has_no_payload(self):
        result = prepare_probe(record(expires_at=NOW.isoformat()), now=NOW)
        self.assertEqual(result, {"status": "stale_or_invalid_window", "execution_authorized": False})

    def test_zero_quota_has_no_payload(self):
        self.assertEqual(prepare_probe(record(remaining_calls=0), now=NOW)["status"], "quota_exhausted")

    def test_unsafe_policy_has_no_payload(self):
        self.assertEqual(prepare_probe(record(hard_free_cap=False), now=NOW)["status"], "unsafe_policy")


if __name__ == "__main__":
    unittest.main()
