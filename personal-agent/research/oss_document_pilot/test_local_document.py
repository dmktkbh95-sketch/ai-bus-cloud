import hashlib,io,unittest
from pypdf import PdfReader,PdfWriter
from reportlab.pdfgen import canvas
from local_document import find_evidence,read_document,ReadError,MAX_BYTES

def make_pdf(*pages):
    b=io.BytesIO();c=canvas.Canvas(b)
    for hint in pages:
        if hint:
            c.drawString(60,700,hint)
        c.showPage()
    c.save(); return b.getvalue()

class ReadTests(unittest.TestCase):
 def test_pdf_page_grounded(self):
    p=make_pdf('Opening summary','Calendar project held at 15:00','Closing note')
    d=find_evidence('fixture.pdf',p,'calendar project')
    self.assertEqual(d['evidence'][0]['page'],2)
    self.assertIn('15:00',d['evidence'][0]['quote'])
    self.assertEqual(d['evidence'][0]['sha256'],hashlib.sha256(p).hexdigest())
    self.assertEqual(d['modelCalls'],0)
 def test_missing_does_not_make_answer(self):
    self.assertEqual(find_evidence('fixture.pdf',make_pdf('first line'),'no match'),{'answer':'unknown','evidence':[],'modelCalls':0})
 def test_korean_txt_path_basename_and_exact_phrase(self):
    d=find_evidence('folder/합성.txt','이번 합성 회의는 오후 3시예요.'.encode(),'합성 회의')
    self.assertEqual(d['evidence'][0]['document'],'합성.txt')
    self.assertIsNone(d['evidence'][0]['page'])
    self.assertIn('오후 3시',d['evidence'][0]['quote'])
 def test_no_text_does_not_guess(self):
    with self.assertRaisesRegex(ReadError,'no_extractable_text'):read_document('blank.pdf',make_pdf(None))
 def test_encrypted_document_not_opened(self):
    w=PdfWriter();w.append(PdfReader(io.BytesIO(make_pdf('locked sample'))));w.encrypt('synthetic-pass')
    d=io.BytesIO();w.write(d)
    with self.assertRaisesRegex(ReadError,'encrypted_pdf'):read_document('locked.pdf',d.getvalue())
 def test_type_and_size_boundary(self):
    for f,d,msg in [('fixture.pdf',b'text','type_mismatch'),('sample.csv',b'abc','unsupported_format'),
                    ('large.txt',b'a'*(MAX_BYTES+1),'size_rejected'),('binary.txt',b'a\x00b','not_text')]:
     with self.subTest(f),self.assertRaisesRegex(ReadError,msg):read_document(f,d)
 def test_pdf_page_budget(self):
    with self.assertRaisesRegex(ReadError,'page_limit'):read_document('large.pdf',make_pdf(*('line' for _ in range(41))))
 def test_bad_query_not_processed(self):
    with self.assertRaisesRegex(ReadError,'invalid_query'):find_evidence('fixture.pdf',b'no parse',' ')
if __name__=='__main__':unittest.main(verbosity=2)
