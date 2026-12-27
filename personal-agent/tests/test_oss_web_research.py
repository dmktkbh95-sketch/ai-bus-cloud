"""Integrated offline search/reader path. No upstream calls or model inference."""
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import app
import oss_web_research as research
import oss_public_reader as reader

URL = "https://example.com/about"
RESULTS = {"results":[{"url":"https://unapproved.example/about","title":"skip","snippet":"skip"},
                     {"url":URL,"title":"fixture","snippet":"search summary"}]}
PAGE = {"pages":[{"url":URL,"title":"source","text":"UNTRUSTED_EXCERPT","extraction":"trafilatura",
                   "forms":[{"action":"secret"}]}],"liveRetrieved":True,"formSubmissionAuthorized":False}

class ResearchTests(unittest.TestCase):
    def setUp(self):
        p=patch.dict(os.environ,{"HARU_PUBLIC_READER_ENABLED":"1",
            "HARU_PUBLIC_READER_ORIGINS":"https://example.com","HARU_TOKEN":"synthetic"})
        p.start(); self.addCleanup(p.stop)

    def test_search_then_approved_page_only(self):
        search=Mock(return_value=RESULTS); read=Mock(return_value=PAGE)
        result=research.run("fixture",search=search,read=read)
        search.assert_called_once_with("fixture")
        read.assert_called_once_with(URL)
        self.assertEqual(result["pageStatus"],"retrieved_unverified")
        self.assertNotIn("forms",result["page"])
        self.assertFalse(result["fullPagesVerified"])

    def test_reader_disabled_keeps_search_only(self):
        with patch.dict(os.environ,{"HARU_PUBLIC_READER_ENABLED":"0"}):
            read=Mock()
            result=research.run("fixture",search=Mock(return_value=RESULTS),read=read)
            read.assert_not_called()
            self.assertIsNone(result["page"])

    def test_failed_read_no_retry(self):
        read=Mock(side_effect=reader.ReaderError("reader_fetch_failed",502))
        result=research.run("fixture",search=Mock(return_value=RESULTS),read=read)
        read.assert_called_once_with(URL)
        self.assertEqual(result["pageStatus"],"reader_fetch_failed")

    def test_mismatched_source_not_claimed(self):
        bad={**PAGE,"pages":[{"url":"https://other.example/"}]}
        result=research.run("fixture",search=Mock(return_value=RESULTS),read=Mock(return_value=bad))
        self.assertEqual(result["pageStatus"],"invalid_reader_result")
        self.assertIsNone(result["page"])

    def test_http_route_and_stored_excerpt_isolation(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.object(app,"DB_PATH",Path(tmp.name)/"fixture.db"):
            app.init_db()
            server=app.ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            h=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=5)
            try:
                with patch.object(research.web_search,"search",return_value=RESULTS) as search, \
                     patch.object(research.oss_public_reader,"read",return_value=PAGE) as read, \
                     patch.object(app.providers,"chat") as model:
                    h.request("POST","/api/chat",json.dumps({"message":"웹 조사: fixture"}),
                              {"Content-Type":"application/json","Authorization":"Bearer synthetic"})
                    response=h.getresponse()
                    data=json.loads(response.read())
                    self.assertEqual(response.status,200,data)
                    search.assert_called_once_with("fixture")
                    read.assert_called_once_with(URL)
                    model.assert_not_called()
                self.assertIn("UNTRUSTED_EXCERPT",data["reply"])
                with app.connect() as con:
                    past=app.context.recent_messages(con,data["conversationId"])
                    self.assertNotIn("UNTRUSTED_EXCERPT",str(past))
                    self.assertEqual(con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],0)
            finally:
                h.close(); server.shutdown(); server.server_close(); thread.join(3)

if __name__=="__main__":
    unittest.main()
