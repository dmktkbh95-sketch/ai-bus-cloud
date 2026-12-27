import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from durable_task_queue import _valid_path, _paths_conflict, _path_key

def test_bypass_segments_rejected():
    for p in ["a/.GIT./config", "a/.git /config", "CON", "a/CON.txt",
              "a/b.py ", "a/b.py.", "a/\u200bb.py", "a/b\u202e.py", "a/lpt1"]:
        assert not _valid_path(p), p

def test_normal_paths_and_conflict_key():
    assert _valid_path("a/b.py") and _valid_path("src/control.py")
    assert _paths_conflict({_path_key("a/B.py")}, {_path_key("a/b.py")})
    assert _paths_conflict({_path_key("a/b.py.")}, {_path_key("a/b.py")})
