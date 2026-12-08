import unittest
from model_free_transport import probe

class TransportTests(unittest.TestCase):
    row={"id":"x:free","pricing":{"prompt":"0","completion":"0"}}
    def test_default_blocked(self):
        self.assertEqual(probe(self.row,{"x:free"},"fake",reserve_free_quota=lambda *a:self.fail()),"blocked")
    def test_quota_blocked(self):
        self.assertEqual(probe(self.row,{"x:free"},"fake",approved=True,reserve_free_quota=lambda *a:False,transport=lambda *a:self.fail()),"quota_blocked")
    def test_verified(self):
        def fake(url,headers,body):
            self.assertFalse(body["provider"]["allow_fallbacks"])
            self.assertEqual(body["provider"]["max_price"],{"prompt":0,"completion":0})
            self.assertEqual(body["max_tokens"],8)
            return 200,{"model":"x:free","choices":[{"message":{"role":"assistant","content":"OK"}}]}
        self.assertEqual(probe(self.row,{"x:free"},"fake",approved=True,reserve_free_quota=lambda *a:True,transport=fake),"generation_verified")
    def test_http_success_not_enough(self):
        self.assertEqual(probe(self.row,{"x:free"},"fake",approved=True,reserve_free_quota=lambda *a:True,transport=lambda *a:(200,{})),"unverified")
    def test_rate_limit(self):
        self.assertEqual(probe(self.row,{"x:free"},"fake",approved=True,reserve_free_quota=lambda *a:True,transport=lambda *a:(429,{})),"rate_limited")


class BatchTransportTests(unittest.TestCase):
    def run_batch(self, rows, **kwargs):
        import model_free_transport as m
        if not hasattr(m, "probe_batch"):
            self.fail("parallel free-only probe_batch is not implemented")
        return m.probe_batch(rows, {"a:free", "b:free"}, "fake", **kwargs)

    def test_duplicate_and_paid_catalog_rows_do_not_generate_extra_calls(self):
        calls, reservations = [], []
        a = {"id":"a:free","pricing":{"prompt":"0","completion":"0"}}
        b = {"id":"b:free","pricing":{"prompt":"0","completion":"1"}}
        def reserve(provider, model):
            reservations.append((provider,model))
            return True
        def fake(url, headers, body):
            calls.append(body["model"])
            return 200, {"model":body["model"],"choices":[{"message":{"role":"assistant","content":"OK"}}]}
        self.assertEqual(self.run_batch([b,a,a],approved=True,reserve_free_quota=reserve,transport=fake),
                         [{"provider":"openrouter","model":"a:free","outcome":"generation_verified"}])
        self.assertEqual(calls,["a:free"])
        self.assertEqual(reservations,[("openrouter","a:free")])

    def test_http_200_alone_is_not_ready_and_quota_denial_never_sends(self):
        rows = [{"id":m,"pricing":{"prompt":"0","completion":"0"}} for m in ("a:free","b:free")]
        calls=[]
        def fake(url, headers, body):
            calls.append(body["model"])
            return 200, {}
        result=self.run_batch(rows,approved=True,reserve_free_quota=lambda _,m:m=="a:free",transport=fake)
        self.assertEqual([r["outcome"] for r in result],["unverified","quota_blocked"])
        self.assertEqual(calls,["a:free"])

    def test_approval_is_explicit_boolean(self):
        row={"id":"a:free","pricing":{"prompt":"0","completion":"0"}}
        self.assertEqual(self.run_batch([row],approved="yes",
                                        reserve_free_quota=lambda *a:self.fail(),
                                        transport=lambda *a:self.fail()),[])

    def test_concurrency_and_batch_bounds_must_be_integers(self):
        for options in ({"workers":True},{"workers":9},{"limit":0},{"limit":1.5}):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    self.run_batch([],approved=True,reserve_free_quota=lambda *a:self.fail(), **options)

    def test_conflicting_price_for_same_route_never_sends(self):
        rows = [{"id":"a:free","pricing":{"prompt":"0","completion":str(v)}} for v in (0,1)]
        self.assertEqual(self.run_batch(rows,approved=True,
                                        reserve_free_quota=lambda *a:self.fail(),
                                        transport=lambda *a:self.fail()),[])

    def test_quota_exception_is_reported_without_sending(self):
        rows = [{"id":"a:free","pricing":{"prompt":"0","completion":"0"}}]
        def missing_ledger(*args):
            raise OSError("unavailable")
        self.assertEqual(self.run_batch(rows,approved=True,reserve_free_quota=missing_ledger,
                                        transport=lambda *a:self.fail())[0]["outcome"], "quota_unverified")
