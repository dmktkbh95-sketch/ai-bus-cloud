"""Offline exact-SHA ancestry audit regressions."""
import copy
import unittest
from ancestry_audit import audit

A, B, C, D = (ch*40 for ch in "abcd")


def pr(number, head, base=B, ref="haru/staging"):
    repo = {"full_name":"owner/repo"}
    return {"number":number,"state":"open",
            "head":{"sha":head,"repo":repo},
            "base":{"sha":base,"ref":ref,"repo":repo}}


class Fake:
    repo = "owner/repo"
    def __init__(self):
        self.prs = {127:pr(127,A), 90:pr(90,C), 91:pr(91,D)}
        self.compares = {
            C:{"base_commit":{"sha":C},"merge_base_commit":{"sha":C},
               "ahead_by":3,"behind_by":0,"status":"ahead"},
            D:{"base_commit":{"sha":D},"merge_base_commit":{"sha":B},
               "ahead_by":2,"behind_by":1,"status":"diverged"}}
    def get(self, route):
        if "/compare/" in route:
            return copy.deepcopy(self.compares[route.split("/compare/")[1].split("...")[0]])
        return copy.deepcopy(self.prs[int(route.rsplit("/",1)[1])])


class AncestryAuditTests(unittest.TestCase):
    def test_classifies_only_exact_ancestry_and_never_authorizes(self):
        report=audit(Fake(),127,A,B,[91,90])
        self.assertEqual([r["pr"] for r in report["sources"]],[90,91])
        self.assertEqual(report["history_included_count"],1)
        self.assertEqual(report["needs_analysis_count"],1)
        for key in ("close_authorized","merge_authorized","semantic_equivalence_verified"):
            self.assertFalse(report[key])

    def test_identical_source_counts_as_history_included(self):
        api=Fake()
        api.prs[90]=pr(90,A)
        api.compares[A]={"base_commit":{"sha":A},"merge_base_commit":{"sha":A},
                         "ahead_by":0,"behind_by":0,"status":"identical"}
        self.assertEqual(audit(api,127,A,B,[90])["history_included_count"],1)

    def test_inconsistent_compare_fails_closed(self):
        for patch in ({"behind_by":True},{"status":"diverged"},
                      {"merge_base_commit":{"sha":B}},{"base_commit":{"sha":D}}):
            api=Fake()
            api.compares[C].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                audit(api,127,A,B,[90])

    def test_target_and_source_drift_fail_closed(self):
        for changed in (127,90):
            api=Fake()
            original=api.get
            def get(route):
                if "/compare/" in route:
                    api.prs[changed]["head"]["sha"]="e"*40
                return original(route)
            api.get=get
            with self.assertRaisesRegex(ValueError,"changed_during_audit"):
                audit(api,127,A,B,[90],workers=1)

    def test_invalid_target_and_foreign_source(self):
        api=Fake()
        api.prs[127]["base"]["ref"]="main"
        with self.assertRaisesRegex(ValueError,"target_snapshot"):
            audit(api,127,A,B,[90])
        api=Fake()
        api.prs[90]["head"]["repo"]["full_name"]="other/repo"
        with self.assertRaisesRegex(ValueError,"foreign_repository"):
            audit(api,127,A,B,[90])

    def test_scope_limits(self):
        for sources in ([],[90,90],[127],[True],list(range(1,102))):
            with self.subTest(sources=sources), self.assertRaises(ValueError):
                audit(Fake(),127,A,B,sources)
        with self.assertRaises(ValueError):
            audit(Fake(),127,A,B,[90],workers=5)


if __name__=="__main__":
    unittest.main()
