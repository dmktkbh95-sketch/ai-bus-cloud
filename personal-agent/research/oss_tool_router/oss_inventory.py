"""HARU 100-component candidate catalog and host discovery (not activation).
No imports of optional packages, installations, network or command execution.
Candidates require upstream license, version and platform review before use.
"""
import importlib.util
import json
import shutil

ROWS = """inference|Ollama:bin:ollama,llama.cpp:bin:llama-cli,Qwen:manual,Transformers:py:transformers,vLLM:py:vllm,MLX:py:mlx,MLX-LM:py:mlx_lm,ONNX Runtime:py:onnxruntime,PyTorch:py:torch,LiteLLM:py:litellm
agents|OpenClaw:manual,Hermes Agent:manual,OpenHands:manual,Letta:py:letta,LangGraph:py:langgraph,AutoGen:py:autogen_agentchat,CrewAI:py:crewai,Pydantic AI:py:pydantic_ai,MCP SDK:py:mcp,Google Workspace MCP:manual
memory|Mem0:py:mem0,Qdrant:py:qdrant_client,Chroma:py:chromadb,FAISS:py:faiss,LanceDB:py:lancedb,Milvus:py:pymilvus,Weaviate:py:weaviate,pgvector:py:pgvector,SQLite:py:sqlite3,DuckDB:py:duckdb
documents|Docling:py:docling,pypdf:py:pypdf,openpyxl:py:openpyxl,python-docx:py:docx,python-pptx:py:pptx,PyMuPDF:py:pymupdf,pdfplumber:py:pdfplumber,Pandoc:bin:pandoc,Apache Tika:manual,Unstructured:py:unstructured
browser|Playwright:py:playwright,Browser Use:py:browser_use,Selenium:py:selenium,Chromium:bin:chromium,Scrapy:py:scrapy,Beautiful Soup:py:bs4,lxml:py:lxml,Robot Framework:py:robot,PyAutoGUI:py:pyautogui,Appium:py:appium
audio|whisper.cpp:bin:whisper-cli,Whisper:py:whisper,faster-whisper:py:faster_whisper,Piper:bin:piper,eSpeak:bin:espeak,FFmpeg:bin:ffmpeg,Silero VAD:py:silero_vad,WebRTC VAD:py:webrtcvad,librosa:py:librosa,SoundFile:py:soundfile
vision|OpenCV:py:cv2,Pillow:py:PIL,Tesseract:bin:tesseract,EasyOCR:py:easyocr,PaddleOCR:py:paddleocr,MediaPipe:py:mediapipe,scikit-image:py:skimage,Ultralytics:py:ultralytics,Diffusers:py:diffusers,OpenCLIP:py:open_clip
coding|Aider:bin:aider,Git:bin:git,Rust:bin:rustc,Cargo:bin:cargo,Tree-sitter:py:tree_sitter,Ruff:bin:ruff,Pytest:py:pytest,Hypothesis:py:hypothesis,Semgrep:bin:semgrep,ShellCheck:bin:shellcheck
knowledge|SearXNG:manual,LlamaIndex:py:llama_index,Haystack:py:haystack,Sentence Transformers:py:sentence_transformers,NetworkX:py:networkx,Z3:py:z3,SymPy:py:sympy,RDFLib:py:rdflib,RapidFuzz:py:rapidfuzz,spaCy:py:spacy
operations|Open WebUI:manual,Docker:bin:docker,Podman:bin:podman,Prometheus:bin:prometheus,Grafana:bin:grafana,OpenTelemetry:py:opentelemetry,Pydantic:py:pydantic,jsonschema:py:jsonschema,Trivy:bin:trivy,OSV-Scanner:bin:osv-scanner"""
PRIORITY = {"Ollama", "Qwen", "Docling", "Mem0", "Letta", "OpenClaw",
    "Hermes Agent", "OpenHands", "LangGraph", "Open WebUI", "Browser Use",
    "Playwright", "MCP SDK", "Google Workspace MCP", "Qdrant", "whisper.cpp",
    "Whisper", "Piper", "eSpeak", "pypdf", "openpyxl", "python-docx"}
FIXTURE = {"Playwright", "eSpeak", "pypdf", "openpyxl", "python-docx",
           "python-pptx", "Beautiful Soup", "Pillow", "SQLite", "NetworkX"}

def catalog():
    items = []
    for row in ROWS.splitlines():
        group, entries = row.split("|")
        for entry in entries.split(","):
            name, probe = entry.split(":", 1)
            items.append({"group": group, "name": name, "probe": probe,
                "priority": name in PRIORITY, "license_review": "pending",
                "adapter": "fixture_code_present" if name in FIXTURE else "not_verified",
                "production_enabled": False})
    if len(items) != 100 or len({x["name"] for x in items}) != 100:
        raise ValueError("invalid catalog")
    return items

def inventory(find_module=importlib.util.find_spec, find_binary=shutil.which):
    for item in catalog():
        probe = item["probe"]
        try:
            if probe.startswith("py:"):
                value = find_module(probe[3:])
                status = "detected" if value is not None else "not_detected"
            elif probe.startswith("bin:"):
                status = "detected" if find_binary(probe[4:]) else "not_detected"
            else:
                status = "manual_check_required"
        except (ImportError, OSError, ValueError):
            status = "probe_error"
        yield dict(item, host_detection=status, live_integration="not_verified")

if __name__ == "__main__":
    print(json.dumps(list(inventory()), ensure_ascii=False, indent=2))
