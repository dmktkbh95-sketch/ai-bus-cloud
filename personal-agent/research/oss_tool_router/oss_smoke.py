"""Read-only, synthetic adapter smoke harness, registered through existing Router.

No user data, network, shell or model invocation. These handlers test actual
libraries, not their production integration. Missing dependencies fail closed.
"""
from io import BytesIO
from engine import Capability, Grant, Router
from adapters import experimental_capabilities
import json

def only_fixture(handler):
    def read(resource):
        if resource != "oss_smoke":
            raise ValueError("unknown fixture")
        return handler()
    return read

def pdf():
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=72, height=72)
    b = BytesIO()
    w.write(b)
    return {"pages": len(PdfReader(b).pages)}

def spreadsheet():
    from openpyxl import Workbook, load_workbook
    w = Workbook()
    w.active["A1"] = "HARU"
    b = BytesIO()
    w.save(b)
    r = load_workbook(b, read_only=True, data_only=True)
    try:
        return {"cell": r.active["A1"].value}
    finally:
        r.close()

def word():
    from docx import Document
    d = Document()
    d.add_paragraph("HARU")
    b = BytesIO()
    d.save(b)
    return {"text": Document(b).paragraphs[0].text}

def slides():
    from pptx import Presentation
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[6])
    s.shapes.add_textbox(0, 0, 1000000, 1000000).text = "HARU"
    b = BytesIO()
    p.save(b)
    return {"text": Presentation(b).slides[0].shapes[0].text}

def html():
    from bs4 import BeautifulSoup
    return {"text": BeautifulSoup("<h1>HARU</h1>", "html.parser").h1.get_text()}

def image():
    from PIL import Image
    b = BytesIO()
    Image.new("RGB", (2, 3)).save(b, format="PNG")
    b.seek(0)
    with Image.open(b) as im:
        return {"width": im.width, "height": im.height}

def sql():
    import sqlite3
    c = sqlite3.connect(":memory:")
    try:
        return {"value": c.execute("SELECT 42").fetchone()[0]}
    finally:
        c.close()

def graph():
    import networkx as nx
    g = nx.DiGraph([("a", "b"), ("b", "c")])
    return {"path": nx.shortest_path(g, "a", "c")}

HANDLERS = (
    ("pypdf", pdf, {"pages": 1}),
    ("openpyxl", spreadsheet, {"cell": "HARU"}),
    ("docx", word, {"text": "HARU"}),
    ("pptx", slides, {"text": "HARU"}),
    ("beautifulsoup", html, {"text": "HARU"}),
    ("pillow", image, {"width": 2, "height": 3}),
    ("sqlite", sql, {"value": 42}),
    ("networkx", graph, {"path": ["a", "b", "c"]}),
)

def expanded_capabilities():
    return experimental_capabilities() + tuple(
        Capability("smoke_" + name, "read", name, only_fixture(handler))
        for name, handler, _ in HANDLERS)

def smoke():
    router = Router(expanded_capabilities())
    names = frozenset("smoke_" + name for name, _, _ in HANDLERS)
    grant = Grant("synthetic", "synthetic", frozenset({"oss_smoke"}), names)
    report = {}
    for name, _, expected in HANDLERS:
        raw = json.dumps({"tool": "smoke_" + name,
                          "arguments": {"resource_id": "oss_smoke"}})
        result = router.route(raw, grant)
        report[name] = {"passed": result.get("status") == "ok"
                       and result.get("result") == expected,
                       "status": result.get("status"),
                       "code": result.get("code")}
    return report

if __name__ == "__main__":
    report = smoke()
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if all(x["passed"] for x in report.values()) else 1)
