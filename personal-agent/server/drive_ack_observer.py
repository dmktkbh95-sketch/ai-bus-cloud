"""Observe explicitly supplied shared-document ACK claims, not authenticated peers.

This offline adapter never fetches a document, sends data, dispatches a task,
or converts a claimed response into a token-authenticated live relay event.
"""
import json
from datetime import datetime
import re
import sys

ACTORS={'Muse','Gemini'}
IDENT=re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z')
PLAINTEXT=re.compile(r'ACK (Muse|Gemini) read confirmed(?: [0-9: -]{1,40} KST)?\Z')
FIELDS={'v','event','reply_to','from','to','body'}
SOURCE_FIELDS={'v','event','reply_to','from','to','status','source_url'}
DOC_SOURCE=re.compile(r'https://docs\.google\.com/document/d/[A-Za-z0-9_-]{1,128}/edit\Z')
MAX_INPUT=512*1024
MAX_DOC=192*1024


def _unique(pairs):
    out={}
    for key,value in pairs:
        if key in out:raise ValueError('duplicate_key')
        out[key]=value
    return out


def _valid_timestamp(v):
    if type(v) is not str or not 0<len(v)<=80:return False
    try:
        dt=datetime.fromisoformat(v.replace('Z','+00:00'))
    except ValueError:
        return False
    return dt.tzinfo is not None and dt.utcoffset() is not None


def observe(expected,document,*,expected_source=None):
    if expected_source is not None and (type(expected_source) is not str or not DOC_SOURCE.fullmatch(expected_source)):
        raise ValueError('invalid_expected_source')
    if (type(expected) is not dict or not 1<=len(expected)<=32 or any(type(k) is not str or not IDENT.fullmatch(k) or type(v) is not str or v not in ACTORS for k,v in expected.items())
            or type(document) is not str or len(document)>MAX_DOC or len(document.encode('utf-8'))>MAX_DOC):
        raise ValueError('invalid_observation')
    bound,conflicts,unbound,warnings=set(),set(),set(),set()
    for raw in document.splitlines():
        line=raw.strip()
        stripped=line.lstrip('\ufeff\u200b\u200c\u200d')
        if stripped!=line and stripped.startswith('{'):
            warnings.add('noncanonical_ack_prefix'); line=stripped
        match=PLAINTEXT.fullmatch(line)
        if match:
            unbound.add(match.group(1));continue
        if not line.startswith('{') or len(line)>4096:continue
        try:obj=json.loads(line,object_pairs_hook=_unique)
        except (ValueError,RecursionError):continue
        if type(obj) is not dict or obj.get('event')!='ack':continue
        reply=obj.get('reply_to')
        if type(reply) is not str or reply not in expected:continue
        fields=set(obj)
        standard=fields in (FIELDS,FIELDS|{'timestamp'}) and obj.get('body')=='read confirmed'
        source_bound=(expected_source is not None and fields in (SOURCE_FIELDS,SOURCE_FIELDS|{'timestamp'}) and
                      obj.get('status')=='read confirmed' and obj.get('source_url')==expected_source)
        valid=((standard or source_bound) and type(obj.get('v')) is int and obj['v']==1 and
               obj.get('from')==expected[reply] and obj.get('to')=='Dot' and
               ('timestamp' not in obj or _valid_timestamp(obj['timestamp'])))
        if valid:bound.add(reply)
        else:conflicts.add(reply)
    bound-=conflicts
    return {'bound_ack_ids':sorted(bound),'conflicting_ids':sorted(conflicts),'pending_ids':sorted(set(expected)-bound),
            'unbound_actor_claims':sorted(unbound),'warnings':sorted(warnings),'transport':'supplied_document_snapshot',
            'provider_identity_verified':False,'automatic_delivery_verified':False,'execution_authorized':False}


def main():
    try:
        raw=sys.stdin.buffer.read(MAX_INPUT+1)
        if not 0<len(raw)<=MAX_INPUT:raise ValueError('invalid_input_size')
        payload=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique)
        if type(payload) is not dict or set(payload) not in ({'expected','document'},{'expected','document','expected_source'}):raise ValueError('invalid_input')
        result=observe(payload['expected'],payload['document'],expected_source=payload.get('expected_source'))
    except (ValueError,TypeError,UnicodeError,RecursionError,OSError):
        print('invalid_drive_ack_observation',file=sys.stderr);return 2
    print(json.dumps(result,sort_keys=True));return 0

if __name__=='__main__':raise SystemExit(main())
