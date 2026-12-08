"""Tests for the current HARU branch, using only synthetic fixtures."""
from copy import deepcopy
from dataclasses import replace
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest import TestCase
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
for folder in ("server","guard","research/multitask_v02"):
    sys.path.insert(0,str(ROOT/folder))

from abstain_metrics import three_way_breakdown
from bio_from_spans import bio_from_spans, byte_bio_from_spans
from disjoint_dataset import SLOT_VOCAB
from guarded_dispatch import TrustedContext, guarded_dispatch
from split_protocol import build_splits, validate_splits
import app


class BIOContract(TestCase):
    def test_korean_josa_excluded(self):
        text = "가상병원에서"
        self.assertEqual(bio_from_spans(text,[(0,len("가상병원"),"TGT")]),
                         ["B-TARGET","I-TARGET","I-TARGET","I-TARGET","O","O"])

    def test_merged_time(self):
        text = "내일 오후 3시"
        self.assertEqual(bio_from_spans(text,[(0,len(text),"TIME")]),
                         ["B-TIME"]+["I-TIME"]*(len(text)-1))

    def test_emoji_and_korean_byte_projection(self):
        text = "👍 가상 병원에서"
        s,e = 2,7
        tags = bio_from_spans(text,[(s,e,"TARGET")])
        self.assertEqual(tags[:2], ["O","O"])
        start,end = len(text[:s].encode()),len(text[:e].encode())
        data = byte_bio_from_spans(text,[(s,e,"TARGET")])
        self.assertEqual(data[:start],[0]*start)
        self.assertEqual(data[start:end],[SLOT_VOCAB["B-TARGET"]]+[SLOT_VOCAB["I-TARGET"]]*(end-start-1))
        self.assertEqual(data[end:],[0]*(len(text.encode())-end))

    def test_invalid_or_overlapping_spans(self):
        for spans in ([(0,4,"TIME"),(3,5,"TGT")],[(2,2,"TIME")],
                      [(5,2,"TIME")],[(0,6,"TIME")],[(False,1,"TIME")]):
            with self.subTest(spans=spans), self.assertRaises(ValueError):
                bio_from_spans("병원 예약",spans)


class AuditContract(TestCase):
    def test_actual_folds_are_disjoint(self):
        report = validate_splits(build_splits())
        self.assertEqual(set(report["masked_skeleton_overlap"].values()),{0})

    def test_conflicting_family_fails(self):
        x = build_splits()
        r = deepcopy(x["train"][0])
        r["id"] = "new"
        r["text"] += " 추가"
        r["slots"] += [0]*len(" 추가".encode())
        x["train"].append(r)
        with self.assertRaisesRegex(ValueError,"conflicting signature"):
            validate_splits(x)


class GateContract(TestCase):
    def test_missing_condition_tau_or_evidence_stops_read(self):
        raw = json.dumps({"intent":"memo_search","slots":{"query":"합성"},
                          "need_confirm":False,"abstain_reason":None})
        shared = TrustedContext(condition_ok=True,has_evidence=True,
                                abstain_prob=.01,calibrated_threshold=.5,allow_auto_read=True)
        read = Mock(return_value="synthetic")
        for flags in (replace(shared,condition_ok=None),replace(shared,calibrated_threshold=None),
                      replace(shared,has_evidence=False)):
            self.assertEqual(guarded_dispatch(raw,flags,local_memo_read=read)[0].action,"abstain")
        read.assert_not_called()
        self.assertEqual(guarded_dispatch(raw,shared,local_memo_read=read)[0].action,"execute")
        read.assert_called_once()

    def test_no_state_changes_even_if_model_is_confident(self):
        raw = json.dumps({"intent":"schedule_create","slots":{"title":"합성","datetime":"2030-01-02T13:00:00+09:00"},
                          "need_confirm":False,"abstain_reason":None})
        read=Mock()
        decision,_=guarded_dispatch(raw,TrustedContext(condition_ok=True,has_evidence=False,
                         abstain_prob=.01,calibrated_threshold=.5),local_memo_read=read)
        self.assertNotEqual(decision.action,"execute")
        read.assert_not_called()

    def test_separates_model_false_positives_from_gate_outcomes(self):
        x=three_way_breakdown([True,True,False,False,False],
                              [False,False,False,True,False],
                              ["EXECUTE","CLARIFY","EXECUTE","REFUSE","CONFIRM"])
        self.assertEqual((x["n_gold_abstain"],x["model_false_answerable"],
                          x["gate_false_execute"],x["gate_false_confirm"]), (3,2,1,1))
        self.assertIsNone(three_way_breakdown([],[],[])["false_execute_among_gold_abstain"])


class CurrentServerContract(TestCase):
    def test_chat_returns_model_proposal_as_text_not_queued_action(self):
        proposal=json.dumps({"intent":"external_send","slots":{"recipient":"synthetic","body":"placeholder"},
                             "need_confirm":False,"abstain_reason":None})
        fake={"reply":proposal,"provider":"stub","model":"synthetic"}
        with tempfile.TemporaryDirectory() as work, patch.object(app,"DB_PATH",Path(work)/"haru.db"), \
             patch.dict(os.environ,{"HARU_TOKEN":"synthetic-test-token"},clear=False), \
             patch.object(app.providers,"chat",return_value=fake) as model:
            app.init_db()
            server=app.ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
            t=threading.Thread(target=server.serve_forever,daemon=True)
            t.start()
            try:
                h=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=4)
                h.request("POST","/api/chat",json.dumps({"message":"synthetic"}),{
                    "Content-Type":"application/json","Authorization":"Bearer synthetic-test-token"})
                resp=h.getresponse()
                payload=json.loads(resp.read())
                h.close()
                self.assertEqual(resp.status,200)
                self.assertEqual(payload["reply"],proposal)
                model.assert_called_once()
                with app.connect() as con:
                    self.assertEqual(con.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
                    self.assertEqual(con.execute("SELECT count(*) FROM memories").fetchone()[0],0)
            finally:
                server.shutdown()
                server.server_close()
                t.join(4)
