"""Server launcher for the pinned AI-BUS HARU synthetic job, no paid transport."""
import argparse
import json
import os
from pathlib import Path
import tempfile
from . import pilot

def receipt(path,data):
    with tempfile.NamedTemporaryFile('w',encoding='utf8',dir=path.parent,delete=False) as tmp:
        temp=Path(tmp.name)
        try:
            json.dump(data,tmp,ensure_ascii=False,indent=2)
            tmp.write('\n');tmp.flush();os.fsync(tmp.fileno())
        except BaseException:
            temp.unlink(missing_ok=True);raise
    try:
        os.replace(temp,path)
        fd=os.open(path.parent,os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
    finally: temp.unlink(missing_ok=True)

def run(state, env=None, make_models=pilot.LocalModels):
    env=os.environ if env is None else env
    state=Path(state)
    if not state.is_absolute() or not state.is_dir():
        raise pilot.Blocked('existing_absolute_persistent_state_directory_required')
    store=pilot.Store(state/'job.sqlite')
    status,existing=store.state()
    # Inspect state before even asking the daemon for metadata.
    if status=='running':
        return {'id':pilot.TASK_ID,'status':'blocked','reason':'previous_claim_incomplete_manual_review','externalPaidCalls':0}
    if existing is not None:
        # Reconstruct a lost receipt from the committed ledger without rerunning.
        if not (state/'result.json').is_file(): receipt(state/'result.json',existing)
        return existing
    if env.get('AIBUS_SERVER_ENABLE')!='1':
        return {'id':pilot.TASK_ID,'status':'blocked','reason':'server_operator_enable_required','externalPaidCalls':0}
    if env.get('AIBUS_PAID_MODE','off')!='off':
        return {'id':pilot.TASK_ID,'status':'blocked','reason':'paid_requires_canonical_billing_executor','externalPaidCalls':0}
    pilot.validate_task(pilot.ROOT/'task.json')
    models=make_models(env.get('AIBUS_BUILDER'),env.get('AIBUS_REVIEWER'))
    result=pilot.run(store,models)
    if result.get('status')=='already_recorded':
        result=result.get('report') or {'id':pilot.TASK_ID,'status':'blocked','reason':'another_worker_owns_claim','externalPaidCalls':0}
        if result.get('reason')=='another_worker_owns_claim': return result
    receipt(state/'result.json',result)
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--state-dir',default=os.environ.get('STATE_DIRECTORY'))
    a=p.parse_args()
    try:
        result=run(a.state_dir or '')
    except (OSError,ValueError,pilot.Blocked):
        result={'id':pilot.TASK_ID,'status':'blocked','reason':'preflight_or_local_runtime_unavailable','externalPaidCalls':0}
    print(pilot.canonical(result))
    return 0 if result.get('status')=='ready_for_human_review' else 2
if __name__=='__main__': raise SystemExit(main())
