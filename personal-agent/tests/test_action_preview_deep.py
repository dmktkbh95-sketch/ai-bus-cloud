import json, sqlite3, sys, unicodedata
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from action_preview import is_candidate, preview_model_reply

VALID = '{"intent":"abstain","slots":{},"need_confirm":false,"abstain_reason":"x"}'

def test_bypass_formats_audited_not_promoted():
    for raw in ["\ufeff" + VALID, "\u200b" + VALID, "```json\n" + VALID + "\n```",
                "```\n" + VALID + "\n```", '[{"intent":"memo_search"}]']:
        assert is_candidate(raw), raw[:20]
        out = preview_model_reply(raw, "", None)
        assert out["action"] == "abstain"
        assert out["reason"] == "noncanonical_candidate_format"

def test_plain_text_not_candidate():
    for raw in ["안녕하세요", "```python\nprint(1)\n```", "[1,2,3]", "", None, 42]:
        assert not is_candidate(raw)
        assert preview_model_reply(raw, "", None) is None

def test_canonical_still_parsed():
    out = preview_model_reply(VALID, "", None)
    assert out["action"] == "abstain" and out["reason"] == "model_abstain"

def _memo_con(body):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE memories (body TEXT, consent INTEGER, scope TEXT)")
    con.execute("INSERT INTO memories VALUES (?, 1, 'user')", (body,))
    return con

def _proposal(query):
    return json.dumps({"intent": "memo_search", "slots": {"query": query},
                       "need_confirm": False, "abstain_reason": None},
                      ensure_ascii=False)

def test_nfd_memo_stays_verified():
    # Stored body keeps NFD (memory.normalize preserves it); the trusted
    # request and the model proposal may each arrive NFD or NFC. Every
    # combination must keep condition+evidence verified.
    text = "합성 항목"
    nfd = unicodedata.normalize("NFD", text)
    for stored in (text, nfd):
        for request in (f"메모 검색: {text}", unicodedata.normalize("NFD", f"메모 검색: {text}")):
            for query in (text, nfd):
                out = preview_model_reply(_proposal(query), request, _memo_con(stored))
                assert out["conditionVerified"] is True, (stored, request, query)
                assert out["evidenceVerified"] is True, (stored, request, query)
    # A genuinely different query still fails closed.
    out = preview_model_reply(_proposal("다른 항목"), f"메모 검색: {text}", _memo_con(nfd))
    assert out["conditionVerified"] is False and out["evidenceVerified"] is False
