"""Offline functional fixtures for remaining Python packages.
No model downloads or provider calls. Some fixtures exercise config/types only.
Requires separately reviewed, isolated dependency environments.
"""
import io
import json

def litellm():
    from litellm import ModelResponse
    r = ModelResponse(choices=[{"index":0,"finish_reason":"stop",
                               "message":{"role":"assistant","content":"HARU"}}])
    return r.choices[0].message.content == "HARU"

def autogen():
    from autogen_agentchat.messages import TextMessage
    m = TextMessage(content="HARU",source="fixture")
    return m.content == "HARU" and m.source == "fixture"

def pydantic_ai():
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    return ModelRequest(parts=[UserPromptPart(content="HARU")]).parts[0].content == "HARU"

def crewai():
    from crewai.tasks.task_output import TaskOutput
    return TaskOutput(description="fixture",raw="HARU",agent="fixture").raw == "HARU"

def docling():
    from docling_core.types.doc import DoclingDocument, DocItemLabel
    d = DoclingDocument(name="fixture")
    d.add_text(label=DocItemLabel.PARAGRAPH,text="HARU")
    return "HARU" in d.export_to_markdown()

def browser_use():
    from browser_use import BrowserProfile
    p = BrowserProfile(headless=True)
    return p.headless is True

def whisper():
    import whisper
    import torch
    mel = whisper.log_mel_spectrogram(torch.zeros(16000))
    return mel.ndim == 2 and mel.shape[0] == 80

def faster_whisper():
    from faster_whisper.feature_extractor import FeatureExtractor
    import numpy as np
    f = FeatureExtractor()
    result = f(np.zeros(16000,dtype=np.float32))
    return result.ndim == 2 and result.shape[0] == 80

def silero():
    from silero_vad import get_speech_timestamps
    import torch
    class SilentModel:
        def reset_states(self): pass
        def __call__(self, x, sr): return torch.tensor(0.0)
    return get_speech_timestamps(torch.zeros(16000),SilentModel(),sampling_rate=16000) == []

def easyocr():
    # Decoder contract; no Reader constructor, which may download weights.
    from easyocr.utils import CTCLabelConverter
    c = CTCLabelConverter("AB",{})
    import numpy as np
    return c.decode_greedy(np.array([1,1,0,2]),np.array([4])) == ["AB"]

def mediapipe():
    from mediapipe import Image, ImageFormat
    import numpy as np
    img = Image(image_format=ImageFormat.SRGB,data=np.zeros((2,3,3),dtype=np.uint8))
    return img.width == 3 and img.height == 2

def ultralytics():
    from ultralytics.utils.ops import xyxy2xywh
    import numpy as np
    b = xyxy2xywh(np.array([[0.,0.,2.,4.]]))
    return np.allclose(b,[[1.,2.,2.,4.]]).item()

def openclip():
    import open_clip
    t = open_clip.tokenize(["HARU"])
    return t.ndim == 2 and t.shape[0] == 1

def sentence_transformers():
    from sentence_transformers.util import cos_sim
    import torch
    return abs(float(cos_sim(torch.tensor([1.,0.]),torch.tensor([1.,0.]))[0,0])-1)<1e-6

def paddleocr():
    # Package import alone is not OCR or functional verification.
    # Intentionally not registered as a functional fixture.
    raise NotImplementedError

FINAL = {
    "LiteLLM":litellm, "AutoGen":autogen, "Pydantic AI":pydantic_ai,
    "CrewAI":crewai, "Docling":docling, "Browser Use":browser_use,
    "Whisper":whisper, "faster-whisper":faster_whisper, "Silero VAD":silero,
    "EasyOCR":easyocr, "MediaPipe":mediapipe, "Ultralytics":ultralytics,
    "OpenCLIP":openclip, "Sentence Transformers":sentence_transformers,
}
