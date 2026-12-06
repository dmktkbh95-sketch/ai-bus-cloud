"""T24 labelled regression harness. Pass means expected output matched, not merely no exception."""
from deepseek_uncertainty import Evidence, estimate
from deepseek_review import Receipt, ActionClaim, detect, analyze_failures

def evaluate(cases):
    if not isinstance(cases,(list,tuple)) or not 1<=len(cases)<=1024:
        raise ValueError("invalid_cases")
    seen=set(); results=[]
    for case in cases:
        cid=case.get("case_id") if isinstance(case,dict) else None
        if not isinstance(cid,str) or not cid or len(cid)>80 or cid in seen:
            raise ValueError("invalid_case_id")
        seen.add(cid)
        module=case.get("module")
        try:
            if "expected" not in case: raise ValueError("missing_expected")
            data=case["input"]
            if module=="uncertainty":
                actual=estimate(data["claim"],[Evidence(**e) for e in data.get("evidence",[])]).decision.value
            elif module=="hallucination":
                r=detect(data["answer"],data.get("evidence_ids",[]),
                         [Receipt(**r) for r in data.get("receipts",[])],
                         [ActionClaim(**c) for c in data.get("action_claims",[])],
                         data.get("cited_ids",[]))
                actual=sorted(f.reason for f in r["findings"])
            elif module=="failure":
                actual=[i["recommendation"] for i in analyze_failures(data["rows"])["items"]]
            else: raise ValueError("unknown_module")
            ok=actual==case["expected"]
            reason="expected_match" if ok else "expected_mismatch"
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            ok=False; reason="invalid_or_failed_case"
        # Do not emit arbitrary expected/actual values or exception text.
        results.append({"case_id":cid,"ok":ok,"reason":reason})
    passed=sum(r["ok"] for r in results)
    return {"total":len(results),"passed":passed,"failed":len(results)-passed,"results":results}
