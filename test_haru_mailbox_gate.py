import unittest
from haru_mailbox_gate import (classify_request, is_done, relay_line,
                          result_digest, valid_token)

T = "0123456789abcdef01234567"


def reply(result="done", **over):
    base = {"token": T, "kind": "review", "status": "ok",
            "error_code": None, "result": result}
    base.update(over)
    return base


class Gate(unittest.TestCase):
    def test_token(self):
        self.assertTrue(valid_token(T))
        for bad in ["", "ABCDEF0123456789ABCDEF01", T + "0", None, 123]:
            self.assertFalse(valid_token(bad))

    def test_ttl_probe_vs_default(self):
        self.assertEqual(classify_request(T, "probe", 1000, 1300), "ok")
        self.assertEqual(classify_request(T, "probe", 1000, 1301), "expired")
        self.assertEqual(classify_request(T, "review", 1000, 1900), "ok")
        self.assertEqual(classify_request(T, "review", 1000, 1901), "expired")

    def test_seen_at_fail_closed(self):
        for seen in [None, "1000", True, float("nan"), float("inf")]:
            self.assertEqual(classify_request(T, "review", seen, 1000),
                             "expired")
        self.assertEqual(classify_request(T, "review", 2000, 1000), "expired")

    def test_execution_kind_rejected(self):
        self.assertEqual(classify_request(T, "execute", 0, 0), "invalid_kind")
        self.assertFalse(is_done(T, "execute",
                                 {"token": T, "kind": "execute",
                                  "status": "ok", "error_code": None,
                                  "result": "x"},
                                 result_digest("x")))

    def test_done_gate(self):
        good = reply()
        digest = result_digest("done")
        self.assertTrue(is_done(T, "review", good, digest))
        for mut in [{"token": "f" * 24}, {"kind": "probe"},
                    {"status": "blocked"}, {"error_code": "expired"},
                    {"result": ""}, {"result": "  "}, {"result": None}]:
            self.assertFalse(is_done(T, "review", {**good, **mut}, digest))
        self.assertFalse(is_done(T, "review", None, digest))
        self.assertFalse(is_done(T, "review", "ok", digest))

    def test_relay_line(self):
        self.assertEqual(relay_line("16:42", "Muse", T, "DONE", "review"),
                         "[16:42 | Muse | 012345 | DONE | review]")
        with self.assertRaises(ValueError):
            relay_line("16:42", "Muse", T, "RUN", "review")

    # --- result_digest binding (P0) ---

    def test_digest_substituted_result_rejected(self):
        # Investigation C: a substituted result used to pass DONE.
        expected = result_digest("done")
        self.assertFalse(is_done(T, "review", reply("forged"), expected))
        # Even when the reply carries a digest recomputed over the
        # substituted result (self-attesting), it must fail: the
        # expected digest comes from the trusted side only.
        forged = reply("forged", result_digest=result_digest("forged"))
        self.assertFalse(is_done(T, "review", forged, expected))
        # Structured result: one field swapped.
        exp2 = result_digest({"a": 1, "b": [1, 2]})
        self.assertFalse(is_done(T, "review",
                                 reply({"a": 1, "b": [1, 3]}), exp2))
        self.assertFalse(is_done(T, "review",
                                 reply({"a": 1, "b": [1, 2], "c": 0}), exp2))

    def test_digest_missing_rejected(self):
        good = reply()
        self.assertFalse(is_done(T, "review", good))          # omitted
        self.assertFalse(is_done(T, "review", good, None))
        self.assertFalse(is_done(T, "review", good, ""))
        # Reply-side digest alone never suffices without expected.
        self.assertFalse(is_done(
            T, "review", reply(result_digest=result_digest("done"))))

    def test_digest_corrupt_rejected(self):
        good = reply()
        real = result_digest("done")
        for bad in [real.upper(), real[:-1], real + "0", "z" * 64,
                    " " + real, real + "\n", 123, b"x" * 64, True]:
            self.assertFalse(is_done(T, "review", good, bad), repr(bad))
        # Well-formed but wrong digest.
        self.assertFalse(is_done(T, "review", good, "0" * 64))
        # Claimed digest in reply corrupt/mismatched -> fail-closed.
        for claimed in ["garbage", "0" * 64, 123]:
            self.assertFalse(is_done(
                T, "review", reply(result_digest=claimed), real))

    def test_digest_canonical_form(self):
        # Key order must not matter; content must.
        d1 = result_digest({"b": 2, "a": {"y": 1, "x": 2}})
        d2 = result_digest({"a": {"x": 2, "y": 1}, "b": 2})
        self.assertEqual(d1, d2)
        self.assertTrue(is_done(
            T, "review", reply({"a": {"x": 2, "y": 1}, "b": 2}), d1))
        # Type matters: "1" != 1, [1,2] != [2,1].
        self.assertNotEqual(result_digest("1"), result_digest(1))
        self.assertNotEqual(result_digest([1, 2]), result_digest([2, 1]))
        # Unicode result binds stably.
        self.assertTrue(is_done(T, "review", reply("완료"),
                                result_digest("완료")))

    def test_digest_unencodable_result_rejected(self):
        # Non-finite / non-serializable / circular results fail closed,
        # even against a well-formed expected digest.
        circular = []
        circular.append(circular)
        for bad_result in [{"v": float("nan")}, {"v": float("inf")},
                           {"v": object()}, circular]:
            self.assertIsNone(result_digest(bad_result))
            self.assertFalse(is_done(T, "review", reply(bad_result),
                                     "0" * 64))


if __name__ == "__main__":
    unittest.main()
