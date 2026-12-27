"""Optional peer admission is explicit; metadata receipts grant no execution."""
import secrets,tempfile,unittest,sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from live_event_bus import LiveEventBus
class OptionalPeers(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.root=Path(self.tmp.name).resolve()
  self.core={k:secrets.token_urlsafe(32) for k in ('dot','muse','gemini')}
 def ping(self,to):return {'id':'p1','to':to,'kind':'ping','task':'t1','replyTo':None,'digest':None}
 def test_perplexity_explicit_peer(self):
  tokens=dict(self.core,perplexity=secrets.token_urlsafe(32));b=LiveEventBus(self.root/'bus',tokens)
  self.assertEqual(b.authenticate('Bearer '+tokens['perplexity']),'perplexity')
  b.publish('dot',self.ping('perplexity'))
  self.assertEqual(len(b.read('perplexity',0,0)['events']),1)
  self.assertFalse(b.read('perplexity',0,0)['executionAuthorized'])
  self.assertEqual(b.read('muse',0,0)['events'],[])
 def test_unconfigured_optional_actor_rejected(self):
  b=LiveEventBus(self.root/'bus',self.core)
  with self.assertRaises(ValueError):b.publish('dot',self.ping('bird'))
  with self.assertRaises(ValueError):b.publish('bird',self.ping('dot'))
  with self.assertRaises(ValueError):b.read('bird',0,0)
 def test_reject_unknown_and_duplicate_token(self):
  with self.assertRaises(ValueError):LiveEventBus(self.root/'bad',dict(self.core,attacker=secrets.token_urlsafe(32)))
  with self.assertRaises(ValueError):LiveEventBus(self.root/'dup',dict(self.core,bird=self.core['dot']))
 def test_core_still_required(self):
  tokens={'dot':self.core['dot'],'muse':self.core['muse'],'bird':secrets.token_urlsafe(32)}
  with self.assertRaises(ValueError):LiveEventBus(self.root/'bad',tokens)
 def test_multiple_explicit_optional_actors(self):
  tokens=dict(self.core,perplexity=secrets.token_urlsafe(32),bird=secrets.token_urlsafe(32),ollama=secrets.token_urlsafe(32),nvidia=secrets.token_urlsafe(32))
  b=LiveEventBus(self.root/'bus',tokens)
  b.publish('ollama',self.ping('bird'))
  self.assertEqual(len(b.read('bird',0,0)['events']),1)
  self.assertEqual(b.read('perplexity',0,0)['events'],[])
 def test_handoff_snapshot_rejects_nonstring_actor(self):
  b=LiveEventBus(self.root/'bus',self.core)
  for actor in (['dot'],None,1,True):
   with self.assertRaises(ValueError):b.handoff_ack_snapshot(actor,'p1')
 def test_subclass_key_and_immutable_tokens(self):
  class S(str):pass
  with self.assertRaises(ValueError):LiveEventBus(self.root/'bad',{S('dot'):self.core['dot'],'muse':self.core['muse'],'gemini':self.core['gemini']})
  b=LiveEventBus(self.root/'bus',self.core)
  with self.assertRaises(TypeError):b.tokens['attacker']=secrets.token_urlsafe(32)
if __name__=='__main__':unittest.main()
