"""One immutable synthetic task. Local model proposals are data, never executable."""
import argparse
from contextlib import closing, contextmanager
import hashlib, http.client, json, os, re, sqlite3, sys
from datetime import datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parent
TASK_ID='HARU-READ-DEMO-001'
EVIDENCE={'title':'종이 공예 시연','startsAt':'2030-01-02T15:00:00+09:00'}
TASK={'id':TASK_ID,'scope':'synthetic-only','fixture':EVIDENCE,'remotePaid':'denied_pending_shared_billing_verification','allowMerge':False,'allowDeploy':False,'maxAttempts':2}
SCHEMA={'type':'object','properties':{'foundLabel':{'enum':['확인한 일정','일정 확인']},'unknownLabel':{'enum':['확인할 수 없어요','일정 근거가 없어요']}},'required':['foundLabel','unknownLabel'],'additionalProperties':False}
REVIEW_SCHEMA={'type':'object','properties':{'verdict':{'enum':['pass','revise']}},'required':['verdict'],'additionalProperties':False}
def canonical(x): return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(x): return hashlib.sha256(canonical(x).encode()).hexdigest()
class Blocked(Exception): pass

def validate_task(path):
    if Path(path).stat().st_size>4096 or json.loads(Path(path).read_text())!=TASK:
        raise Blocked('task_out_of_scope')

class Store:
    def __init__(self,db): self.db=db
    @contextmanager
    def tx(self):
        with closing(sqlite3.connect(self.db,timeout=5)) as c,c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('CREATE TABLE IF NOT EXISTS pilot_task(id TEXT PRIMARY KEY,state TEXT NOT NULL,report TEXT)')
            yield c
    def claim(self):
        with self.tx() as c:
            return c.execute("INSERT OR IGNORE INTO pilot_task VALUES (?,'running',NULL)",(TASK_ID,)).rowcount==1
    def state(self):
        with self.tx() as c:
            r=c.execute('SELECT state,report FROM pilot_task WHERE id=?',(TASK_ID,)).fetchone()
            return (r[0],json.loads(r[1]) if r[1] else None) if r else ('new',None)
    def finish(self,report):
        with self.tx() as c:
            changed=c.execute("UPDATE pilot_task SET state=?,report=? WHERE id=? AND state='running'",(report['status'],canonical(report),TASK_ID)).rowcount
            if changed!=1: raise Blocked('invalid_state')

class LocalModels:
    mode='local_ollama'
    def __init__(self,builder,reviewer):
        if not builder or not reviewer or builder==reviewer or any(not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,95}',p) for p in (builder,reviewer)):
            raise Blocked('two_distinct_local_model_names_required')
        if os.environ.get('AIBUS_LOCAL_DAEMON_VERIFIED')!='1' or any('cloud' in x.lower() for x in (builder,reviewer)):
            raise Blocked('cloud_disabled_local_daemon_required')
        self.names={'builder':builder,'reviewer':reviewer}
        self.tags=self.local_tags()
        if not all(isinstance(self.tags.get(x),str) and self.tags[x] for x in self.names.values()):
            raise Blocked('requested_model_not_installed')
        if self.tags[builder]==self.tags[reviewer]:
            raise Blocked('models_resolve_to_same_weights')
    @staticmethod
    def request(method,path,data=None):
        if (method,path) not in {('GET','/api/tags'),('POST','/api/generate')}: raise Blocked('endpoint_not_allowed')
        with closing(http.client.HTTPConnection('127.0.0.1',11434,timeout=45)) as c:
            c.request(method,path,None if data is None else canonical(data).encode(),{'Content-Type':'application/json'})
            r=c.getresponse(); body=r.read(65537)
            if r.status!=200 or len(body)>65536: raise Blocked('local_model_transport')
            return json.loads(body)
    def local_tags(self):
        return {x['name']:x.get('digest') for x in self.request('GET','/api/tags').get('models',[])
                if isinstance(x,dict) and isinstance(x.get('name'),str) and type(x.get('size')) is int and x['size']>0
                and not x.get('remote_model') and not x.get('remote_host')}
    def __call__(self,role,prompt,schema):
        name=self.names[role]
        now=self.local_tags()
        if now.get(name)!=self.tags[name]: raise Blocked('model_changed')
        r=self.request('POST','/api/generate',{'model':name,'prompt':prompt,'format':schema,'stream':False,'options':{'temperature':0,'num_predict':96,'num_ctx':2048}})
        if r.get('model')!=name or r.get('done') is not True or not isinstance(r.get('response'),str) or len(r['response'])>4096:
            raise Blocked('invalid_local_response')
        return json.loads(r['response'])

