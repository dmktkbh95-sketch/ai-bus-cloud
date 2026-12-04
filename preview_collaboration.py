"""One distinct, non-sensitive free review for the product-preview decision."""
import json
import free_review
from ai_bus import post
free_review.PROMPT = ("Answer in Korean, in at most three short sentences. A fictional marketer offers "
 "a free three-row analytics spreadsheet and a paid template with additional verified charts. "
 "What should a one-page synthetic-data preview show to explain the difference honestly, "
 "and what unsupported claim should be avoided? No tools, no personal or company data.")
def bounded_transport(url,headers,body,timeout):
    body=dict(body,max_tokens=1200)
    return post(url,headers,body,timeout)
if __name__=="__main__":
    result=free_review.review(transport=bounded_transport)
    result["test"]="preview_value_gap_20261204"
    print("AIBUS_PREVIEW_REVIEW "+json.dumps(result,ensure_ascii=True))
