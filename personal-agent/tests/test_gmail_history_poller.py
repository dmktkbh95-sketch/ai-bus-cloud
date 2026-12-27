import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import gmail_history_cursor as cursor
import gmail_history_poller as poller

OWNER="token_0000000000000001"
OTHER="token_0000000000000002"

def response(latest="13",records=None,token=None):
    body={"historyId":latest,"history":records or []}
    if token is not None:body["nextPageToken"]=token
    return 200,body

class PollTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(":memory:")
        cursor.init_store(self.con)
        cursor.seed_cursor(self.con,OWNER,"10","a"*64)
        self.calls=[]
    def tearDown(self):
        self.con.close()
    def transport(self,*responses):
        items=iter(responses)
        def fetch(**kwargs):
            self.calls.append(kwargs)
            return next(items)
        return fetch
    def test_read_only_exact_two_page_query_and_no_commit(self):
        a=response("12",[{"id":"11","messagesAdded":[{"message":{"id":"m1"}}]}],"next")
        b=response("13",[{"id":"13","messagesDeleted":[{"message":{"id":"m1"}}]}])
        out=poller.collect_history(self.con,OWNER,OWNER,self.transport(a,b))
        self.assertEqual(out["state"],"complete_candidate")
        self.assertEqual(out["changed_messages"],[{"message_id":"m1","kinds":["added","deleted"]}])
        self.assertEqual(out["candidate_cursor"],"13")
        self.assertEqual(cursor.current_cursor(self.con,OWNER),"10")
        self.assertEqual([x.get("pageToken") for x in self.calls],[None,"next"])
        for query in self.calls:
            self.assertEqual(query["userId"],"me")
            self.assertEqual(query["startHistoryId"],"10")
            self.assertEqual(query["maxResults"],100)
            self.assertEqual(query["fields"],poller.HISTORY_FIELDS)
            self.assertNotIn("snippet",query["fields"])
        self.assertFalse(out["cursor_persisted"])
    def test_owner_mismatch_never_fetches(self):
        with self.assertRaisesRegex(ValueError,"owner"):
            poller.collect_history(self.con,OWNER,OTHER,self.transport(response()))
        self.assertEqual(self.calls,[])
    def test_unseeded_owner_never_fetches(self):
        out=poller.collect_history(self.con,OTHER,OTHER,self.transport(response()))
        self.assertEqual(out["state"],"initial_sync_required")
        self.assertEqual(self.calls,[])
    def test_404_and_429_stop_without_retry_or_commit(self):
        for code,state in ((404,"full_sync_required"),(429,"retry_later"),(403,"authorization_required")):
            with self.subTest(code=code):
                self.calls.clear()
                out=poller.collect_history(self.con,OWNER,OWNER,self.transport((code,None),response()))
                self.assertEqual(out["state"],state)
                self.assertEqual(len(self.calls),1)
                self.assertEqual(cursor.current_cursor(self.con,OWNER),"10")
    def test_page_budget_stops_and_never_proposes_cursor(self):
        out=poller.collect_history(self.con,OWNER,OWNER,self.transport(response(token="next"),response()),max_pages=1)
        self.assertEqual(out["state"],"needs_page")
        self.assertIsNone(out["candidate_cursor"])
        self.assertEqual(len(self.calls),1)
    def test_malformed_payload_and_transport_failure_do_not_leak(self):
        bad={"historyId":"13","history":[{"id":"11","messagesAdded":[{"message":{"id":"m","snippet":"PRIVATE"}}]}]}
        out=poller.collect_history(self.con,OWNER,OWNER,self.transport((200,bad),response()))
        self.assertEqual(out["state"],"invalid_response")
        self.assertNotIn("PRIVATE",str(out))
        self.assertEqual(len(self.calls),1)
        def failure(**kwargs):raise RuntimeError("PRIVATE")
        out=poller.collect_history(self.con,OWNER,OWNER,failure)
        self.assertEqual(out["state"],"transport_failed")
        self.assertNotIn("PRIVATE",str(out))
        self.assertEqual(cursor.current_cursor(self.con,OWNER),"10")
    def test_stale_cursor_aborts_before_next_page(self):
        def fetch(**kwargs):
            cursor.commit_history(self.con,OWNER,"10",[{"requestPageToken":None,"httpStatus":200,"response":{"historyId":"11"}}],"b"*64)
            return response(token="next")
        out=poller.collect_history(self.con,OWNER,OWNER,fetch)
        self.assertEqual(out["state"],"stale_cursor")
        self.assertIsNone(out["candidate_cursor"])
        self.assertEqual(cursor.current_cursor(self.con,OWNER),"11")
    def test_invalid_budget_does_not_fetch(self):
        for budget in (0,21,True):
            with self.assertRaises(ValueError):
                poller.collect_history(self.con,OWNER,OWNER,self.transport(response()),max_pages=budget)
        self.assertEqual(self.calls,[])

    def test_complete_chain_can_be_consumed_with_existing_commit_contract(self):
        out=poller.collect_history(self.con,OWNER,OWNER,self.transport(response("13")))
        self.assertEqual(cursor.current_cursor(self.con,OWNER),"10")
        self.assertEqual(out["candidate_cursor"],"13")
        # Fixture consumer receipt: production callers must first durably process changes.
        result=cursor.commit_history(self.con,OWNER,"10",out["candidate_pages"],"c"*64)
        self.assertEqual(result["state"],"committed")
        self.assertEqual(cursor.current_cursor(self.con,OWNER),"13")
        partial=poller.collect_history(self.con,OWNER,OWNER,self.transport(response("14",token="next")),max_pages=1)
        self.assertNotIn("candidate_pages",partial)
    def test_google_client_adapter_calls_history_list_only_without_retry(self):
        calls=[]
        class Request:
            def execute(self,**kwargs):
                calls.append(("execute",kwargs))
                return {"historyId":"13"}
        class History:
            def list(self,**kwargs):
                calls.append(("list",kwargs))
                return Request()
        class Users:
            def history(self):return History()
        class Service:
            def users(self):return Users()
        adapter=poller.google_history_reader(Service())
        out=poller.collect_history(self.con,OWNER,OWNER,adapter)
        self.assertEqual(out["state"],"complete_candidate")
        self.assertEqual([x[0] for x in calls],["list","execute"])
        self.assertEqual(calls[0][1]["fields"],poller.HISTORY_FIELDS)
        self.assertEqual(calls[1][1],{"num_retries":0})
    def test_google_adapter_error_status_without_diagnostic_payload(self):
        class HTTPError(Exception):
            resp=type("Response",(),{"status":404})()
        class Request:
            def execute(self,**kwargs):raise HTTPError("PRIVATE")
        class Service:
            def users(self):return self
            def history(self):return self
            def list(self,**kwargs):return Request()
        out=poller.collect_history(self.con,OWNER,OWNER,poller.google_history_reader(Service()))
        self.assertEqual(out["state"],"full_sync_required")
        self.assertNotIn("PRIVATE",str(out))
        self.assertEqual(cursor.current_cursor(self.con,OWNER),"10")
