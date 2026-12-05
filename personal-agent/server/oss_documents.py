"""Opt-in attachment extraction worker. Local bytes only, never a model tool.
Requires reviewed dependencies and isolated host. Time/size limits are not a sandbox.
"""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

EXTENSIONS = (".pdf", ".docx", ".xlsx", ".pptx")
MAX_INPUT = 10 * 1024 * 1024
MAX_TEXT = 20001
MAX_EXPANDED = 64 * 1024 * 1024
MAX_PARTS = 2048

def enabled():
    return os.environ.get("HARU_OSS_DOCUMENTS") == "1"

def check_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = z.infolist()
        if len(parts) > MAX_PARTS or sum(p.file_size for p in parts) > MAX_EXPANDED:
            raise ValueError("archive_limit")
        if any(p.flag_bits & 1 for p in parts):
            raise ValueError("encrypted_archive")

def extract_bytes(ext, data):
    if ext not in EXTENSIONS or type(data) is not bytes or len(data) > MAX_INPUT:
        raise ValueError("invalid_input")
    if ext != ".pdf":
        check_zip(data)
    stream = io.BytesIO(data)
    pieces = []
    size = 0
    def add(value):
        nonlocal size
        if value is None or size >= MAX_TEXT:
            return
        text = str(value).strip()
        if not text:
            return
        piece = ("\n" if pieces else "") + text
        piece = piece[:MAX_TEXT-size]
        pieces.append(piece)
        size += len(piece)
    if ext == ".pdf":
        from pypdf import PdfReader
        r = PdfReader(stream)
        if r.is_encrypted:
            raise ValueError("encrypted_pdf")
        for page in r.pages:
            add(page.extract_text())
            if size >= MAX_TEXT: break
    elif ext == ".docx":
        from docx import Document
        d = Document(stream)
        for p in d.paragraphs:
            add(p.text)
            if size >= MAX_TEXT: break
        for table in d.tables:
            if size >= MAX_TEXT: break
            for row in table.rows:
                for cell in row.cells:
                    add(cell.text)
                if size >= MAX_TEXT: break
    elif ext == ".xlsx":
        from openpyxl import load_workbook
        w = load_workbook(stream,read_only=True,data_only=True,keep_links=False)
        try:
            cells = 0
            for s in w.worksheets:
                add(s.title)
                if s.max_row is None or s.max_column is None or s.max_row>10000 or s.max_column>256:
                    raise ValueError("sheet_dimensions_unsupported")
                for row in s.iter_rows(values_only=True):
                    cells += len(row)
                    if cells > 100000:
                        raise ValueError("cell_limit")
                    for value in row:
                        add(value)
                    if size >= MAX_TEXT: break
                if size >= MAX_TEXT: break
        finally:
            w.close()
    elif ext == ".pptx":
        from pptx import Presentation
        for slide in Presentation(stream).slides:
            for shape in slide.shapes:
                if shape.has_text_frame: add(shape.text)
                if shape.has_table:
                    for row in shape.table.rows:
                        for cell in row.cells: add(cell.text)
                if size >= MAX_TEXT: break
            if size >= MAX_TEXT: break
    return "".join(pieces)

def child(ext):
    try:
        if os.name == "posix":
            import resource
            resource.setrlimit(resource.RLIMIT_CPU,(15,15))
            resource.setrlimit(resource.RLIMIT_FSIZE,(1024*1024,1024*1024))
        text = extract_bytes(ext,sys.stdin.buffer.read(MAX_INPUT+1))
        print(json.dumps({"text":text},ensure_ascii=True))
        return 0
    except ImportError:
        return 3
    except Exception:
        return 4

def extract_isolated(ext, data):
    if ext not in EXTENSIONS or type(data) is not bytes or len(data)>MAX_INPUT:
        return "", "oss_invalid_input"
    with tempfile.TemporaryDirectory(prefix="haru-doc-") as tmp:
        env={k:os.environ[k] for k in ("PATH","SYSTEMROOT","WINDIR","LANG") if k in os.environ}
        env.update({"HOME":tmp,"USERPROFILE":tmp,"TMPDIR":tmp,"TEMP":tmp,"TMP":tmp,
                    "PYTHONNOUSERSITE":"1","PYTHONDONTWRITEBYTECODE":"1"})
        try:
            with tempfile.TemporaryFile() as out:
                p=subprocess.run([sys.executable,"-B",str(Path(__file__).resolve()),ext],
                    input=data,stdout=out,stderr=subprocess.DEVNULL,cwd=tmp,env=env,
                    timeout=20,check=False)
                out.seek(0)
                raw=out.read(256*1024+1)
        except (OSError,subprocess.TimeoutExpired):
            return "", "oss_extraction_failed"
    if p.returncode==3: return "", "oss_dependency_missing"
    if p.returncode or len(raw)>256*1024: return "", "oss_extraction_failed"
    try:
        result=json.loads(raw)
        text=result["text"]
        if type(text) is not str or len(text)>MAX_TEXT: raise ValueError
    except (ValueError,TypeError,KeyError):
        return "", "oss_extraction_failed"
    return (text,None) if text.strip() else ("","oss_no_text")

if __name__ == "__main__":
    raise SystemExit(child(sys.argv[1]) if len(sys.argv)==2 else 2)
