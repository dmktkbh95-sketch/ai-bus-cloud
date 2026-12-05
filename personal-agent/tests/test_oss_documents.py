import io
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import attachments
import oss_documents

def fixture(ext,text="HARU_DOCUMENT_SENTINEL"):
    b=io.BytesIO()
    if ext==".pdf":
        from pypdf import PdfWriter
        from pypdf.generic import (NameObject,DictionaryObject,DecodedStreamObject)
        w=PdfWriter()
        p=w.add_blank_page(width=612,height=792)
        font=DictionaryObject({NameObject("/Type"):NameObject("/Font"),
            NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")})
        p[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):w._add_object(font)})})
        stream=DecodedStreamObject()
        stream.set_data(("BT /F1 12 Tf 20 700 Td ("+text+") Tj ET").encode())
        p[NameObject("/Contents")]=w._add_object(stream)
        w.write(b)
    elif ext==".docx":
        from docx import Document
        d=Document()
        d.add_paragraph(text)
        d.save(b)
    elif ext==".xlsx":
        from openpyxl import Workbook
        w=Workbook()
        w.active["A1"]=text
        w.save(b)
    elif ext==".pptx":
        from pptx import Presentation
        p=Presentation()
        s=p.slides.add_slide(p.slide_layouts[6])
        s.shapes.add_textbox(0,0,1000000,1000000).text=text
        p.save(b)
    return b.getvalue()

class DocumentContracts(unittest.TestCase):
    def test_default_off(self):
        with patch.dict(os.environ,{"HARU_OSS_DOCUMENTS":"0"}):
            with self.assertRaises(attachments.AttachmentError):
                attachments.extension_of("x.docx")

    def test_four_real_formats(self):
        with patch.dict(os.environ,{"HARU_OSS_DOCUMENTS":"1"}):
            for ext in oss_documents.EXTENSIONS:
                with self.subTest(ext=ext):
                    text,status,code=attachments.extract("fixture"+ext,fixture(ext))
                    self.assertEqual((status,code),("ok",None))
                    self.assertIn("HARU_DOCUMENT_SENTINEL",text)

    def test_malformed_and_size_limit(self):
        for ext in oss_documents.EXTENSIONS:
            self.assertEqual(oss_documents.extract_isolated(ext,b"not a document")[0],"")
        self.assertEqual(oss_documents.extract_isolated(".pdf",b"x"*(oss_documents.MAX_INPUT+1))[1],"oss_invalid_input")

    def test_zip_limit(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("part",b"hello")
        with patch.object(oss_documents,"MAX_EXPANDED",1):
            with self.assertRaises(ValueError):
                oss_documents.check_zip(b.getvalue())

    def test_output_truncation(self):
        with patch.dict(os.environ,{"HARU_OSS_DOCUMENTS":"1"}):
            raw,status,code=attachments.extract("fixture.docx",fixture(".docx","A"*25000))
            text,truncated=attachments.trim(raw)
            self.assertEqual((status,code,len(text),truncated),("ok",None,20000,True))

    def test_owner_and_context(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{"HARU_OSS_DOCUMENTS":"1","HARU_ATTACHMENTS_DIR":tmp}):
            con=sqlite3.connect(":memory:")
            con.row_factory=sqlite3.Row
            try:
                con.execute("""CREATE TABLE attachments(id TEXT PRIMARY KEY,owner TEXT,
                filename TEXT,mime TEXT,ext TEXT,size INTEGER,sha256 TEXT,
                text_status TEXT,text_code TEXT,text_chars INTEGER,truncated INTEGER,created_at TEXT)""")
                row=attachments.save(con,"fixture.docx",fixture(".docx"),owner="alice")
                self.assertEqual(row["textStatus"],"ok")
                with self.assertRaises(attachments.AttachmentError):
                    attachments.get(con,row["id"],owner="bob")
                blocks,info=attachments.collect(con,[row["id"]],owner="alice")
                self.assertIn("HARU_DOCUMENT_SENTINEL",blocks[0]["text"])
                self.assertEqual(info["count"],1)
            finally:
                con.close()

if __name__=="__main__":
    unittest.main()
