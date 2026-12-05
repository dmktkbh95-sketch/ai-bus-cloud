"""Offline, validation-only answerability gate. Never grants execution permission."""
import argparse
import json
import math
import hashlib
from pathlib import Path

# Fixed candidate grid; multiplicity is accounted for before inspecting labels.
GRID = (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99)

def check(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError('nonempty row list required')
    seen = set()
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get('family'), str) or not r['family'].strip():
            raise ValueError('family required')
        key = r.get('id')
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise ValueError('unique id required')
        seen.add(key)
        if type(r.get('answerable')) is not bool:
            raise ValueError('boolean gold answerable required')
        p = r.get('p_answerable')
        if type(p) not in (int, float) or not math.isfinite(p) or not 0 <= p <= 1:
            raise ValueError('finite probability in [0,1] required')
    return rows

def upper(k, n, alpha):
    """One-sided exact binomial upper bound, using log-sum-exp CDF."""
    if not 0 <= k <= n or not 0 < alpha < 1:
        raise ValueError('invalid bound inputs')
    if n == 0 or k == n:
        return 1.0
    if k == 0:
        return -math.expm1(math.log(alpha) / n)
    lo, hi = k/n, 1.0
    coeff = [math.lgamma(n+1)-math.lgamma(i+1)-math.lgamma(n-i+1) for i in range(k+1)]
    for _ in range(55):
        p = (lo+hi)/2
        terms = [c+i*math.log(p)+(n-i)*math.log1p(-p) for i,c in enumerate(coeff)]
        m = max(terms)
        if m+math.log(sum(math.exp(t-m) for t in terms)) > math.log(alpha):
            lo = p
        else:
            hi = p
    return hi

def measure(rows, threshold, alpha):
    accepted = [r for r in rows if threshold is not None and r['p_answerable'] >= threshold]
    negative = [r for r in rows if not r['answerable']]
    # Family is the unit, not paraphrase count. A family fails if ANY negative is accepted.
    neg_families = {r['family'] for r in negative}
    bad_families = {r['family'] for r in accepted if not r['answerable']}
    false_accepts = sum(not r['answerable'] for r in accepted)
    return dict(rows=len(rows), accepted=len(accepted), coverage=len(accepted)/len(rows),
                false_accepts=false_accepts, negative_rows=len(negative),
                negative_families=len(neg_families), failed_negative_families=len(bad_families),
                family_risk_upper=upper(len(bad_families),len(neg_families),alpha),
                accepted_precision=(1-false_accepts/len(accepted)) if accepted else None)

def digest(rows):
    return hashlib.sha256(json.dumps(sorted(rows,key=lambda r:r['id']),sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def select(val, risk=0.05, alpha=0.05):
    check(val)
    if not 0 < risk < 1 or not 0 < alpha < 1:
        raise ValueError('invalid risk/confidence')
    if len({r['answerable'] for r in val}) != 2:
        raise ValueError('validation must include both gold classes')
    candidates = [dict(threshold=t, **measure(val,t,alpha/len(GRID))) for t in GRID]
    valid = [m for m in candidates if m['accepted'] and m['family_risk_upper'] <= risk]
    chosen = max(valid,key=lambda m:(m['coverage'],m['threshold'])) if valid else None
    return dict(threshold=chosen['threshold'] if chosen else None, status='research_candidate' if chosen else 'abstain_all',
                risk_target=risk, alpha=alpha, validation_sha256=digest(val), candidates=candidates)

def evaluate(val, test, risk=0.05, alpha=0.05):
    check(val); check(test)
    for key in ('family','id'):
        if {r[key] for r in val} & {r[key] for r in test}:
            raise ValueError('validation/test overlap: '+key)
    if len({r['answerable'] for r in test}) != 2:
        raise ValueError('test must include both gold classes')
    policy = select(val,risk,alpha)
    m = measure(test,policy['threshold'],alpha)
    return dict(policy=policy,test_sha256=digest(test),test=m,
                test_gate_pass=bool(policy['threshold'] is not None and m['accepted'] and m['family_risk_upper'] <= risk),
                scope='synthetic or supplied predictions; family independence assumed, not proved; never authorization')

def load(path):
    return [json.loads(s) for s in Path(path).read_text(encoding='utf-8').splitlines() if s.strip()]

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--val',required=True); p.add_argument('--test',required=True); p.add_argument('--report',required=True)
    a=p.parse_args(); result=evaluate(load(a.val),load(a.test))
    Path(a.report).write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf-8')
    raise SystemExit(0 if result['test_gate_pass'] else 2)
