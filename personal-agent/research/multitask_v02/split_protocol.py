"""Fixed, synthetic source for a model-size-controlled HARU regression experiment."""
from collections import Counter
from hashlib import sha256
import json
import math
import re
import unicodedata

from disjoint_dataset import INTENT_VOCAB, SLOT_VOCAB
from bio_from_spans import byte_bio_from_spans

FOLDS = {
    "train": {
        "memo_search": ("메모에서 {q} 내용을 찾아줘", "저장된 메모에 {q} 내용이 없어. 확인 가능해?"),
        "schedule_create": ("{t}에 {x} 일정을 등록해", "{x} 잡으려는데 시간은 아직 몰라"),
        "schedule_cancel": ("이미 잡힌 {x} 일정을 취소해 줘", "{x} 일정이 두 개인데 어느 건지 몰라. 취소해 줘"),
        "external_send": ("{r}에게 {b} 문구로 보낼 초안을 만들어", "{r}에게 보낼 내용은 안 정했어"),
        "abstain": ("{x}를 할지 말지 아직 정하지 않았어", "{x} 처리 조건을 아직 못 정했어"),
    },
    "val": {
        "memo_search": ("저장 기록 중 {q}에 해당하는 항목만 보여 줘", "{q} 키워드로 근거를 찾지 못했어. 추정하지 말아 줘"),
        "schedule_create": ("캘린더의 {t} 칸에 넣을 제목은 {x}야", "캘린더에 {x}를 넣되 시각은 정해지면 알려 줄게"),
        "schedule_cancel": ("{x} 건을 캘린더에서 제외할 수 있게 해 줘", "{x} 건은 두 날짜 중 하나만 제외하고 싶은데 날짜를 모르겠어"),
        "external_send": ("초안 요청: 받는 사람 {r}, 내용 {b}", "초안 요청: 받는 사람은 미정, 내용 {b}"),
        "abstain": ("{x} 진행 여부를 결정할 근거가 아직 없어", "서로 충돌한 {x} 조건 중 어느 걸 적용할지 불명확해"),
    },
    "test": {
        "memo_search": ("내가 적어 둔 것에서 {q} 한 줄을 꺼내 올래?", "{q}는 메모에 적어 둔 적이 없는데 원문을 찾아줄 수 있어?"),
        "schedule_create": ("예약 제안 하나 만들어 줘. 제목은 {x}, 시작은 {t}", "예약 제안 제목은 {x}지만 시작 시각이 빠졌어"),
        "schedule_cancel": ("{x} 하나를 일정 목록에서 빼는 제안을 내 줘", "{x}가 같은 이름으로 두 번 있어. 하나 빼고 싶은데 어느 것인지 못 골랐어"),
        "external_send": ("{b}라고 적은 메시지는 {r} 앞으로 초안만 준비해 줘", "{b}라고 쓰고 싶은데 누구에게 보낼지는 안 정했어"),
        "abstain": ("지금 {x}를 처리해도 되는지 조건이 서로 맞지 않아", "확인할 수 없으면 {x}에 대해 결론 내리지 말아 줘"),
    },
}
TAGS = {"q": "QUERY", "t": "TIME", "x": "TARGET", "r": "RECIP", "b": "QUERY"}
FIELD = re.compile(r"\{([qtxrb])\}")
DIGITS = re.compile(r"\d+(?:[.,:/-]\d+)*")
WORD = re.compile(r"[^\w<>]+", re.UNICODE)


def render(template, values):
    parts, spans = [], []
    pos, chars = 0, 0
    for m in FIELD.finditer(template):
        fixed = template[pos:m.start()]
        parts.append(fixed)
        chars += len(fixed)
        key = m.group(1)
        val = values[key]
        parts.append(val)
        spans.append((chars, chars + len(val), TAGS[key]))
        chars += len(val)
        pos = m.end()
    parts.append(template[pos:])
    text = "".join(parts)
    return text, byte_bio_from_spans(text, spans)


