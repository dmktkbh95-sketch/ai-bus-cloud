"""Additional offline functional fixtures; no downloads, model files or API calls.
Each function imports only the requested dependency. Not production adapters.
"""
from io import BytesIO

def transformers():
    from transformers import BertConfig
    c = BertConfig(hidden_size=32, num_attention_heads=4)
    return c.hidden_size == 32

def pytorch():
    import torch
    return torch.tensor([1, 2]).sum().item() == 3

def mlx():
    import mlx.core as mx
    return mx.sum(mx.array([1, 2])).item() == 3

def onnxruntime():
    import onnxruntime as ort
    return "CPUExecutionProvider" in ort.get_available_providers()

def langgraph():
    from typing import TypedDict
    from langgraph.graph import StateGraph, START, END
    class State(TypedDict):
        value: int
    g = StateGraph(State)
    g.add_node("inc", lambda s: {"value": s["value"] + 1})
    g.add_edge(START, "inc")
    g.add_edge("inc", END)
    return g.compile().invoke({"value": 1}) == {"value": 2}

def mcp():
    from mcp.types import TextContent
    return TextContent(type="text", text="HARU").model_dump()["text"] == "HARU"

def qdrant():
    from qdrant_client import QdrantClient, models
    c = QdrantClient(":memory:")
    try:
        c.create_collection("fixture", vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE))
        c.upsert("fixture", [models.PointStruct(id=1, vector=[1.0, 0.0])])
        return c.count("fixture", exact=True).count == 1
    finally:
        c.close()

def faiss():
    import faiss
    import numpy as np
    index = faiss.IndexFlatL2(2)
    index.add(np.array([[0, 0], [2, 2]], dtype="float32"))
    _, ids = index.search(np.array([[0, 0]], dtype="float32"), 1)
    return int(ids[0][0]) == 0

def duckdb():
    import duckdb
    c = duckdb.connect(":memory:", config={"enable_external_access": "false"})
    try:
        return c.execute("SELECT 40 + 2").fetchone()[0] == 42
    finally:
        c.close()

def pymupdf():
    import pymupdf
    with pymupdf.open() as d:
        d.new_page().insert_text((30, 30), "HARU")
        raw = d.tobytes()
    with pymupdf.open(stream=raw, filetype="pdf") as d:
        return d[0].get_text().strip() == "HARU"

def pdfplumber():
    import pdfplumber
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=72, height=72)
    b = BytesIO()
    w.write(b)
    b.seek(0)
    with pdfplumber.open(b) as d:
        return len(d.pages) == 1

def lxml():
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    root = etree.fromstring(b"<x><value>HARU</value></x>", parser)
    return root.findtext("value") == "HARU"

def scrapy():
    from scrapy import Selector
    return Selector(text="<h1>HARU</h1>").css("h1::text").get() == "HARU"

def selenium():
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as ec
    # No browser driver creation; test locator contract only.
    class Driver:
        def find_element(self, by, value):
            return (by, value)
    return ec.presence_of_element_located((By.ID, "fixture"))(Driver()) == (By.ID, "fixture")

def webrtcvad():
    import webrtcvad
    return webrtcvad.Vad(2).is_speech(bytes(320), 16000) is False

def soundfile():
    import soundfile as sf
    import numpy as np
    b = BytesIO()
    sf.write(b, np.zeros(160), 16000, format="WAV")
    b.seek(0)
    data, rate = sf.read(b)
    return len(data) == 160 and rate == 16000

def librosa():
    import librosa
    import numpy as np
    return len(librosa.resample(np.zeros(1600), orig_sr=16000, target_sr=8000)) == 800

def opencv():
    import cv2
    import numpy as np
    im = np.zeros((2, 3, 3), dtype=np.uint8)
    return cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).shape == (2, 3)

def skimage():
    from skimage.color import rgb2gray
    import numpy as np
    return rgb2gray(np.zeros((2, 3, 3))).shape == (2, 3)

def hypothesis():
    from hypothesis import given, settings, strategies as st
    @settings(max_examples=8, database=None, derandomize=True)
    @given(st.integers())
    def check(x):
        assert x + 0 == x
    check()
    return True

def pytest():
    import pytest
    with pytest.raises(ValueError):
        raise ValueError("fixture")
    return True

def z3():
    import z3
    x = z3.Int("x")
    s = z3.Solver()
    s.set(timeout=1000)
    s.add(x == 1, x == 2)
    return s.check() == z3.unsat

def sympy():
    import sympy as s
    x = s.Symbol("x")
    return s.diff(x**2, x) == 2*x

def rdflib():
    from rdflib import Graph, URIRef
    g = Graph()
    a, p, b = map(URIRef, ("urn:a", "urn:p", "urn:b"))
    g.add((a, p, b))
    return list(g.objects(a, p)) == [b]

def rapidfuzz():
    from rapidfuzz.fuzz import ratio
    return ratio("HARU", "HARU") == 100

def spacy():
    import spacy
    return [t.text for t in spacy.blank("en")("HARU works")] == ["HARU", "works"]

def pydantic():
    from pydantic import BaseModel
    class Item(BaseModel):
        value: int
    return Item(value="42").value == 42

def jsonschema():
    from jsonschema import validate, ValidationError
    schema = {"type": "integer"}
    validate(42, schema)
    try:
        validate("42", schema)
    except ValidationError:
        return True
    return False

def opentelemetry():
    from opentelemetry import trace
    return not trace.get_current_span().get_span_context().is_valid

FIXTURES = {
    "Transformers": transformers, "PyTorch": pytorch, "MLX": mlx,
    "ONNX Runtime": onnxruntime, "LangGraph": langgraph, "MCP SDK": mcp,
    "Qdrant": qdrant, "FAISS": faiss, "DuckDB": duckdb, "PyMuPDF": pymupdf,
    "pdfplumber": pdfplumber, "lxml": lxml, "Scrapy": scrapy, "Selenium": selenium,
    "WebRTC VAD": webrtcvad, "SoundFile": soundfile, "librosa": librosa,
    "OpenCV": opencv, "scikit-image": skimage, "Hypothesis": hypothesis,
    "Pytest": pytest, "Z3": z3, "SymPy": sympy, "RDFLib": rdflib,
    "RapidFuzz": rapidfuzz, "spaCy": spacy, "Pydantic": pydantic,
    "jsonschema": jsonschema, "OpenTelemetry": opentelemetry,
}
