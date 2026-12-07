"""Additional host-only in-memory library fixtures, no model downloads.
Run from a disposable environment with egress blocked; no credentials or real data.
These exercise selected APIs rather than prove full production capability.
"""
import tempfile
from pathlib import Path

def chroma():
    import chromadb
    from chromadb.config import Settings
    c = chromadb.EphemeralClient(settings=Settings(anonymized_telemetry=False))
    x = c.create_collection("haru_fixture", embedding_function=None)
    x.add(ids=["one"], embeddings=[[1.0,0.0]], documents=["HARU"])
    return x.get(ids=["one"])["documents"] == ["HARU"]

def lancedb():
    import lancedb
    with tempfile.TemporaryDirectory() as d:
        db = lancedb.connect(d)
        t = db.create_table("fixture", data=[{"id":"a","vector":[1.0,0.0]}])
        return t.count_rows() == 1

def pgvector():
    from pgvector import Vector
    v = Vector([1.0,2.0])
    return v.to_list() == [1.0,2.0]

def pymilvus():
    from pymilvus import FieldSchema, DataType
    f = FieldSchema(name="fixture",dtype=DataType.INT64,is_primary=True)
    return f.name == "fixture" and f.is_primary

def weaviate():
    from weaviate.classes.config import Property, DataType
    p = Property(name="fixture",data_type=DataType.TEXT)
    return p.name == "fixture"

def unstructured():
    from unstructured.documents.elements import Title
    return Title("HARU").text == "HARU"

def robot():
    from robot.api import TestSuite
    suite = TestSuite("fixture")
    t = suite.tests.create("case")
    t.body.create_keyword("Should Be Equal", args=["HARU","HARU"])
    from io import StringIO
    result = suite.run(output=None,log=None,report=None,stdout=StringIO(),stderr=StringIO())
    return result.return_code == 0

def appium():
    from appium.options.android import UiAutomator2Options
    o = UiAutomator2Options().load_capabilities({"platformName":"Android","appium:automationName":"UiAutomator2"})
    return o.to_capabilities().get("platformName") == "Android"

def tree_sitter():
    from tree_sitter import Point
    return Point(1,2).row == 1 and Point(1,2).column == 2

def llama_index():
    from llama_index.core.schema import TextNode
    return TextNode(text="HARU").get_content() == "HARU"

def haystack():
    from haystack import Document
    return Document(content="HARU").content == "HARU"

def diffusers():
    from diffusers import DDIMScheduler
    s = DDIMScheduler(num_train_timesteps=10)
    s.set_timesteps(2)
    return len(s.timesteps) == 2

EXTRA = {
    "Chroma":chroma,"LanceDB":lancedb,"pgvector":pgvector,"Milvus":pymilvus,
    "Weaviate":weaviate,"Unstructured":unstructured,"Robot Framework":robot,
    "Appium":appium,"Tree-sitter":tree_sitter,"LlamaIndex":llama_index,
    "Haystack":haystack,"Diffusers":diffusers,
}
