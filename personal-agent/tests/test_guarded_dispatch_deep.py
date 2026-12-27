import json, sys, unicodedata
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guard.guarded_dispatch import parse_and_guard, GuardError

def raw(q):
    return json.dumps({"intent":"memo_search","slots":{"query":q},
                       "need_confirm":False,"abstain_reason":None}, ensure_ascii=False)

def test_nfd_normalized_to_nfc():
    nfd = unicodedata.normalize("NFD", "café 한글")
    assert parse_and_guard(raw(nfd)).slots["query"] == "café 한글"

def test_bidi_still_rejected():
    try:
        parse_and_guard(raw("a\u202eb")); assert False
    except GuardError as e:
        assert str(e) == "invalid_slot"

def test_length_cap_after_normalize():
    # 300 NFD Hangul syllables = 600+ codepoints pre-NFC, 300 after: allowed.
    q = unicodedata.normalize("NFD", "한" * 300)
    assert len(parse_and_guard(raw(q)).slots["query"]) == 300
    try:
        parse_and_guard(raw("한" * 301)); assert False
    except GuardError:
        pass
