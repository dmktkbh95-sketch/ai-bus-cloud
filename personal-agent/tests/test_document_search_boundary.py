"""Exact source excerpts for search terms straddling long-line window boundaries."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from document_search import search_extracted_text, WINDOW

class BoundaryTests(unittest.TestCase):
    def test_crossing_original_window_boundary_is_not_lost(self):
        term = '캠페인일정'
        for boundary in (500, 1000, 19500):
            for left in range(1, len(term)):
                with self.subTest(boundary=boundary, left=left):
                    source = '가' * (boundary-left) + term + '나' * 505
                    result = search_extracted_text(term, source)
                    self.assertTrue(result['matched'])
                    self.assertEqual(len(result['snippets']), 1)
                    snippet = result['snippets'][0]
                    self.assertIn(term, snippet['text'])
                    self.assertEqual(snippet['text'], source[snippet['offset']:snippet['offset']+WINDOW])
                    self.assertEqual(snippet['line'], 1)

    def test_overlapping_windows_do_not_crowd_out_other_matches(self):
        term = 'campaign'
        source = 'x'*300 + term + 'x'*1000 + term + 'x'*500 + '\n' + term
        result = search_extracted_text(term, source)
        self.assertEqual(len(result['snippets']), 3)
        first, second, third = result['snippets']
        self.assertEqual([first['line'],second['line'],third['line']],[1,1,2])
        self.assertLessEqual(first['offset']+len(first['text']), second['offset'])
        for snippet in (first,second):
            self.assertIn(term, snippet['text'])
            self.assertEqual(snippet['text'],source[snippet['offset']:snippet['offset']+WINDOW])

    def test_short_lines_keep_exact_contract(self):
        self.assertEqual(search_extracted_text('일정','일정\n다른 행')['snippets'], [{'line':1,'text':'일정'}])

if __name__ == '__main__':
    unittest.main()
