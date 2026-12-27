import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from drive_ack_observer import observe
EXP = {"PING1": "Gemini"}
def ack(**kw):
    d = {"v":1,"event":"ack","reply_to":"PING1","from":"Gemini","to":"Dot",
         "body":"read confirmed"}; d.update(kw); return json.dumps(d)

def test_bom_bound_with_warning():
    out = observe(EXP, "\ufeff" + ack())
    assert out["bound_ack_ids"] == ["PING1"]
    assert out["warnings"] == ["noncanonical_ack_prefix"]

def test_timestamp_strict():
    assert observe(EXP, ack(timestamp="2026-12-27T12:00:00+09:00"))["bound_ack_ids"]
    assert observe(EXP, ack(timestamp="2026-12-27T12:00:00Z"))["bound_ack_ids"]
    for bad in ["not-a-time", "2026-12-27T12:00:00", "1735689600", ""]:
        out = observe(EXP, ack(timestamp=bad))
        assert out["bound_ack_ids"] == [] and out["conflicting_ids"] == ["PING1"], bad
