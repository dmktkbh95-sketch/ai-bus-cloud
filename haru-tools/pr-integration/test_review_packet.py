import copy
import unittest
from unittest.mock import Mock
from review_packet import packets, capture, lane
from preflight import GitHub, preflight_inputs

HEAD, BASE = "a"*40, "b"*40


def pr(n=3):
    return {"number": 127, "state":"open", "head":{"sha":HEAD},
            "base":{"sha":BASE,"ref":"haru/staging"}, "changed_files":n}


def row(path, **kwargs):
    return dict({"filename":path,"status":"modified","additions":20,"deletions":2}, **kwargs)


class PacketTests(unittest.TestCase):
    def test_deterministic_partition_and_coverage(self):
        rows = [row("personal-agent/server/durable_task_queue.py"),
                row(".github/workflows/ci.yml"),row("haru-tools/x.py")]
        a = packets(pr(), rows)
        self.assertEqual(a, packets(pr(), list(reversed(rows))))
        self.assertEqual([p["lane"] for p in a["packets"]],["infra","integration","queue"])
        self.assertEqual(sum(len(p["files"]) for p in a["packets"]), 3)
        self.assertFalse(a["approval_granted"])
        self.assertFalse(a["merge_authorized"])

    def test_packet_bounds_and_oversize(self):
        rows = [row("x.py"),row("y.py"),row("z.py", additions=200)]
        p = packets(pr(), rows, max_files=1,max_lines=100)["packets"]
        self.assertEqual(len(p),3)
        self.assertTrue(p[-1]["oversize"])
        self.assertTrue(all(len(g["files"])==1 for g in p))
        self.assertEqual(len(packets(pr(), rows,max_files=3,max_lines=100)["packets"]),2)

    def test_cross_lane_rename(self):
        p = packets(pr(1),[row("docs/x.md",status="renamed",previous_filename=".github/x.yml")])
        self.assertEqual(p["packets"][0]["lane"],"infra")
        self.assertEqual(p["packets"][0]["files"][0]["previous_path"],".github/x.yml")

    def test_invalid_inventory(self):
        for rows in ([], [row("a"),row("a")],
                     [row("a",status="unknown")], [row("a",status="renamed")],
                     [row("a",status="copied")], [row("a",status="renamed",previous_filename="a")],
                     [row("a",additions=-1)],[row("a",deletions=True)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                packets(pr(2 if len(rows)==2 else 1),rows)

    def test_invalid_paths(self):
        for p in ("","/abs","../escape","a/../b","a//b","a/./b","a\\b","a\nb","a\x00b",None):
            with self.subTest(path=p), self.assertRaises(ValueError):
                packets(pr(1),[row(p)])

    def test_limits(self):
        for args in ({"max_files":0},{"max_files":41},{"max_files":True},
                     {"max_lines":0},{"max_lines":20001},{"max_lines":1.5}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                packets(pr(1),[row("x.py")],**args)

    def test_identity_binding(self):
        rows=[row("a")]
        a=packets(pr(1),rows)
        b=pr(1)
        b["head"]["sha"]="c"*40
        self.assertNotEqual(a["packets"][0]["id"],packets(b,rows)["packets"][0]["id"])
        self.assertNotEqual(a["inventory_sha256"],packets(pr(1),[row("b")])["inventory_sha256"])
        b["head"]["sha"]="bad"
        with self.assertRaises(ValueError):
            packets(b,rows)

    def test_capture_refuses_changed_head_or_count(self):
        api=Mock(repo="owner/repo")
        api.pages.return_value=[row("x")]
        for changed in (dict(pr(1), head={"sha":"c"*40}), pr(2),
                        dict(pr(1), state="closed"),
                        dict(pr(1),base={"sha":BASE,"ref":"main"})):
            api.get.side_effect=[pr(1),changed]
            with self.assertRaises(ValueError):
                capture(api,127,HEAD,BASE)
        api.get.side_effect=[pr(1),pr(1)]
        self.assertEqual(capture(api,127,HEAD,BASE)["file_count"],1)

    def test_explicit_stacked_base_is_read_only_and_exact(self):
        api=Mock(repo="owner/repo")
        ref="haru/p0-next-admission-20261212"
        item=dict(pr(1),base={"sha":BASE,"ref":ref})
        api.pages.return_value=[row("x")]
        api.get.side_effect=[item,item]
        report=capture(api,127,HEAD,BASE,expected_base_ref=ref)
        self.assertEqual(report["base_ref"],ref)
        self.assertFalse(report["merge_authorized"])
        self.assertFalse(report["approval_granted"])
        api.get.side_effect=[item]
        with self.assertRaisesRegex(ValueError,"snapshot"):
            capture(api,127,HEAD,BASE)

    def test_stacked_base_drift_fails_closed(self):
        api=Mock(repo="owner/repo")
        ref="haru/stacked"
        item=dict(pr(1),base={"sha":BASE,"ref":ref})
        api.pages.return_value=[row("x")]
        for changed in (dict(item,base={"sha":"c"*40,"ref":ref}),
                        dict(item,base={"sha":BASE,"ref":"haru/other"})):
            api.get.side_effect=[item,changed]
            with self.assertRaisesRegex(ValueError,"changed_during_inventory"):
                capture(api,127,HEAD,BASE,expected_base_ref=ref)

    def test_invalid_review_base_never_reads_api(self):
        for ref in ("main","haru/../main","haru/.hidden","haru/x.lock",
                    "haru/x//y","haru/x.","haru/x@{1}","haru/x y",None):
            api=Mock(repo="owner/repo")
            with self.subTest(ref=ref), self.assertRaisesRegex(ValueError,"base_ref"):
                capture(api,127,HEAD,BASE,expected_base_ref=ref)
            api.get.assert_not_called()

    def test_lane_routing(self):
        for path,expected in (("personal-agent/deploy/x","infra"),("haru-tools/x","integration"),
                ("test_queue.py","tests"),("personal-agent/docs/x.md","docs"),
                ("personal-agent/app/x.js","app"),("budget_ledger.py","provider"),
                ("durable_task_queue.py","queue"),("autonomous_code_loop.py","worker"),
                ("misc.txt","other")):
            self.assertEqual(lane(path),expected)


class PreflightBottleneckTests(unittest.TestCase):
    def test_reviews_and_threads_paged_independently(self):
        api=GitHub("synthetic","owner/repo")
        calls=[]
        def page(query, variables):
            kind="reviews" if variables["reviews"] else "reviewThreads"
            cursor=variables["after"]
            calls.append((kind,cursor))
            return {kind:{"nodes":[{"marker":kind+str(cursor)}],
                    "pageInfo":{"hasNextPage":cursor is None,"endCursor":kind}}}
        api.post_graphql=page
        threads,reviews=api.review_state(127)
        self.assertEqual((len(threads),len(reviews)),(2,2))
        self.assertEqual(calls,[("reviewThreads",None),("reviewThreads","reviewThreads"),
                                ("reviews",None),("reviews","reviews")])

    def test_cursor_cycle_rejected(self):
        api=GitHub("synthetic","owner/repo")
        api.post_graphql=lambda query,v: {"reviewThreads":{"nodes":[{}],
                  "pageInfo":{"hasNextPage":True,"endCursor":"same"}}}
        with self.assertRaisesRegex(ValueError,"cursor"):
            api.review_state(127)

    def test_target_only_never_fetches_open_prs(self):
        api=Mock()
        api.get.return_value=pr(1)
        api.pages.return_value=["run"]
        api.review_state.return_value=([],[])
        result=preflight_inputs(api,"/repos/fixture",127,HEAD,target_only=True)
        self.assertEqual(result[0],[pr(1)])
        api.pages.assert_called_once_with("/repos/fixture/actions/runs?head_sha="+HEAD,"workflow_runs")

    def test_count_and_duplicate_fence(self):
        api=GitHub("synthetic","owner/repo")
        api.pages=lambda route:[row("a")]
        self.assertEqual(api.changed_files(127,expected_count=1),["a"])
        with self.assertRaisesRegex(ValueError,"count"):
            api.changed_files(127,expected_count=2)
        api.pages=lambda route:[row("a"),row("a")]
        with self.assertRaisesRegex(ValueError,"duplicate"):
            api.changed_files(127,expected_count=2)


if __name__=="__main__":
    unittest.main()
