import unittest
from unittest.mock import patch
import subprocess
from mcp_local_client import run_catalog_checks


class ClientTest(unittest.TestCase):
    def test_real_fixed_client(self):
        result = run_catalog_checks()
        self.assertEqual(result["local_mcp_tools_verified"], 3)
        self.assertEqual(result["external_resources_connected"], 0)
        self.assertFalse(result["execution_authorized"])

    def test_fails_on_wrong_ids(self):
        with patch("mcp_local_client.subprocess.run", return_value=subprocess.CompletedProcess([], 0, '{"id":99}\n', '')):
            with self.assertRaises(ValueError):
                run_catalog_checks()

    def test_fails_on_unexpected_stderr(self):
        with patch("mcp_local_client.subprocess.run", return_value=subprocess.CompletedProcess([], 0, '', 'unexpected')):
            with self.assertRaises(ValueError):
                run_catalog_checks()

    def test_no_retry_on_timeout(self):
        with patch("mcp_local_client.subprocess.run", side_effect=subprocess.TimeoutExpired("test", 15)) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                run_catalog_checks()
            run.assert_called_once()
