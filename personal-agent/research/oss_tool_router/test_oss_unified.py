import unittest
from unittest.mock import patch
from collections import Counter
from oss_unified import registry, execute
from oss_host_routes import local_check
from oss_cli import check

class UnifiedContracts(unittest.TestCase):
    def test_all_catalog_entries(self):
        rows=registry()
        self.assertEqual(len(rows),100)
        self.assertEqual(len({r["name"] for r in rows}),100)
        counts=Counter(m for r in rows for m in r["modes"])
        self.assertEqual(dict(counts),{"router_fixture":10,"library_fixture":55,
            "local_service":6,"cli_fixture":6,"cli_discovery":13,
            "gateway_contract":8,"host_service":3,"native_inspection":5})
        self.assertTrue(all(not r["production_enabled"] and
                            r["verification"]=="not_run" for r in rows))
    def test_no_unapproved_execution(self):
        with patch("oss_unified.run") as run:
            with self.assertRaises(ValueError):
                execute("PyTorch","library_fixture")
            run.assert_not_called()
    def test_wrong_route(self):
        with self.assertRaises(ValueError):
            execute("Git","local_service",egress_blocked=True)
    def test_cli_no_arbitrary_commands(self):
        with patch("oss_cli.subprocess.run") as proc:
            self.assertEqual(check("unknown")["status"],"unsupported_cli")
            proc.assert_not_called()
    def test_qwen_requires_explicit_model(self):
        with self.assertRaises(ValueError):
            local_check("Qwen",11434,"other",egress_blocked=True)
    def test_dispatch(self):
        with patch("oss_unified.check",return_value={"status":"functional_passed"}) as check:
            self.assertEqual(execute("Git","cli_fixture",egress_blocked=True)["status"],"functional_passed")
            check.assert_called_once_with("Git")
    def test_missing_service_confirmation(self):
        with self.assertRaises(ValueError):
            local_check("SearXNG",8080)

if __name__=="__main__":
    unittest.main()
