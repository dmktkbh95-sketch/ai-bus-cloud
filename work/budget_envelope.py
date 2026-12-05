"""Read-only review of a conservative shared spend envelope; not a live executor.
Never treats an estimated upper bound as a settled invoice.
"""
LIMITS = {'openai':15000,'claude':10000,'gemini':5000}

def remaining(day_upper, month_upper, held, provider, reserve, verified_scope=False):
    if verified_scope is not True:
        raise ValueError('shared_scope_not_verified')
    if provider not in LIMITS or type(reserve) is not int or not 0 < reserve <= 1000:
        raise ValueError('bad_request')
    for totals in (day_upper,month_upper):
        if set(totals) != set(LIMITS) or any(type(v) is not int or v < 0 for v in totals.values()):
            raise ValueError('complete_upper_bounds_required')
    if any(day_upper[p] > month_upper[p] for p in LIMITS):
        raise ValueError('inconsistent_bounds')
    d=dict(day_upper);m=dict(month_upper);ids=set()
    # Upper bounds exclude listed reservations. All ambiguous calls require a
    # verified worst-case bound and conservative inclusion, never settlement.
    for row in held:
        i,p,v,today,bounded=(row[k] for k in ('id','provider','reserved','today','bound_verified'))
        if not isinstance(i,str) or not i or i in ids or p not in LIMITS or type(v) is not int or v<=0 or type(today) is not bool or bounded is not True:
            raise ValueError('uncertified_or_duplicate_reservation')
        ids.add(i);m[p]+=v
        if today:d[p]+=v
    room=min(1000-sum(d.values()),30000-sum(m.values()),LIMITS[provider]-m[provider])
    return {'allowed':reserve<=room,'remaining_krw':max(0,room),'day_upper_krw':sum(d.values()),'month_upper_krw':sum(m.values()),'provider_month_upper_krw':m[provider],'reservation_krw':reserve,'actual_billing_settled':False}
