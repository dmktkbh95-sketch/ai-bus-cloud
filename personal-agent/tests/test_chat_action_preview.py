import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import app


def proposal(intent="memo_search", slots=None):
    return json.dumps({"intent":intent,
                       "slots":{"query":"합성 항목"} if slots is None else slots,
                       "need_confirm":False,"abstain_reason":None},
                      ensure_ascii=False)


class ShadowHTTPTest(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for patcher in (patch.object(app,"DB_PATH",Path(self.tmp.name)/"t.db"),
                        patch.dict(os.environ,{"HARU_TOKEN":"synthetic"},clear=False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        app.init_db()
        self.server=app.ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
        self.addCleanup(self.server.server_close)
        # The loopback fixture shuts down after each case, not every 0.5 seconds.
        self.thread=threading.Thread(target=self.server.serve_forever,
                                     kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join,4)
        self.addCleanup(self.server.shutdown)

    def chat(self, text, reply, **extra):
        result={"reply":reply,"provider":"stub","model":"offline-test"}
        h=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=4)
        try:
            with patch.object(app.providers,"chat",return_value=result):
                h.request("POST","/api/chat",json.dumps({"message":text,**extra}),
                          {"Content-Type":"application/json","Authorization":"Bearer synthetic"})
                response=h.getresponse()
                data=json.loads(response.read())
                self.assertEqual(response.status,200,data)
                return data
        finally:
            h.close()

    def no_jobs(self):
        with app.connect() as con:
            self.assertEqual(con.execute("SELECT count(*) FROM jobs").fetchone()[0],0)

    def test_only_db_approved_exact_memo_counts_but_missing_calibration_stops(self):
        app.add_memory("합성 항목",consent=1)
        got=self.chat("메모 검색: 합성 항목",proposal())
        self.assertEqual(got["actionPreview"],{"mode":"shadow","action":"abstain",
            "reason":"confidence_not_calibrated","conditionVerified":True,"evidenceVerified":True})
        self.assertNotIn("합성 항목",json.dumps(got["actionPreview"],ensure_ascii=False))
        self.no_jobs()

    def test_unapproved_or_wrong_scope_or_substring_does_not_create_evidence(self):
        with app.connect() as con:
            app.memory.add(con,"합성 항목",source="model",consent=0)
            app.memory.add(con,"합성 항목 이어짐",source="user",consent=1)
        got=self.chat("메모 검색: 합성 항목",proposal())
        self.assertFalse(got["actionPreview"]["evidenceVerified"])
        self.assertEqual(got["actionPreview"]["action"],"abstain")
        with app.connect() as con:
            con.execute("UPDATE memories SET consent=1, scope='test-other' WHERE body=?",("합성 항목",))
        got=self.chat("메모 검색: 합성 항목",proposal())
        self.assertFalse(got["actionPreview"]["evidenceVerified"])
        self.no_jobs()

    def test_client_confidence_flags_cannot_supply_trusted_context(self):
        fake={"has_evidence":True,"condition_ok":True,"calibrated_threshold":.55,"abstain_prob":.01}
        got=self.chat("그냥 대화",proposal(),**fake)
        self.assertEqual(got["actionPreview"]["reason"],"condition_not_verified")
        self.assertFalse(got["actionPreview"]["conditionVerified"])
        self.no_jobs()

    def test_memory_submitted_with_proposal_is_not_prior_evidence(self):
        got = self.chat("메모 검색: 합성 항목", proposal(), memory=["합성 항목"])
        self.assertTrue(got["actionPreview"]["conditionVerified"])
        self.assertFalse(got["actionPreview"]["evidenceVerified"])
        self.no_jobs()

    def test_model_flags_and_invalid_json_fail_closed(self):
        bogus=json.loads(proposal());bogus["has_evidence"]=True
        for r in (json.dumps(bogus),"{broken"):
            with self.subTest(r=r):
                got=self.chat("메모 검색: 합성 항목",r)
                self.assertEqual(got["actionPreview"]["action"],"abstain")
                self.assertFalse(got["actionPreview"]["evidenceVerified"])
        self.no_jobs()

    def test_schedule_and_external_proposals_do_not_mutate_database(self):
        for r in [proposal("schedule_create",{"title":"합성","datetime":"2030-01-01T10:00:00+09:00"}),
                  proposal("external_send",{"recipient":"합성","body":"테스트"})]:
            output=self.chat("메모 검색: 합성 항목",r)
            self.assertEqual(output["actionPreview"]["action"],"abstain")
        with app.connect() as con:
            self.assertEqual(con.execute("SELECT count(*) FROM memories").fetchone()[0],0)
        self.no_jobs()

    def test_plain_chat_api_stays_backward_compatible(self):
        got=self.chat("대화", "평범한 채팅 응답")
        self.assertEqual(got["reply"],"평범한 채팅 응답")
        self.assertNotIn("actionPreview",got)