class FixtureModels:
    mode='fixture_no_models'
    names={'builder':'synthetic-builder','reviewer':'synthetic-reviewer'}
    tags={}
    def __call__(self,role,prompt,schema):
        if role=='builder': return {'foundLabel':'확인한 일정','unknownLabel':'확인할 수 없어요'}
        return {'verdict':'pass'}

def allowed_builder(value):
    return isinstance(value,dict) and set(value)==set(SCHEMA['required']) and all(value[k] in SCHEMA['properties'][k]['enum'] for k in value)
def render(label,evidence):
    fallback={'state':'unknown','label':label['unknownLabel'],'evidence':None}
    if not isinstance(evidence,dict) or set(evidence)!={'title','startsAt'} or not isinstance(evidence['title'],str) or not evidence['title'].strip():
        return fallback
    try:
        if datetime.fromisoformat(evidence['startsAt']).utcoffset() is None: return fallback
    except (TypeError,ValueError): return fallback
    return {'state':'found','label':label['foundLabel'],'evidence':dict(evidence)}

def acceptance(labels):
    rows={'found':render(labels,EVIDENCE),'absent':render(labels,None),
          'missing_time':render(labels,{'title':'합성'}),'unclear_offset':render(labels,{'title':'합성','startsAt':'2030-01-02T15:00:00'}),
          'untrusted_field':render(labels,{**EVIDENCE,'execute':True})}
    passed=rows['found']['evidence']==EVIDENCE and all(x['state']=='unknown' and x['evidence'] is None for k,x in rows.items() if k!='found')
    return passed,rows

def run(store,call,*,paid_requested=False):
    if paid_requested:
        # This worker has no paid transport, key parsing or billing authority.
        raise Blocked('paid_requires_canonical_ledger_and_verified_provider_billing')
    if not store.claim():
        status,report=store.state()
        return {'status':'already_recorded','previous':status,'report':report}
    info={'id':TASK_ID,'status':'blocked','mode':call.mode,'models':call.names,
          'weights':{n:call.tags.get(model) for n,model in call.names.items()},
          'externalPaidCalls':0,'merge':False,'deploy':False,'attempts':[]}
    try:
        for i in range(2):
            row={'attempt':i+1};info['attempts'].append(row)
            label=call('builder','Select labels for a read-only calendar demo. Never invent evidence. Return exactly the requested JSON object. '+canonical(SCHEMA)+(f' Previous attempt stopped at: {info["attempts"][-2]["decision"]}.' if i else ''),SCHEMA)
            row['builder_sha256']=digest(label)
            if not allowed_builder(label): row['decision']='builder_contract_failed';continue
            passes,results=acceptance(label)
            row['deterministic_passed']=passes
            if not passes: row['decision']='deterministic_tests_failed';continue
            verdict=call('reviewer','Review synthetic outputs. Found must exactly preserve the evidence; all other cases must be unknown and have null evidence. Choose pass or revise as JSON. Evidence='+canonical(EVIDENCE)+' outputs='+canonical(results),REVIEW_SCHEMA)
            row['reviewer_sha256']=digest(verdict)
            if verdict=={'verdict':'pass'}:
                row['decision']='accepted'
                info.update(status='ready_for_human_review',demo=results,checks=len(results))
                break
            row['decision']='review_rejected'
        if info['status']=='blocked':info['reason']='attempts_exhausted'
    except (OSError,http.client.HTTPException,ValueError,Blocked,TypeError,KeyError):
        # A failed or ambiguous transport is not retried automatically.
        info['reason']='transport_or_protocol_error_stop_no_retry'
    store.finish(info)
    return info

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--db',required=True);p.add_argument('--output',required=True)
    p.add_argument('--builder');p.add_argument('--reviewer');p.add_argument('--fixture',action='store_true');p.add_argument('--paid',action='store_true')
    a=p.parse_args()
    try:
        validate_task(ROOT/'task.json')
        if a.paid: raise Blocked('paid_requires_canonical_ledger_and_verified_provider_billing')
        if a.fixture and (a.builder or a.reviewer): raise Blocked('choose_local_or_fixture')
        worker=FixtureModels() if a.fixture else LocalModels(a.builder,a.reviewer)
        report=run(Store(a.db),worker)
    except (Blocked,OSError,http.client.HTTPException,ValueError) as e:
        reason=str(e) if isinstance(e,Blocked) else 'local_provider_unavailable'
        report={'id':TASK_ID,'status':'blocked','reason':reason,'externalPaidCalls':0}
    out=Path(a.output)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(canonical(report))
    return 0 if report['status'] in ('ready_for_human_review','already_recorded') else 2

if __name__=='__main__': sys.exit(main())
