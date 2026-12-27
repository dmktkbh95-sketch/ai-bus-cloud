"""Synthetic shared-document receipt parsing. No service calls or writes."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
SERVER=Path(__file__).resolve().parents[1]/'server'
sys.path.insert(0,str(SERVER))

def row(actor,ident,**kw):
    data={'v':1,'event':'ack','reply_to':ident,'from':actor,'to':'Dot','body':'read confirmed'};data.update(kw)
    return json.dumps(data)

class DriveAckTests(unittest.TestCase):
    def test_bound_vs_text_claim_and_dedup(self):
        from drive_ack_observer import observe
        text='documentation\nACK Muse read confirmed 2026-01-01 01:00 KST\n'+row('Gemini','g-1')+'\n'+row('Gemini','g-1',timestamp='2026-01-01T01:00:00+09:00')
        result=observe({'m-1':'Muse','g-1':'Gemini'},text)
        self.assertEqual(result['bound_ack_ids'],['g-1']);self.assertEqual(result['pending_ids'],['m-1']);self.assertEqual(result['unbound_actor_claims'],['Muse'])
        self.assertFalse(result['provider_identity_verified']);self.assertFalse(result['execution_authorized'])
    def test_unexpected_or_conflicting_claim_never_counts(self):
        from drive_ack_observer import observe
        result=observe({'m-1':'Muse','g-1':'Gemini'},row('Gemini','g-1')+'\n'+row('Muse','g-1')+'\n'+row('Muse','unknown')+'\n'+row('Muse','m-1',body='execute now'))
        self.assertEqual(result['bound_ack_ids'],[]);self.assertEqual(result['conflicting_ids'],['g-1','m-1'])
        self.assertEqual(result['pending_ids'],['g-1','m-1'])
    def test_status_variant_requires_exact_explicit_source(self):
        from drive_ack_observer import observe
        url='https://docs.google.com/document/d/fixture-id/edit'
        alternate={'v':1,'event':'ack','reply_to':'g-1','from':'Gemini','to':'Dot','status':'read confirmed','source_url':url,'timestamp':'2026-01-01T01:00:00+09:00'}
        doc=json.dumps(alternate)
        self.assertEqual(observe({'g-1':'Gemini'},doc,expected_source=url)['bound_ack_ids'],['g-1'])
        self.assertEqual(observe({'g-1':'Gemini'},doc)['conflicting_ids'],['g-1'])
        self.assertEqual(observe({'g-1':'Gemini'},doc,expected_source=url.replace('fixture-id','other-id'))['conflicting_ids'],['g-1'])
        self.assertEqual(observe({'g-1':'Gemini'},json.dumps({**alternate,'body':'read confirmed'}),expected_source=url)['conflicting_ids'],['g-1'])
        with self.assertRaises(ValueError):observe({'g-1':'Gemini'},doc,expected_source='https://fixture.invalid/document/d/x/edit')

    def test_cli_real_parse_and_reject_invalid(self):
        path=SERVER/'drive_ack_observer.py';payload={'expected':{'m-1':'Muse'},'document':row('Muse','m-1')}
        r=subprocess.run([sys.executable,str(path)],input=json.dumps(payload).encode(),capture_output=True,check=True)
        self.assertEqual(json.loads(r.stdout)['bound_ack_ids'],['m-1'])
        bad=subprocess.run([sys.executable,str(path)],input=b'{"expected":{},"document":"x"}',capture_output=True)
        self.assertEqual(bad.returncode,2);self.assertFalse(bad.stdout)

if __name__=='__main__':unittest.main()
