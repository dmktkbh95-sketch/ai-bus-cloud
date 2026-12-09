import io
import unittest
import zipfile
from archive_preflight import inspect_archive

class ArchiveTests(unittest.TestCase):
    def archive(self, entries):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, data in entries:
                z.writestr(name, data)
        buf.seek(0)
        return buf

    def test_valid(self):
        self.assertEqual(len(inspect_archive(self.archive([("src/a.py", "x=1")]))), 1)

    def test_traversal(self):
        with self.assertRaises(ValueError):
            inspect_archive(self.archive([("../a.py", "x=1")]))

    def test_collision(self):
        with self.assertRaises(ValueError):
            inspect_archive(self.archive([("A.py", "x=1"), ("a.py", "x=2")]))

    def test_size(self):
        with self.assertRaises(ValueError):
            inspect_archive(self.archive([("a.py", "x=1")]), max_bytes=1)

    def test_syntax(self):
        with self.assertRaises(SyntaxError):
            inspect_archive(self.archive([("a.py", "def")]))
