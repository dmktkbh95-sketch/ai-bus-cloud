"""Fake billing and fake transport only."""
import tempfile,unittest
from pathlib import Path
from budget_ledger import Ledger,BudgetError,periods
from budgeted_pilot import execute_pilot
class Providers(unittest.TestCase):
 def setUp(self):
    temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
    self.ledger=Ledger(Path(temp.name)/'fixture.sqlite')
    self.hit=[]
    self.env={'OPENAI_API_KEY':'openai-fixture','OPENAI_MODEL':'fixture-o',
              'ANTHROPIC_API_KEY':'anthropic-fixture','ANTHROPIC_MODEL':'fixture-c',
              'GEMINI_API_KEY':'gemini-fixture','GEMINI_MODEL':'fixture-g'}
    for key in periods(): self.ledger.seed(key,{'openai':0,'claude':0,'gemini':0},'synthetic only')
 def network(self,url,h,b,timeout):
    self.hit.append((url,b))
    self.assertEqual(self.ledger.status()['unreconciled_or_overrun'],1)
    if 'anthropic.com' in url:
      self.assertEqual(b['max_tokens'],32)
      return {'content':[{'type':'text','text':'fixture-clause'}],'usage':{'input_tokens':6,'output_tokens':2}}
    if 'googleapis.com' in url:
      self.assertEqual(b['generationConfig']['maxOutputTokens'],32)
      return {'candidates':[{'content':{'parts':[{'text':'fixture-gemini'}]}}],'usageMetadata':{'promptTokenCount':6,'candidatesTokenCount':2}}
    self.assertEqual(b['max_completion_tokens'],32)
    return {'choices':[{'message':{'content':'fixture-openai'}}],'usage':{'prompt_tokens':6,'completion_tokens':2}}
 def request(self,p,token,model,**kw):
    opts={'provider':p,'cap':32,'bound_krw':50,'approved_model':model,'activation_verified':True,'env':self.env,'transport':self.network}
    return execute_pilot(self.ledger,token,'Synthetic HARU read-only fixture',**(opts|kw))
 def test_three_use_one_ledger_without_overlap(self):
    for x,p,m in [('id-o','openai','fixture-o'),('id-c','claude','fixture-c'),('id-g','gemini','fixture-g')]:
        r=self.request(p,x,m)
        self.assertEqual((r['result']['provider'],r['result']['ok']),(p,True))
        self.assertIsNone(r['actual_cost_krw'])
        with self.assertRaisesRegex(BudgetError,'unreconciled'):
            self.request('claude','next-not-sent','fixture-c')
        self.ledger.settle(x,18,'synthetic billing proof')
    self.assertEqual([u.split('/')[2] for u,_ in self.hit],['api.openai.com','api.anthropic.com','generativelanguage.googleapis.com'])
    self.assertEqual(self.ledger.status()['day_charged_or_reserved_krw'],54)
 def test_cannot_enable_unapproved_provider(self):
    for p in ('groq','openrouter','deepseek',[],None):
        with self.assertRaisesRegex(BudgetError,'provider_not_approved'):
            self.request(p,'a','fixture')
    self.assertEqual(self.hit,[])
 def test_gemini_model_pin_mismatch_no_network(self):
    with self.assertRaisesRegex(BudgetError,'model_or_credential'):
        self.request('gemini','a','wrong')
    self.assertEqual(self.hit,[])
 def test_no_external_without_activation(self):
    with self.assertRaisesRegex(BudgetError,'activation_not_verified'):
        self.request('claude','a','fixture-c',activation_verified=False)
    self.assertEqual(self.hit,[])
 def test_ambiguous_claude_call_keeps_hold_against_gemini(self):
    def timeout(*args): raise TimeoutError()
    r=self.request('claude','a','fixture-c',transport=timeout)
    self.assertFalse(r['result']['ok'])
    with self.assertRaisesRegex(BudgetError,'unreconciled'):
        self.request('gemini','b','fixture-g')
    self.assertEqual(self.hit,[])
