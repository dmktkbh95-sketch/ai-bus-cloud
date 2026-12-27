"""Classify scoped native-Doc observations; placeholders and ACKs are not results.

Inputs must be supplied by a trusted read-only connector caller. No provider
identity, actual execution, or approval is proved by file existence or digest.
No network, writes, URL following, or document content in output.
"""
import hashlib,re,unicodedata
MARKER=re.compile(r'(?i)[\[\(\s]*(?:ACK|PENDING|SAVE[ _]UNKNOWN|처리\s*중|작성\s*중)(?:[\s:|.·\-)\]][^\n]*)?')
IDENT=re.compile(r'[A-Za-z0-9_-]{15,160}\Z')
REV=re.compile(r'[A-Za-z0-9_-]{1,256}\Z')
TITLE=re.compile(r'HARU-(?:G[0-9]{4}-GEMINI|M[0-9]{4}-MUSE)-RESULT\Z')
MAX_PARAGRAPHS=256
MAX_BYTES=65536

def _id(x):return type(x) is str and IDENT.fullmatch(x) is not None
def _view(state,digest=None,revision=None,count=0):
 return {"status":state,"revision":revision,"digest":digest,"paragraphCount":count,
         "providerIdentityVerified":False,"executionAuthorized":False,"canonicalCompletionVerified":False,"paidApiCalls":0}

def observe_native_doc(*,expected_id,expected_title,expected_parent,metadata,text_response):
 if not (_id(expected_id) and _id(expected_parent) and type(expected_title) is str and TITLE.fullmatch(expected_title)):
  raise ValueError("invalid_expectation")
 if type(metadata) is not dict or type(text_response) is not dict:return _view("unknown")
 if (metadata.get("id")!=expected_id or metadata.get("title")!=expected_title or metadata.get("parent_ids")!=[expected_parent]
     or metadata.get("mime_type")!="application/vnd.google-apps.document" or metadata.get("shared") is not False):
  return _view("scope_mismatch")
 perms=metadata.get("permissions")
 if type(perms) is not list or len(perms)!=1 or type(perms[0]) is not dict or perms[0].get("role")!="owner" or perms[0].get("type")!="user":
  return _view("scope_mismatch")
 if text_response.get("documentId")!=expected_id:return _view("identity_mismatch")
 revision=text_response.get("revisionId")
 if type(revision) is not str or not REV.fullmatch(revision):return _view("unknown")
 paragraphs=text_response.get("paragraphs")
 if type(paragraphs) is not list or len(paragraphs)>MAX_PARAGRAPHS:return _view("invalid_content",revision=revision)
 text=[];total=0
 for p in paragraphs:
  if type(p) is not dict or type(p.get("text")) is not str:return _view("invalid_content",revision=revision)
  if total+len(p["text"])+1>MAX_BYTES:return _view("invalid_content",revision=revision)
  try:b=p["text"].encode("utf-8")
  except UnicodeError:return _view("invalid_content",revision=revision)
  total+=len(b)+1
  if total>MAX_BYTES:return _view("invalid_content",revision=revision)
  text.append(p["text"])
 joined="\n".join(text)
 # Ignore empty lines, exact title headings and transport-only markers.
 body_lines=[]
 for line in joined.splitlines():
  cleaned=''.join(c for c in unicodedata.normalize('NFC',line) if unicodedata.category(c)!='Cf').strip()
  if not cleaned or cleaned.lstrip("# ").strip()==expected_title:continue
  if MARKER.fullmatch(cleaned):continue
  body_lines.append(cleaned)
 body="\n".join(body_lines)
 if not body:return _view("waiting_body",revision=revision,count=len(paragraphs))
 if len(body)<40:return _view("insufficient_body",revision=revision,count=len(paragraphs))
 return _view("advisory_body_observed",hashlib.sha256(body.encode("utf-8")).hexdigest(),revision,len(paragraphs))
