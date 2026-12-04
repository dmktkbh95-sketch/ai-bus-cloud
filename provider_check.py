"""Cloud auth/model metadata only. Never generate text, retry, or log raw responses."""
import json
import urllib.request
import urllib.parse
import urllib.error
from ai_bus import config, NoRedirect
import os

def get(url, headers):
    req=urllib.request.Request(url,headers=headers,method="GET")
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=15) as r:
        raw=r.read(4000001)
        if len(raw)>4000000: raise ValueError("too_large")
        return r.status,json.loads(raw)

def check(p,env=os.environ,transport=get):
    key,model=config(p,env)
    out={"provider":p,"key_present":bool(key),"model_configured":bool(model),"http":None,
         "auth_verified":False,"model_found":False,"generation_verified":False,"inference_calls":0}
    if not key or not model: return out
    encoded=urllib.parse.quote(model,safe="")
    if p=="claude":
        url="https://api.anthropic.com/v1/models/"+encoded
        headers={"x-api-key":key,"anthropic-version":"2023-06-01"}
    elif p=="gemini":
        url="https://generativelanguage.googleapis.com/v1beta/models/"+encoded
        headers={"x-goog-api-key":key}
    elif p=="groq":
        url="https://api.groq.com/openai/v1/models/"+encoded
        headers={"Authorization":"Bearer "+key}
    elif p=="openrouter":
        url="https://openrouter.ai/api/v1/key"
        headers={"Authorization":"Bearer "+key}
    else: return out
    try:
        status,data=transport(url,headers)
        out["http"]=status
        out["auth_verified"]=status==200
        if status!=200: return out
        if p=="openrouter":
            # Public catalog is separate from key validation. Never print key or account data.
            cs,cat=transport("https://openrouter.ai/api/v1/models",{})
            out["catalog_http"]=cs
            matches=[m for m in cat.get("data",[]) if m.get("id")==model] if cs==200 else []
            out["model_found"]=bool(matches)
            if matches:
                price=matches[0].get("pricing",{})
                out["catalog_zero_text_price"]=all(str(price.get(k)) in ("0","0.0","0.00") for k in ("prompt","completion")) and model.endswith(":free")
            limits=data.get("data",{}).get("free_model_daily_requests")
            # Schema can vary; only report validated nonnegative numeric quota fields.
            if isinstance(limits,dict):
                out["free_quota_fields"]={k:v for k,v in limits.items() if k in ("limit","used","remaining") and type(v) is int and v>=0}
        else:
            returned=data.get("name","").removeprefix("models/") if p=="gemini" else data.get("id")
            out["model_found"]=returned==model
    except urllib.error.HTTPError as e:
        out["http"]=e.code if out["http"] is None else out["http"]
        out["error"]="http_"+str(e.code)
        e.close()
    except Exception: out["error"]="metadata_unavailable"
    return out

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata-only",action="store_true",required=True)
    parser.parse_args()
    for provider in ("claude","gemini","groq","openrouter"):
        print("AIBUS_METADATA "+json.dumps(check(provider),sort_keys=True))
