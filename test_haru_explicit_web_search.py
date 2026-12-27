"""Offline search boundary tests. No real search or paid API."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
import web_search as ws

class SearchTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, ws, "_last", None)
        ws._last = None
        env = patch.dict(os.environ, {"HARU_WEB_SEARCH_ENABLED":"1",
            "HARU_WEB_SEARCH_FREE_ENGINES_VERIFIED":"1", "HARU_SEARXNG_PORT":"8888"})
        env.start()
        self.addCleanup(env.stop)

    def test_explicit_user_prefix_only(self):
        self.assertEqual(ws.explicit_query("웹 검색: 서울 날씨"), "서울 날씨")
        self.assertIsNone(ws.explicit_query("웹 검색하지 마"))
        self.assertIsNone(ws.explicit_query("예시: 웹 검색: 테스트"))

    def test_disabled_or_unverified_never_calls_network(self):
        with patch.dict(os.environ, {"HARU_WEB_SEARCH_FREE_ENGINES_VERIFIED":"0"}), patch("web_search.http.client.HTTPConnection") as http:
            with self.assertRaises(ws.SearchError) as e:
                ws.search("서울")
            self.assertEqual(e.exception.code, "search_not_configured")
            http.assert_not_called()

    def test_query_only_loopback_and_sources(self):
        with patch("web_search.http.client.HTTPConnection") as http:
            conn = http.return_value
            resp = conn.getresponse.return_value
            resp.status = 200
            resp.getheader.return_value = "application/json"
            resp.read.return_value = json.dumps({"results":[{"title":"Test","url":"https://example.com","content":"summary"}]}).encode()
            result = ws.search("서울")
            http.assert_called_once_with("127.0.0.1", 8888, timeout=5)
            self.assertIn("q=%EC%84%9C%EC%9A%B8", conn.request.call_args.kwargs["body"])
            self.assertEqual(result["results"][0]["url"], "https://example.com")
            self.assertFalse(result["fullPagesVerified"])
            conn.close.assert_called_once()

    def test_redirect_is_not_followed(self):
        with patch("web_search.http.client.HTTPConnection") as http:
            http.return_value.getresponse.return_value.status = 302
            with self.assertRaises(ws.SearchError):
                ws.search("test")
            http.assert_called_once()
            http.return_value.request.assert_called_once()

    def test_invalid_query_rejected_before_network(self):
        with patch("web_search.http.client.HTTPConnection") as http:
            for q in ("", "x"*301, "a\nb"):
                with self.assertRaises(ws.SearchError):
                    ws.search(q)
            http.assert_not_called()

    def test_results_filter_duplicates_and_invalid_urls(self):
        data = {"results":[{"title":"bad","url":"javascript:alert(1)"},
            {"title":"bad","url":"https://user:secret@example.com"},
            {"title":"A","url":"https://example.com","content":"a\nb"},
            {"title":"B","url":"https://example.com"}]}
        rows = ws.normalize_results(data)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["snippet"], "a b")
        self.assertFalse(rows[0]["sourceVerified"])

    def test_oversized_response_fails(self):
        with patch("web_search.http.client.HTTPConnection") as http:
            resp = http.return_value.getresponse.return_value
            resp.status = 200
            resp.getheader.return_value = "application/json"
            resp.read.return_value = b"x"*(ws.MAX_BYTES+1)
            with self.assertRaises(ws.SearchError) as e:
                ws.search("test")
            self.assertEqual(e.exception.code, "search_response_too_large")

    def test_rate_limit_does_not_call_network(self):
        with patch("web_search.time.monotonic", return_value=100), patch("web_search.http.client.HTTPConnection") as http:
            ws._last = 99
            with self.assertRaises(ws.SearchError) as e:
                ws.search("test")
            self.assertEqual(e.exception.code, "search_rate_limited")
            http.assert_not_called()

if __name__ == "__main__":
    unittest.main()
