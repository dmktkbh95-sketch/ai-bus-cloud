"""Synthetic Open WebUI selection and authenticated record projection."""
import ast
import base64
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from webui_document_contract import selected_file_id, prepare_text_upload


class WebUIDocumentContractTests(unittest.TestCase):
    def test_only_single_uploaded_file_selection(self):
        self.assertEqual(selected_file_id([{"type": "file", "id": "f1", "content": "untrusted"}]), "f1")
        for files in ([], None, [{"type": "url", "id": "f1"}],
                      [{"type": "file", "id": ""}],
                      [{"type": "file", "id": " f1 "}],
                      [{"type": "file", "id": "f1"}] * 2):
            with self.subTest(files=files), self.assertRaises(ValueError):
                selected_file_id(files)

    def record(self, **changes):
        return {"id": "f1", "user_id": "owner", "filename": "일정.MD",
                "data": {"content": "합성 test"}, **changes}

    def test_authorized_record_binding_and_exact_content(self):
        result = prepare_text_upload("owner", "f1", self.record())
        self.assertEqual(result, {"filename": "일정.MD",
                         "content_b64": base64.b64encode("합성 test".encode()).decode()})

    def test_disputed_owner_id_or_input_fails_closed(self):
        for owner, file_id, row in (("other", "f1", self.record()),
                                    ("owner", "f2", self.record()),
                                    ("owner", "f1", None),
                                    ("", "f1", self.record(user_id="")),
                                    ("owner", "f1", self.record(id=None)),
                                    ("owner", "f1", self.record(data=[])),
                                    ("owner", "f1", self.record(data={"content":" "})),
                                    ("owner", "f1", self.record(data={"content":"\ud800"}))):
            with self.subTest(owner=owner, file_id=file_id), self.assertRaises(ValueError):
                prepare_text_upload(owner, file_id, row)

    def test_paths_unsupported_formats_and_oversize_are_rejected(self):
        for name in ("../a.txt", "a\\b.md", "a\x00.md", "a.pdf", "x"*201+".txt", "  a.txt"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                prepare_text_upload("owner", "f1", self.record(filename=name))
        with self.assertRaises(ValueError):
            prepare_text_upload("owner", "f1", self.record(data={"content":"한" * (4*1024*1024)}))


class V1DocumentGateTests(unittest.TestCase):
    def test_unimplemented_attachment_request_cannot_look_like_normal_chat(self):
        # Compile the real handler alone to avoid starting the host or loading personal data.
        source = Path(__file__).resolve().parents[1] / "server" / "app.py"
        tree = ast.parse(source.read_text())
        handler = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                       and n.name == "_handle_v1_chat")
        namespace = {}
        exec(compile(ast.Module(body=[handler], type_ignores=[]), str(source), "exec"), namespace)
        class Fixture:
            def __init__(self, payload):
                self.payload = payload
                self.error = None
            def _read_json(self):
                return self.payload, None
            def _v1_error(self, status, message, **details):
                self.error = (status, details)
        for attachment in (["a" * 32], [], None, "invalid"):
            with self.subTest(attachment=attachment):
                obj = Fixture({"haru_attachments": attachment,
                               "messages": [{"role": "user", "content": "synthetic question"}]})
                namespace["_handle_v1_chat"](obj)
                self.assertEqual(obj.error, (400, {"param": "haru_attachments", "code": "attachments_not_supported"}))
        obj = Fixture({})
        namespace["_handle_v1_chat"](obj)
        self.assertEqual(obj.error, (400, {"param": "messages"}))


if __name__ == "__main__":
    unittest.main()
