"""Synthetic attachment transport tests; no file uploads or provider calls."""
import base64
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import attachments


class AttachmentBase64(unittest.TestCase):
    def test_wrapped_and_plain_valid_payloads(self):
        payload = '합성 텍스트'.encode()
        encoded = base64.b64encode(payload).decode()
        for case in (encoded, encoded[:4]+'\r\n'+encoded[4:],
                     'data:text/plain;base64,'+encoded):
            with self.subTest(case=case):
                self.assertEqual(attachments.decode_base64(case),payload)

    def test_nonbase64_characters_are_not_silently_dropped(self):
        for case in ('aGVs!bG8=', '!!!!', 'data:text/plain;base64,!!!',
                     'data:text/plain,aGVsbG8=', 'data:text/plain;base64,',
                     'aGVs\vbG8='):
            with self.subTest(case=case):
                with self.assertRaises(attachments.AttachmentError) as caught:
                    attachments.decode_base64(case)
                self.assertEqual(caught.exception.code,'invalid_base64')

    def test_invalid_padding_rejected(self):
        for case in ('aGVsbG8', 'a=GVs', 'aGVsbG8=more', 'aGVsbG8==', 'Zh=='):
            with self.subTest(case=case), self.assertRaises(attachments.AttachmentError):
                attachments.decode_base64(case)

if __name__=='__main__': unittest.main()
