"""Strict conversion from Python string offsets to character or UTF-8 byte BIO."""
from disjoint_dataset import SLOT_VOCAB

TYPES = {"TGT": "TARGET", "TARGET": "TARGET", "TIME": "TIME", "RECIP": "RECIP", "QUERY": "QUERY", "LOC": "LOC"}


def _validated(text, spans):
    if type(text) is not str:
        raise ValueError("text must be a string")
    try:
        text.encode("utf-8")
    except UnicodeError as e:
        raise ValueError("invalid unicode") from e
    checked = []
    for item in spans:
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            raise ValueError("invalid span")
        start, end, key = item
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text)
                or type(key) is not str or key not in TYPES):
            raise ValueError("invalid span coordinates or type")
        checked.append((start, end, TYPES[key]))
    checked.sort()
    if any(l[1] > r[0] for l,r in zip(checked,checked[1:])):
        raise ValueError("overlapping spans")
    return checked


def bio_from_spans(text, spans):
    tags = ["O"] * len(text)
    for start,end,kind in _validated(text, spans):
        tags[start:end] = ["B-"+kind]+["I-"+kind]*(end-start-1)
    return tags


def byte_bio_from_spans(text, spans):
    checked = _validated(text, spans)
    offsets = [0]
    for char in text:
        offsets.append(offsets[-1]+len(char.encode("utf-8")))
    tags = [0] * offsets[-1]
    for start,end,kind in checked:
        b,i = "B-"+kind, "I-"+kind
        if b not in SLOT_VOCAB:
            raise ValueError("slot type is not in the current byte model vocabulary")
        a,z=offsets[start],offsets[end]
        tags[a:z]=[SLOT_VOCAB[b]]+[SLOT_VOCAB[i]]*(z-a-1)
    return tags
