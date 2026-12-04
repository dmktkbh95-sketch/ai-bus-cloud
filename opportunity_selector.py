"""Deterministic, offline opportunity ranking. Never executes a task."""
import json
from pathlib import Path
def rank(items, active=0, existing_ids=()):
    if type(active) is not int or active < 0:
        raise ValueError("invalid active count")
    seen=set(existing_ids)
    eligible=[]
    if active>=2:
        return []
    for item in items:
        id=item.get("id")
        if not isinstance(id,str) or not id or id in seen:
            continue
        seen.add(id)
        if item.get("state")!="ready" or item.get("dependency_ready") is not True:
            continue
        if type(item.get("cost_krw")) is not int or item["cost_krw"]!=0 or item.get("external_action") is not False:
            continue
        if not item.get("evidence") or not item.get("next"):
            continue
        values=[item.get(k) for k in ("impact","confidence","urgency","effort")]
        if any(type(v) is not int or not 1<=v<=5 for v in values):
            continue
        impact,confidence,urgency,effort=values
        score=3*impact+2*confidence+2*urgency-effort
        eligible.append({"id":id,"title":item.get("title"),"score":score,"next":item["next"]})
    return sorted(eligible,key=lambda r:(-r["score"],r["id"]))
def choose(items,active=0,existing_ids=()):
    result=rank(items,active,existing_ids)
    return result[0] if result else None
if __name__=="__main__":
    data=json.loads(Path(__file__).with_name("OPPORTUNITIES.json").read_text())
    print(json.dumps({"selection":choose(data["items"]),"ranking":rank(data["items"]),"mode":"planning_only"},ensure_ascii=False,indent=2))
