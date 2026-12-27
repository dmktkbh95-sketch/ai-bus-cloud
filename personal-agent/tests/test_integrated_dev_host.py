import fcntl
import json
import subprocess
import os
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import autonomous_dev as d
import autonomous_coordinator as c
from integrated_dev_host import IntegratedDevHost, Route, authorized_status

class FakeProvider:
    """Test double only, never used in deployed host."""
    def __init__(self):
        self.calls=[]
        self.bad=False
        self.fail=False
    def choose(self,provider,model):
        return provider,model
    def chat(self,context,provider,model):
        self.calls.append((provider,model,context))
        if self.fail:raise TimeoutError("uncertain test transport")
        if provider=="ollama":
            reply="def helper(x): return x+1"
        else:
            body=json.loads(context["messages"][0]["content"])
            reply=json.dumps({"candidate_digest":body["candidate_digest"],"verdict":"accept"})
        return {"reply":reply,"provider":"unexpected" if self.bad else provider,
                "model":model,"external":provider!="ollama"}

class HostTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name).resolve()
        self.provider=FakeProvider()
        self.quota=True
        self.reservations=[]
        self.published=[]
        self.entries=tuple(c.Entry(d.ReviewedTask(
            "task"+str(i),"Review helper "+str(i),
            "personal-agent/research/autonomous_candidates/helper_"+str(i)+".py",
            "def helper(x): return x","Must return x+1","a"*40,"ollama","groq"),
            () if i==1 else ("task1",),i) for i in (1,2))
    def tearDown(self):
        self.tmp.cleanup()
    def reserve(self,provider,model,digest):
        self.reservations.append((provider,model,digest))
        return self.quota
    def verify(self,t,code,h):
        return {"ok":True,"candidate_digest":h,"receipt_digest":"b"*64,
                "isolated":True,"network_disabled":True,"fixed_tests":True}
    def publish(self,t,code,h,receipt):
        self.published.append(t["task_id"])
        return {"ok":True,"candidate_digest":h,"receipt_digest":"c"*64,
                "draft_only":True,"operational":False}
    def host(self,**kw):
        return IntegratedDevHost(self.root,self.entries,
            kw.get("pin",c.policy_digest(self.entries)),
            kw.get("routes",{"ollama":Route("ollama","test-local"),"groq":Route("groq","test-free")}),
            quota_reserve=self.reserve,sandbox_verify=self.verify,publish_draft=self.publish,
            provider_module=self.provider)
    def test_two_tasks_restart_and_real_adapter_contract(self):
        h=self.host()
        self.assertEqual(h.run_once()["state"],"disabled")
        self.assertEqual(h.run_once(enabled=True)["task_id"],"task1")
        self.assertEqual(self.host().run_once(enabled=True)["task_id"],"task2")
        self.assertEqual(h.run_once(enabled=True)["state"],"idle")
        self.assertEqual(self.published,["task1","task2"])
        self.assertEqual(len(self.provider.calls),4)
        self.assertEqual(len(self.reservations),4)
        self.assertEqual(h.status()["states"],{"completed":2})
        self.assertTrue(all(call[2]["memories"]==[] for call in self.provider.calls))
    def test_quota_denied_no_calls_no_retry(self):
        self.quota=False
        h=self.host()
        self.assertEqual(h.run_once(enabled=True)["state"],"review_required")
        self.assertEqual(self.host().run_once(enabled=True)["state"],"reconciliation_required")
        self.assertEqual(self.provider.calls,[])
        self.assertEqual(len(self.reservations),1)
    def test_ambiguous_transport_no_replay(self):
        self.provider.fail=True
        h=self.host()
        self.assertEqual(h.run_once(enabled=True)["state"],"review_required")
        self.assertEqual(self.host().run_once(enabled=True)["state"],"reconciliation_required")
        self.assertEqual(len(self.provider.calls),1)
        self.assertEqual(self.published,[])
    def test_provider_mismatch_never_published(self):
        self.provider.bad=True
        self.assertEqual(self.host().run_once(enabled=True)["state"],"review_required")
        self.assertEqual(self.published,[])
    def test_auth_no_leak(self):
        h=self.host(); key="k"*32
        self.assertEqual(authorized_status(h,None,key)[0],401)
        self.assertEqual(authorized_status(h,"Bearer wrong",key)[0],401)
        self.assertEqual(authorized_status(h,"Bearer "+key,"")[0],503)
        status,body=authorized_status(h,"Bearer "+key,key)
        self.assertEqual(status,200)
        self.assertNotIn("task1",json.dumps(body))
        self.assertNotIn(key,json.dumps(body))
    def test_policy_and_route_validation(self):
        with self.assertRaises(PermissionError):self.host(pin="0"*64)
        with self.assertRaises(ValueError):self.host(routes={"ollama":Route("ollama","test-local")})
    def test_private_state_required(self):
        h=self.host()
        os.chmod(self.root,0o755)
        try:
            with self.assertRaises(PermissionError):h.run_once(enabled=True)
        finally:os.chmod(self.root,0o700)
        self.assertEqual(self.provider.calls,[])
    def test_actual_fixed_verifier_blocks_wrong_code(self):
        from fixed_candidate_verifier import FixedCandidateVerifier, Case, Suite, catalog_digest
        suites=tuple(Suite(d.digest(d.canonical(e.task.payload())),"helper",1,
            (Case((0,),1),Case((2,),3),Case((-3,),-2))) for e in self.entries)
        verifier=FixedCandidateVerifier(suites,trusted_digest=catalog_digest(suites))
        h=IntegratedDevHost(self.root,self.entries,c.policy_digest(self.entries),
            {"ollama":Route("ollama","test-local"),"groq":Route("groq","test-free")},
            quota_reserve=self.reserve,sandbox_verify=verifier,publish_draft=self.publish,
            provider_module=self.provider)
        self.assertEqual(h.run_once(enabled=True)["state"],"completed")
        original=self.provider.chat
        def incorrect(context,provider,model):
            result=original(context,provider,model)
            if provider=="ollama":result["reply"]="def helper(x): return x"
            return result
        self.provider.chat=incorrect
        self.assertEqual(h.run_once(enabled=True)["state"],"review_required")
        self.assertEqual(self.published,["task1"])
        self.assertEqual(h.run_once(enabled=True)["state"],"reconciliation_required")

    def test_diagnostic_on_worker_tick_and_status(self):
        h=self.host()
        result=h.run_once(enabled=True)
        self.assertEqual(result["diagnosis"]["ledgerCompleted"],1)
        self.assertFalse(result["diagnosis"]["productionVerified"])
        self.assertEqual(h.status()["diagnosis"]["readyUnadmitted"],1)
        self.assertEqual(len(self.provider.calls),2)
    def test_corrupt_completion_blocks_child_without_model_calls(self):
        h=self.host()
        self.assertEqual(h.run_once(enabled=True)["state"],"completed")
        con=h._open_jobs()
        try:
            with con:
                con.execute("UPDATE autonomous_candidate_jobs SET draft_receipt=test_receipt")
        finally:
            con.close()
        result=h.run_once(enabled=True)
        self.assertEqual(result["state"],"policy_blocked")
        self.assertEqual(result["calls"],0)
        self.assertEqual(result["diagnosis"]["findings"][0]["code"],"completion_receipt_inconsistent")
        self.assertEqual(len(self.provider.calls),2)
        self.assertEqual(self.published,["task1"])
    def test_other_process_lock_blocks_tick_and_exit_releases(self):
        h=self.host()
        lock=self.root/"candidate-tick.lock"
        fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600)
        os.close(fd)
        program=("import fcntl,sys; "
                 "f=open(sys.argv[1],'r+'); "
                 "fcntl.flock(f,fcntl.LOCK_EX); "
                 "print('locked',flush=True); sys.stdin.read()")
        p=subprocess.Popen([sys.executable,"-c",program,str(lock)],
                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        try:
            self.assertEqual(p.stdout.readline().strip(),"locked")
            self.assertEqual(h.run_once(enabled=True),{"state":"worker_busy","calls":0})
            self.assertEqual(self.provider.calls,[])
            self.assertEqual(self.reservations,[])
            self.assertEqual(self.published,[])
        finally:
            p.kill()
            p.communicate(timeout=5)
        # A fresh host sees the same durable queue after the owner dies.
        self.assertEqual(self.host().run_once(enabled=True)["task_id"],"task1")
        self.assertEqual(self.host().run_once(enabled=True)["task_id"],"task2")
        self.assertEqual(self.published,["task1","task2"])

    def test_exception_releases_lock_without_replaying_effect(self):
        h=self.host()
        original=h._run_locked_tick
        def fail():
            raise RuntimeError("pre-tick failure")
        h._run_locked_tick=fail
        with self.assertRaises(RuntimeError):
            h.run_once(enabled=True)
        h._run_locked_tick=original
        self.assertEqual(self.host().run_once(enabled=True)["task_id"],"task1")
        self.assertEqual(self.published,["task1"])

    def test_autonomous_batch_advances_dependencies_with_one_request(self):
        from fixed_candidate_verifier import FixedCandidateVerifier, Case, Suite, catalog_digest
        suites=tuple(Suite(d.digest(d.canonical(e.task.payload())),"helper",1,
            (Case((0,),1),Case((2,),3),Case((-3,),-2))) for e in self.entries)
        h=IntegratedDevHost(self.root,self.entries,c.policy_digest(self.entries),
            {"ollama":Route("ollama","test-local"),"groq":Route("groq","test-free")},
            quota_reserve=self.reserve, sandbox_verify=FixedCandidateVerifier(suites,trusted_digest=catalog_digest(suites)),
            publish_draft=self.publish,provider_module=self.provider)
        result=h.run_batch(enabled=True,max_cycles=4)
        self.assertEqual((result["completed"],result["calls"],result["stop_reason"]),(2,4,"idle"))
        self.assertEqual(self.published,["task1","task2"])
        self.assertEqual(h.status()["states"],{"completed":2})
        again=self.host().run_batch(enabled=True,max_cycles=4)
        self.assertEqual((again["completed"],again["calls"],again["stop_reason"]),(0,0,"idle"))
        self.assertEqual(len(self.provider.calls),4)

    def test_autonomous_batch_respects_limit_and_resume(self):
        h=self.host()
        self.assertEqual(h.run_batch(),{"state":"disabled","calls":0})
        for bad in (True,0,17,1.5):
            with self.assertRaises(ValueError):h.run_batch(enabled=True,max_cycles=bad)
        self.assertEqual(self.provider.calls,[])
        one=h.run_batch(enabled=True,max_cycles=1)
        self.assertEqual((one["completed"],one["stop_reason"]),(1,"cycle_limit"))
        two=self.host().run_batch(enabled=True,max_cycles=1)
        self.assertEqual((two["completed"],two["stop_reason"]),(1,"cycle_limit"))
        self.assertEqual(self.published,["task1","task2"])

    def test_autonomous_batch_stops_on_uncertain_model_effect(self):
        self.provider.fail=True
        first=self.host().run_batch(enabled=True,max_cycles=8)
        self.assertEqual((first["completed"],first["stop_reason"]),(0,"review_required"))
        self.assertEqual(len(self.provider.calls),1)
        later=self.host().run_batch(enabled=True,max_cycles=8)
        self.assertEqual(later["stop_reason"],"reconciliation_required")
        self.assertEqual(len(self.provider.calls),1)
        self.assertEqual(self.published,[])

    def test_autonomous_batch_holds_existing_tick_lock_across_tasks(self):
        competing=[]
        old_publish=self.publish
        def publish(task, code, digest, receipt):
            competing.append(self.host().run_once(enabled=True))
            return old_publish(task,code,digest,receipt)
        h=IntegratedDevHost(self.root,self.entries,c.policy_digest(self.entries),
            {"ollama":Route("ollama","test-local"),"groq":Route("groq","test-free")},
            quota_reserve=self.reserve,sandbox_verify=self.verify,publish_draft=publish,
            provider_module=self.provider)
        result=h.run_batch(enabled=True,max_cycles=4)
        self.assertEqual(result["completed"],2)
        self.assertEqual(competing,[{"state":"worker_busy","calls":0}]*2)
        self.assertEqual(self.published,["task1","task2"])

    def test_autonomous_batch_continues_independent_work_after_known_rejection(self):
        third=c.Entry(d.ReviewedTask("task3","Independent helper","personal-agent/research/autonomous_candidates/helper_3.py", "def helper(x): return x", "Must return x+1", "a"*40,"ollama","groq"),(),3)
        self.entries=(*self.entries,third)
        original=self.provider.chat
        def rejecting(context,provider,model):
            result=original(context,provider,model)
            if provider=="groq":
                payload=json.loads(context["messages"][0]["content"])
                if payload["task"]["task_id"]=="task1":
                    result["reply"]=json.dumps({"candidate_digest":payload["candidate_digest"],"verdict":"reject"})
            return result
        self.provider.chat=rejecting
        h=self.host(); result=h.run_batch(enabled=True,max_cycles=5)
        self.assertEqual((result["completed"],result["review_rejected"],result["stop_reason"]),(1,1,"waiting_dependencies"))
        self.assertEqual(self.published,["task3"])
        self.assertEqual(h.status()["states"],{"blocked":1,"not_admitted":1,"completed":1})


    def test_autonomous_batch_stops_after_completion_when_diagnosis_unavailable(self):
        import sqlite3
        from unittest.mock import patch
        original=c.diagnose
        observations=[]
        def diagnose(*args,**kwargs):
            observations.append(1)
            if len(observations)==2:
                raise sqlite3.Error("synthetic diagnostic unavailable")
            return original(*args,**kwargs)
        h=self.host()
        with patch.object(c,"diagnose",side_effect=diagnose):
            result=h.run_batch(enabled=True,max_cycles=4)
        self.assertEqual((result["completed"],result["calls"],result["stop_reason"]),(1,2,"diagnostic_blocked"))
        self.assertEqual(self.published,["task1"])
        self.assertEqual(h.status()["states"],{"completed":1,"not_admitted":1})
        later=self.host().run_batch(enabled=True,max_cycles=4)
        self.assertEqual((later["completed"],later["stop_reason"]),(1,"idle"))
        self.assertEqual(self.published,["task1","task2"])
        self.assertEqual(len(self.provider.calls),4)

if __name__=="__main__":unittest.main()
