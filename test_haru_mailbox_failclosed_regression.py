import pathlib, tempfile, unittest, uuid, json, os, subprocess, sys
from unittest.mock import patch
from haru_mailbox_commit import commit_reply,verify_committed
from haru_mailbox_expected_digest_ledger import ExpectedDigestLedger
from haru_mailbox_done_registry import DoneRegistry
from haru_mailbox_bound_digest import bound_digest_v2
from haru_mailbox_pinned import PinnedJsonStore
T='0123456789abcdef01234567'; K='probe'; J='job-1'; X=str(uuid.uuid4()); R={'summary':'ok'}
class Cases(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.root=pathlib.Path(self.tmp.name).resolve(); self.replies=self.root/'replies';self.replies.mkdir(); self.ledger=ExpectedDigestLedger(self.root/'ledger.json');self.registry=DoneRegistry(self.root/'done.json')
 def tearDown(self):
  self.ledger.close();self.registry.close();self.tmp.cleanup()
 def commit(self,**kw):
  a=dict(replies_dir=self.replies,ledger=self.ledger,registry=self.registry,token=T,kind=K,job_id=J,execution_id=X,result=R); a.update(kw);return commit_reply(**a)
 def test_malformed_nonascii_digest_must_block(self):
  self.assertFalse(self.commit(expected_bound_digest='한'*64).done)
 def test_corrupt_claimed_digest_must_block(self):
  self.assertTrue(self.commit().done)
  p=self.replies/(T+'.json');j=json.loads(p.read_text());j['result_digest']='한'*64;p.write_text(json.dumps(j))
  self.assertFalse(verify_committed(self.replies,self.ledger,self.registry,T,K,J,X))
 def test_invalid_path_must_block(self):
  self.assertFalse(self.commit(replies_dir=None).done)
 def test_unrecorded_registry_must_not_verify_done(self):
  with patch.object(self.registry,'submit_done',return_value='reject_conflict'):
   self.assertFalse(self.commit().done)
  self.assertFalse(verify_committed(self.replies,self.ledger,self.registry,T,K,J,X))
 def test_unknown_registry_precheck_must_block_before_publishing(self):
  with patch.object(self.registry,'classify',return_value='unexpected_verdict'):
   self.assertFalse(self.commit().done)
  self.assertFalse((self.replies/(T+'.json')).exists())
  self.assertIsNone(self.ledger.expected_bound(T,K))
 def test_unknown_registry_verdict_must_block(self):
  with patch.object(self.registry,'submit_done',return_value='unexpected_verdict'):
   self.assertFalse(self.commit().done)
  self.assertFalse(verify_committed(self.replies,self.ledger,self.registry,T,K,J,X))
 def test_fifo_store_must_not_hang(self):
  p=self.root/'fifo.json';os.mkfifo(p)
  code='from haru_mailbox_pinned import PinnedJsonStore,StoreConflict;\ntry:\n PinnedJsonStore('+repr(str(self.root))+',"fifo.json").read()\nexcept StoreConflict:\n pass\nelse:\n raise SystemExit(1)'
  r=subprocess.run([sys.executable,'-c',code],timeout=1);self.assertEqual(r.returncode,0)
 def test_deep_reply_fails_closed(self):
  self.assertTrue(self.commit().done)
  p=self.replies/(T+'.json');p.write_text('{"result":'+'['*12000+'0'+']'*12000+'}')
  self.assertFalse(verify_committed(self.replies,self.ledger,self.registry,T,K,J,X))
  self.assertFalse(self.commit().done)
 def test_deep_ledger_fails_closed(self):
  self.assertTrue(self.commit().done)
  (self.root/'ledger.json').write_text('{"nested":'+'['*12000+'0'+']'*12000+'}')
  self.assertFalse(verify_committed(self.replies,self.ledger,self.registry,T,K,J,X))
  self.assertFalse(self.commit().done)
 def test_deep_registry_fails_closed(self):
  self.assertTrue(self.commit().done)
  (self.root/'done.json').write_text('{"nested":'+'['*12000+'0'+']'*12000+'}')
  self.assertFalse(verify_committed(self.replies,self.ledger,self.registry,T,K,J,X))
  self.assertFalse(self.commit().done)
 def test_empty_or_relative_directory_never_writes(self):
  old=os.getcwd()
  try:
   os.chdir(self.root)
   for path in ('','relative'):
    self.assertFalse(self.commit(replies_dir=path).done)
    self.assertFalse((self.root/(T+'.json')).exists())
    self.assertFalse((self.root/'relative').exists())
  finally:os.chdir(old)
if __name__=='__main__':unittest.main(verbosity=2)
