import sys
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
