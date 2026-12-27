import json,pathlib,subprocess,sys,tempfile,unittest
ROOT=pathlib.Path(__file__).parent
sys.path.insert(0,str(ROOT/'haru-tools'))
from backlog_progress import load_catalogs,progress,CATALOGS
S='a'*40
def receipt(task,eid,**kw):
    row=dict(task_id=task,staging_sha=S,commit_sha='b'*40,evidence_id=eid,outcome='passed',independent_review=True)
    row.update(kw);return row
class BacklogProgress(unittest.TestCase):
    def setUp(self):
        self.tasks,self.order=load_catalogs([ROOT/'personal-agent'/'backlog'/p for p in CATALOGS])
    def report(self,*rows):
        return progress(self.tasks,self.order,dict(staging_sha=S,receipts=list(rows)))
    def test_canonical_denominator_empty(self):
        r=self.report()
        self.assertEqual(r['catalog_item_count'],372)
        self.assertEqual(r['recorded_complete_count'],0)
        self.assertEqual(r['counts']['no_evidence'],372)
        self.assertFalse(r['independently_verified_by_this_tool'])
    def test_dependency_and_dedup(self):
        a=receipt('H300-001','a');b=receipt('H300-002','b')
        self.assertEqual(self.report(b)['states']['H300-002'],'dependency_blocked')
        self.assertEqual(self.report(a,a,b)['recorded_complete_count'],2)
    def test_stale_review_failure_conflict(self):
        r=self.report(receipt('H300-001','a',staging_sha='c'*40),
                      receipt('H300-006','b',independent_review=False),
                      receipt('H300-011','c',outcome='failed'),
                      receipt('H300-016','d'),receipt('H300-016','e',outcome='failed'))
        self.assertEqual(r['states']['H300-001'],'stale')
        self.assertEqual(r['states']['H300-006'],'awaiting_review')
        self.assertEqual(r['states']['H300-011'],'failed')
        self.assertEqual(r['states']['H300-016'],'conflicting_evidence')
        self.assertEqual(r['recorded_complete_count'],0)
    def test_reused_evidence_identity_rejected(self):
        with self.assertRaises(ValueError):self.report(receipt('H300-001','a'),receipt('H300-006','a'))
    def test_invalid_catalog_cycle(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'x.json'
            p.write_text(json.dumps({'order':['a','b'],'items':[{'id':'a','depends_on':['b']},{'id':'b','depends_on':['a']}]}))
            with self.assertRaises(ValueError):load_catalogs([p])
    def test_package_planning_frontier(self):
        p=ROOT/'haru-tools/backlog_progress.py'
        def run(rows):
            r=subprocess.run([sys.executable,str(p),'--packages'],input=json.dumps({'staging_sha':S,'receipts':rows}).encode(),capture_output=True,check=True)
            return json.loads(r.stdout)
        empty=run([]);self.assertEqual(empty['package_count'],78)
        self.assertEqual(sum(x['task_count'] for x in empty['packages']),372)
        self.assertEqual(len(empty['review_batch']),4);self.assertEqual(len({x['package_id'] for x in empty['review_batch']}),4)
        self.assertTrue(all(x['phase']=='P0' for x in empty['review_batch']))
        self.assertFalse(empty['execution_authorized']);self.assertFalse(empty['independently_verified_by_this_tool'])
        r=run([receipt('UX-01-1','a'),receipt('UX-02-1','b',outcome='pending'),receipt('UX-03-1','c',outcome='failed')])
        ix={x['package_id']:x for x in r['packages']}
        self.assertEqual(ix['UX-01-1']['recorded_complete_count'],1)
        self.assertEqual(ix['UX-01-1']['review_frontier'],['UX-01-2'])
        self.assertEqual(ix['UX-02-1']['review_frontier'],[])
        self.assertEqual(ix['UX-03-1']['review_frontier'],[])
        self.assertEqual(ix['UX-02-1']['task_states']['UX-02-1'],'awaiting_review')

    def test_cli(self):
        p=ROOT/'haru-tools/backlog_progress.py'
        r=subprocess.run([sys.executable,str(p)],input=json.dumps({'staging_sha':S,'receipts':[]}).encode(),capture_output=True,check=True)
        self.assertEqual(json.loads(r.stdout)['catalog_item_count'],372)
        bad=subprocess.run([sys.executable,str(p)],input=b'{"staging_sha":"x","receipts":[]}',capture_output=True)
        self.assertEqual(bad.returncode,2);self.assertFalse(bad.stdout)
