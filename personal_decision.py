"""Pure decision support: no external actions or personal data persistence."""
def assess(criteria, observations):
    """Criteria map names to positive weights; observations map names to
    evidence-backed scores in [0,1] or None for unknown."""
    if not criteria or any(type(w) not in (int,float) or not 0<w<=100 for w in criteria.values()):
        raise ValueError("invalid_weights")
    total=sum(criteria.values())
    known=0
    earned=0
    details=[]
    for name,w in criteria.items():
        item=observations.get(name)
        if item is None:
            details.append({"criterion":name,"status":"unknown"})
            continue
        score=item.get("score")
        evidence=item.get("evidence")
        if type(score) not in (int,float) or not 0<=score<=1 or not isinstance(evidence,str) or not evidence.strip():
            raise ValueError("invalid_observation")
        known+=w
        earned+=w*score
        details.append({"criterion":name,"score":score,"evidence":evidence})
    return {"coverage":known/total,"score_lower":earned/total,
            "score_upper":(earned+total-known)/total,"details":details,
            "requires_user_decision":True}
