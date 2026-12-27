import pathlib,sys,unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).parent/'personal-agent/server'))
import document_search as d

class Spelling(unittest.TestCase):
    def test_one_edit(self):
        for left,right in [('scheduel','schedule'),('schedulex','schedule'),('scheule','schedule'),('scheduia','schedula')]:
            self.assertTrue(d._one_edit(left,right))
        for left,right in [('schedule','schedule'),('cat','dog'),('alpha','alphabet')]:
            self.assertFalse(d._one_edit(left,right))
    def test_fallback_and_installed_backend_parity(self):
        text='schedule schedules scheduled schedule unrelated'
        expected=['schedule']
        with patch.object(d.metadata,'version',side_effect=d.metadata.PackageNotFoundError):
            self.assertEqual(d._similar_word('scheduel',text),expected)
        self.assertEqual(d._similar_word('scheduel',text),expected)
    def test_bound_and_no_structured_identifiers(self):
        for q in ('a','hello world','abc123','1234','x'*33):
            self.assertEqual(d._similar_word(q,'hello world abcdef'),[])
        self.assertEqual(d._similar_word('scheduel','schedule schedule'),['schedule'])
        self.assertEqual(d._similar_word('scheduel','schedxxx'),[])
