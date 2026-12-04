"""Single bounded free-model critique of a synthetic marketing case."""
import datetime
import json
import os
import urllib.error
from decimal import Decimal, InvalidOperation
from ai_bus import config, post
from provider_check import check

PROMPT = ("Review this synthetic advertising decision in at most 3 short sentences. "
          "Old revenue 3,000,000 and spend 1,000,000; new revenue 2,000,000 and spend 500,000. "
          "Assume the same pre-ad contribution margin in both periods. "
          "Challenge the claim that a higher ROAS alone justifies more spend. "
          "Identify the break-even margin and one missing causal measurement. "
          "Do not use any external tools or data.")

def review(env=os.environ, metadata=check, transport=post):
    key,model=config("openrouter",env)
    result={"provider":"openrouter","test":"synthetic_review","time_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"inference_calls":0,"ok":False}
    if not key or not model.endswith(":free"):
        return dict(result,error="explicit_free_variant_required")
    gate=metadata("openrouter",env)
    remain=gate.get("free_quota_fields",{}).get("remaining")
    if not (gate.get("auth_verified") and gate.get("model_found") and gate.get("catalog_zero_text_price") and type(remain) is int and remain>0):
        return dict(result,error="free_gate_not_verified")
    # Fixed free variant. No model fallback, tools, retries or paid substitutes.
    body={"model":model,"messages":[{"role":"user","content":PROMPT}],"max_tokens":384,"stream":False,
          "provider":{"allow_fallbacks":False,"max_price":{"prompt":0,"completion":0,"request":0}},
          "usage":{"include":True}}
    result["inference_calls"]=1
    try:
        data=transport("https://openrouter.ai/api/v1/chat/completions",
                      {"Content-Type":"application/json","Authorization":"Bearer "+key},body,30)
        choice=(data.get("choices") or [{}])[0]
        answer=choice.get("message",{}).get("content")
        usage=data.get("usage") or {}
        cost=usage.get("cost")
        result.update(http=200,model=data.get("model"),finish_reason=choice.get("finish_reason"),
                      usage={k:v for k,v in usage.items() if k in ("prompt_tokens","completion_tokens","total_tokens","cost") and type(v) in (int,float)})
        try:
            zero=cost is not None and Decimal(str(cost))==0
        except (InvalidOperation,ValueError):
            zero=False
        if isinstance(answer,str) and answer.strip():
            result["answer"]=answer[:4000].replace(key,"[REDACTED]")
        result["cost_verified_zero"]=zero
        result["ok"]=bool(result.get("answer")) and zero
    except urllib.error.HTTPError as e:
        result["http"]=e.code
        result["error"]="http_"+str(e.code)
        e.close()
    except Exception:
        result["error"]="request_or_response_failed"
    return result

if __name__=="__main__":
    print("AIBUS_FREE_REVIEW "+json.dumps(review(),ensure_ascii=True))
