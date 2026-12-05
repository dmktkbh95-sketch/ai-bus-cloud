"""Facts come from authorized server evidence; a model may select display style only."""
from datetime import datetime
import json
import re
import unicodedata

SOURCE='local_test_schedule'
STYLES={'compact':'확인한 일정','gentle':'일정이 확인됐어요'}
STYLE_REQUEST='For a read-only schedule UI with one verified result, choose the label style. Return only {"style":"compact"} or {"style":"gentle"}.'
TIME=re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})',re.ASCII)
MAX_STYLE_BYTES=96

def trusted_evidence(server_response):
    """Only call with the actual owner-scoped read backend response, never model output."""
    if not isinstance(server_response,dict) or set(server_response)!={'answer','evidence'} or server_response.get('answer')!='found':
        return None
    data=server_response['evidence']
    if not isinstance(data,dict) or set(data)!={'source','title','startsAt'} or data.get('source')!=SOURCE:
        return None
    title,start=data['title'],data['startsAt']
    if (not isinstance(title,str) or not 0<len(title)<=160 or not title.strip() or
            any(unicodedata.category(c) in ('Cc','Cf','Cs','Zl','Zp') for c in title)):
        return None
    if not isinstance(start,str) or not TIME.fullmatch(start): return None
    try:
        if datetime.fromisoformat(start.replace('Z','+00:00')).utcoffset() is None: return None
    except (ValueError,OverflowError):
        return None
    return {'source':SOURCE,'title':title,'startsAt':start}

def _no_duplicate_pairs(pairs):
    obj={}
    for key,value in pairs:
        if key in obj: raise ValueError('duplicate response field')
        obj[key]=value
    return obj

def style_from_text(raw):
    if not isinstance(raw,str): return None
    try:
        if len(raw.encode('utf-8'))>MAX_STYLE_BYTES: return None
        obj=json.loads(raw,object_pairs_hook=_no_duplicate_pairs)
    except (UnicodeError,ValueError,RecursionError):
        return None
    if not isinstance(obj,dict) or set(obj)!={'style'}:return None
    value=obj['style']
    return value if isinstance(value,str) and value in STYLES else None

def present(server_response,model_style=None):
    """model_style is an optional bounded callable. This function has no network."""
    evidence=trusted_evidence(server_response)
    if evidence is None:
        return {'answer':'unknown','label':'확인할 수 없어요','evidence':None,'styleSource':'server'}
    style=None
    if model_style is not None:
        try:
            # Facts and credentials need not leave the read boundary to choose a label.
            style=style_from_text(model_style(STYLE_REQUEST))
        except (TimeoutError,OSError,ValueError):
            pass
    return {'answer':'found','label':STYLES[style or 'compact'],'evidence':evidence,
            'styleSource':'model_choice' if style else 'server'}
