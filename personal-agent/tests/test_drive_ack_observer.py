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
        text='documentation\nACK Muse read confirmed 2026-01-01 01:00 KST\n'+row('Gemini','g-1')+'\n'+row('Gemini','g-1',timestamp='fixture')
        result=observe({'m-1':'Muse','g-1':'Gemini'},text)
        self.assertEqual(result['bound_ack_ids'],['g-1']);self.assertEqual(result['pending_ids'],['m-1']);self.assertEqual(result['unbound_actor_claims'],['Muse'])
        self.assertFalse(result['provider_identity_verified']);self.assertFalse(result['execution_authorized'])
    def test_unexpected_or_conflicting_claim_never_counts(self):
        from drive_ack_observer import observe
        result=observe({'m-1':'Muse','g-1':'Gemini'},row('Gemini','g-1')+'\n'+row('Muse','g-1')+'\n'+row('Muse','unknown')+'\n'+row('Muse','m-1',body='execute now'))
        self.assertEqual(result['bound_ack_ids'],[]);self.assertEqual(result['conflicting_ids'],['g-1','m-1'])
        self.assertEqual(result['pending_ids'],['g-1','m-1'])
    def test_cli_real_parse_and_reject_invalid(self):
        path=SERVER/'drive_ack_observer.py';payload={'expected':{'m-1':'Muse'},'document':row('Muse','m-1')}
        r=subprocess.run([sys.executable,str(path)],input=json.dumps(payload).encode(),capture_output=True,check=True)
        self.assertEqual(json.loads(r.stdout)['bound_ack_ids'],['m-1'])
        bad=subprocess.run([sys.executable,str(path)],input=b'{"expected":{},"document":"x"}',capture_output=True)
        self.assertEqual(bad.returncode,2);self.assertFalse(bad.stdout)

if __name__=='__main__':unittest.main()
