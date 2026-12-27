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

    def test_compressed_input_is_bounded_before_zip_parser(self):
        with self.assertRaisesRegex(ValueError, "compressed archive"):
            inspect_archive(io.BytesIO(b"not a ZIP"), max_archive_bytes=1)

    def test_implicit_parent_collision_in_both_orders(self):
        entries = [("data", "x"), ("DATA/example.py", "x=1")]
        for ordered in (entries, entries[::-1]):
            with self.subTest(ordered=ordered), self.assertRaisesRegex(ValueError, "conflicting"):
                inspect_archive(self.archive(ordered))

    def test_aliases_are_rejected(self):
        for name in ("src//x.py", "src/./x.py", "dir /x.py", "a/../x.py"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                inspect_archive(self.archive([(name, "x=1")]))
        data = self.archive([("a#b.py", "x=1")]).getvalue().replace(b"a#b.py", b"a\x00b.py")
        with self.assertRaises(ValueError):
            inspect_archive(io.BytesIO(data))

    def test_special_mode_and_directory_data_rejected(self):
        entry = zipfile.ZipInfo("pipe")
        entry.create_system = 3
        entry.external_attr = 0o010600 << 16
        for item in (entry, "dir/"):
            with self.subTest(item=item), self.assertRaises(ValueError):
                inspect_archive(self.archive([(item, "data")]))

    def test_empty_directory_with_child(self):
        self.assertEqual(len(inspect_archive(self.archive([("src/", ""), ("src/a.py", "x=1")]))), 1)

    def test_unsupported_compression_rejected(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_BZIP2) as archive:
            archive.writestr("a.txt", "data")
        with self.assertRaisesRegex(ValueError, "encoding"):
            inspect_archive(buf)

    def test_python_must_compile_even_with_uppercase_extension(self):
        with self.assertRaises(SyntaxError):
            inspect_archive(self.archive([("module.PY", "return 1")]))

    def test_excessive_path_depth_and_length_are_rejected(self):
        for path in ("a/" * 40 + "test.txt", "x" * 600):
            with self.subTest(path_length=len(path)), self.assertRaisesRegex(ValueError, "unsafe"):
                inspect_archive(self.archive([(path, "data")]))