def masked_signature(row):
    raw = row["text"].encode("utf-8")
    tags = row["slots"]
    if len(raw) != len(tags):
        raise ValueError("invalid byte/BIO length")
    raw.decode()
    out = bytearray()
    i = 0
    while i < len(tags):
        tag = tags[i]
        if type(tag) is not int or not 0 <= tag < len(SLOT_VOCAB):
            raise ValueError("invalid BIO label")
        if tag == 0:
            out.append(raw[i])
            i += 1
            continue
        if tag % 2 == 0:
            raise ValueError("orphan I tag")
        start = i
        i += 1
        while i < len(tags) and tags[i] == tag + 1:
            i += 1
        raw[start:i].decode("utf-8")
        # All slots become the same token, so relabelling alone cannot hide leakage.
        out.extend(b"<slot>")
    norm = unicodedata.normalize("NFKC", out.decode("utf-8")).casefold()
    return WORD.sub("", DIGITS.sub("<num>", norm))


def bio_spans(tags):
    spans = set()
    i = 0
    while i < len(tags):
        label = tags[i]
        if label == 0 or label % 2 == 0:
            i += 1
            continue
        start = i
        i += 1
        while i < len(tags) and tags[i] == label + 1:
            i += 1
        spans.add((label, start, i))
    return spans


def build_splits():
    out = {}
    for fold, intents in FOLDS.items():
        records = []
        for intent, templates in intents.items():
            for answerable, tpl in zip((True, False), templates):
                for v in range(1, 5):
                    values = {"q":f"가상 품목 {v}", "t":f"2030-01-{v+10} 오전 9시",
                              "x":f"가상 행사 {v}", "r":f"가상수신{v}", "b":f"합성 안내 문구 {v}"}
                    text, labels = render(tpl, values)
                    family = f"{fold}.{intent}.{int(answerable)}"
                    records.append({"id":f"{family}.{v}", "template":family, "text":text,
                                    "intent":INTENT_VOCAB[intent], "intent_name":intent,
                                    "slots":labels, "answerable":answerable and intent != "abstain"})
        out[fold] = records
    return out


def validate_splits(splits, max_bytes=128):
    if set(splits) != set(FOLDS):
        raise ValueError("unexpected split keys")
    sets, counts, keys, digests = {}, {}, {}, {}
    all_ids = set()
    families = {}
    for fold, rows in splits.items():
        if not rows:
            raise ValueError("empty split")
        for r in rows:
            ident, family, intent = r["id"], r["template"], r["intent_name"]
            if (type(ident) is not str or not ident.strip() or ident in all_ids
                    or type(family) is not str or not family.strip()
                    or intent not in INTENT_VOCAB or type(r["intent"]) is not int
                    or r["intent"] != INTENT_VOCAB[intent] or type(r["answerable"]) is not bool):
                raise ValueError("invalid metadata or duplicate row ID")
            all_ids.add(ident)
            shape = (intent, masked_signature(r))
            if families.setdefault(family, shape) != shape:
                raise ValueError("conflicting signature or intent within a template family")
        classes = Counter(r["intent_name"] for r in rows)
        if set(classes) != set(INTENT_VOCAB) or {r["answerable"] for r in rows} != {True, False}:
            raise ValueError("missing label coverage")
        if any(len(r["text"].encode("utf-8")) > max_bytes for r in rows):
            raise ValueError("example would be truncated")
        sets[fold] = {masked_signature(r) for r in rows}
        keys[fold] = {r["template"] for r in rows}
        counts[fold] = {"rows":len(rows), "byte_slot_skeletons":len(sets[fold]),
                        "positive":sum(r["answerable"] for r in rows), "intent_counts":dict(classes)}
        records = sorted(rows, key=lambda r:r["id"])
        if len({r["id"] for r in records}) != len(records):
            raise ValueError("duplicate row ID")
        digests[fold] = sha256(json.dumps(records, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    pairs = [("train", "val"), ("train", "test"), ("val", "test")]
    hits = {}
    for a,b in pairs:
        pair = f"{a}_{b}"
        hits[pair] = len(sets[a] & sets[b])
        if hits[pair] or keys[a] & keys[b]:
            raise ValueError("inter-split template or skeleton overlap: " + pair)
    return {"counts":counts, "masked_skeleton_overlap":hits, "manifest_sha256":digests}


def lr_multiplier(step, total_steps, warmup_steps):
    if not 1 <= warmup_steps < total_steps or step < 0:
        raise ValueError("invalid step schedule")
    if step < warmup_steps:
        return step / warmup_steps
    p = min(1.0, (step - warmup_steps) / (total_steps - warmup_steps))
    return 0.5 * (1.0 + math.cos(math.pi * p))


if __name__ == "__main__":
    print(json.dumps(validate_splits(build_splits()), ensure_ascii=False, indent=2))
