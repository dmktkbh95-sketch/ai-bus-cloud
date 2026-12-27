import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from canonical_team_bridge import _valid_now

def test_now_validation():
    assert _valid_now(0) and _valid_now(1_700_000_000)
    for bad in [True, False, -1, float("nan"), float("inf"), "now", None, 10**13]:
        assert not _valid_now(bad), bad
