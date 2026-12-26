"""Synthetic Gmail history pages only, no OAuth or mailbox access."""
import sys
import sqlite3
from contextlib import closing
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))

def page(history_id,rows,request=None,next_token=None,status=200):
    body={'historyId':history_id,'history':rows}
    if next_token:body['nextPageToken']=next_token
    return {'requestPageToken':request,'httpStatus':status,'response':body if status==200 else None}

def row(hid,mid):
    return {'id':hid,'messages':[{'id':mid,'threadId':'thread-x'}],'messagesAdded':[{'message':{'id':mid,'threadId':'thread-x'}}]}

class GmailHistoryCursorTest(unittest.TestCase):
    def test_complete_cursor_only_after_terminal_and_dedup(self):
        from gmail_history_cursor import plan_history
        a=page('150',[row('101','m-a')],next_token='page-2')
        partial=plan_history('100',[a]);self.assertEqual(partial['state'],'needs_page');self.assertIsNone(partial['candidate_cursor']);self.assertFalse(partial['execution_authorized'])
        result=plan_history('100',[a,page('150',[row('109','m-a'),row('120','m-b')],request='page-2')])
        self.assertEqual(result['state'],'complete_candidate');self.assertEqual(result['candidate_cursor'],'150')
        self.assertEqual([x['message_id'] for x in result['changed_messages']],['m-a','m-b'])
        self.assertEqual(result['changed_messages'][0]['kinds'],['added'])
        self.assertFalse(result['cursor_persisted'])
    def test_404_and_transient_preserve_committed_cursor(self):
        from gmail_history_cursor import plan_history
        a=page('150',[row('101','m-a')],next_token='p')
        expired=plan_history('100',[a,page('150',[],request='p',status=404)])
        self.assertEqual(expired['state'],'full_sync_required');self.assertEqual(expired['committed_cursor'],'100');self.assertIsNone(expired['candidate_cursor']);self.assertEqual(expired['changed_messages'],[])
        other=plan_history('100',[page('150',[],status=503)]);self.assertEqual(other['state'],'retry_later');self.assertIsNone(other['candidate_cursor'])
    def test_wrong_chain_and_nonmonotonic_history_fail_closed(self):
        from gmail_history_cursor import plan_history
        a=page('150',[row('101','m-a')],next_token='p')
        for pages in ([a,page('150',[],request='incorrect')],[a,page('150',[row('101','m-a')],request='p')],[a,page('150',[],request='p',next_token='p')],[page('100',[row('101','m-a')])]):
            with self.assertRaises(ValueError):plan_history('100',pages)
    def test_generic_changes_are_not_inferred_and_deleted_are_explicit(self):
        from gmail_history_cursor import plan_history
        result=plan_history('100',[page('150',[{'id':'101','messages':[{'id':'m-g'}]},{'id':'110','messagesDeleted':[{'message':{'id':'m-d'}}]}])])
        self.assertEqual(result['changed_messages'],[{'message_id':'m-d','kinds':['deleted']},{'message_id':'m-g','kinds':['unspecified']}])
        self.assertFalse(result['mailbox_modified'])
    def test_owner_cursor_commit_cas_and_receipt_replay(self):
        from gmail_history_cursor import init_store, seed_cursor, commit_history, current_cursor, CursorConflict
        a='token_0123456789abcdef';b='token_aaaaaaaaaaaaaaaa'
        with closing(sqlite3.connect(':memory:')) as con:
            init_store(con);seed_cursor(con,a,'100','a'*64);seed_cursor(con,b,'900','b'*64)
            partial=commit_history(con,a,'100',[page('150',[row('101','m-a')],next_token='p')],'c'*64)
            self.assertEqual(partial['state'],'needs_page');self.assertEqual(current_cursor(con,a),'100')
            pages=[page('150',[row('101','m-a')])]
            done=commit_history(con,a,'100',pages,'c'*64)
            self.assertTrue(done['cursor_persisted']);self.assertEqual(current_cursor(con,a),'150');self.assertEqual(current_cursor(con,b),'900')
            replay=commit_history(con,a,'100',pages,'c'*64)
            self.assertEqual(replay['state'],'already_recorded');self.assertEqual(replay['changed_messages'],[])
            with self.assertRaises(CursorConflict):commit_history(con,a,'100',[page('150',[row('101','different')])],'c'*64)
            with self.assertRaises(CursorConflict):commit_history(con,a,'100',pages,'d'*64)
            with self.assertRaises(CursorConflict):commit_history(con,a,'150',[page('200',[])],'c'*64)
            with self.assertRaises(CursorConflict):seed_cursor(con,a,'999','e'*64)
            self.assertEqual(current_cursor(con,a),'150')
            with self.assertRaises(ValueError):current_cursor(con,'local')

    def test_large_decimal_and_bad_metadata(self):
        from gmail_history_cursor import plan_history
        result=plan_history('9007199254740993',[page('9007199254740999',[row('9007199254740994','m-a')])]);self.assertEqual(result['candidate_cursor'],'9007199254740999')
        with self.assertRaises(ValueError):plan_history('100',[page('150',[{'id':'101','messagesAdded':[{'message':{'id':'m-a','snippet':'must not accept raw message'}}]}])])

if __name__=='__main__':unittest.main()
