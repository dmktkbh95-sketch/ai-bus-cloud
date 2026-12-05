"""Read-only local evidence for limited synthetic PDF/TXT fixtures."""
from dataclasses import asdict, dataclass
import hashlib, io, json, os, re, subprocess, sys, unicodedata
from pathlib import Path

MAX_BYTES=5*1024*1024
MAX_PAGES=40
MAX_TEXT=120_000
MAX_REPLY=600_000
PINNED_PYPDF='7.2.0'
TYPE_EXT={'.pdf':'application/pdf','.txt':'text/plain'}

@dataclass(frozen=True)
class Page:
    page:int|None
    text:str

class ReadError(ValueError): pass

def normalized(text):
    return ' '.join(unicodedata.normalize('NFC',text).split())

def read_document(name,body):
    suffix=Path(name).suffix.lower()
    if suffix not in TYPE_EXT:
        raise ReadError('unsupported_format')
    if not isinstance(body,bytes) or not 0<len(body)<=MAX_BYTES:
        raise ReadError('size_rejected')
    if suffix=='.txt':
        if body.startswith(b'%PDF-'): raise ReadError('type_mismatch')
        try: text=body.decode('utf-8-sig')
        except UnicodeDecodeError: raise ReadError('not_utf8') from None
        if '\x00' in text: raise ReadError('not_text')
        if len(text)>MAX_TEXT: raise ReadError('text_limit')
        text=normalized(text)
        if not text: raise ReadError('empty_text')
        return hashlib.sha256(body).hexdigest(),[Page(None,text)]
    if not body.startswith(b'%PDF-'):raise ReadError('type_mismatch')
    try:
        cmd=[sys.executable,'-I',str(Path(__file__).resolve()),'--pdf-worker']
        out=subprocess.run(cmd,input=body,capture_output=True,timeout=6,env={'PATH':os.defpath,'PYTHONDONTWRITEBYTECODE':'1'})
    except (OSError,subprocess.TimeoutExpired):raise ReadError('reader_unavailable') from None
    if out.returncode or len(out.stdout)>MAX_REPLY: raise ReadError('pdf_not_readable')
    try:
        rows=json.loads(out.stdout)
        if isinstance(rows,dict) and set(rows)=={'error'}: raise ReadError(rows['error'])
        assert isinstance(rows,list) and all(type(r['page']) is int and 1<=r['page']<=MAX_PAGES and isinstance(r['text'],str) for r in rows)
    except (AssertionError,KeyError,TypeError,json.JSONDecodeError):
        raise ReadError('pdf_not_readable') from None
    return hashlib.sha256(body).hexdigest(),[Page(**r) for r in rows]

def find_evidence(name,body,query,limit=3):
    if not isinstance(query,str) or not 1<=len(query.strip())<=120 or type(limit) is not int or not 1<=limit<=5:
        raise ReadError('invalid_query')
    needle=normalized(query)
    pattern=re.compile(re.escape(needle),re.IGNORECASE)
    doc_id,pages=read_document(name,body)
    base=Path(name).name
    found=[]
    for p in pages:
        match=pattern.search(p.text)
        if match is None: continue
        excerpt=p.text[max(0,match.start()-55):min(len(p.text),match.end()+75)]
        found.append({'document':base,'sha256':doc_id,'page':p.page,'quote':excerpt})
        if len(found)>=limit:break
    return {'answer':'evidence' if found else 'unknown','evidence':found,'modelCalls':0}

def worker():
    # Intended as a resource-bound rehearsal, not a production upload sandbox.
    # No file path, tool calls or URLs are interpreted from document bytes.
    import resource
    if hasattr(resource,'RLIMIT_AS'):resource.setrlimit(resource.RLIMIT_AS,(384*1024*1024,384*1024*1024))
    resource.setrlimit(resource.RLIMIT_CPU,(3,4))
    raw=sys.stdin.buffer.read(MAX_BYTES+1)
    try:
        if len(raw)>MAX_BYTES or not raw.startswith(b'%PDF-'):raise ReadError('size_or_type')
        from importlib.metadata import version
        from pypdf import PdfReader
        if version('pypdf')!=PINNED_PYPDF:raise ReadError('dependency_version_mismatch')
        pdf=PdfReader(io.BytesIO(raw),strict=True)
        if pdf.is_encrypted: raise ReadError('encrypted_pdf')
        if not 0<len(pdf.pages)<=MAX_PAGES:raise ReadError('page_limit')
        rows=[]; total=0
        for i,page in enumerate(pdf.pages,1):
            text=normalized(page.extract_text() or '')
            total+=len(text)
            if total>MAX_TEXT: raise ReadError('text_limit')
            if text: rows.append(asdict(Page(i,text)))
        if not rows:raise ReadError('no_extractable_text')
        print(json.dumps(rows,ensure_ascii=False))
    except ReadError as ex:print(json.dumps({'error':str(ex)}))
    except ImportError:print(json.dumps({'error':'reader_unavailable'}))
    except Exception:print(json.dumps({'error':'pdf_not_readable'}))

if __name__=='__main__' and sys.argv[1:]==['--pdf-worker']:
    worker()
