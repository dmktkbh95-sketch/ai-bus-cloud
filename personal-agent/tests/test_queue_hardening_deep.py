import hashlib, json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from haru_queue_hardening import verify_manifest

def run(entries, root="."):
    raw = json.dumps({"artifact_manifest": entries}).encode()
    return verify_manifest(raw, hashlib.sha256(raw).hexdigest(), root)

def test_malformed_entries_fail_closed_not_crash():
    for entries in [[42], ["x"], [None], [{"file": "a"}]]:
        out = run(entries)
        assert out["all_valid"] is False and out["files"][0][1] == "MALFORMED"

def test_case_insensitive_duplicate_and_symlink():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td); (root / "A.py").write_bytes(b"x")
        (root / "link.py").symlink_to(root / "A.py")
        h = hashlib.sha256(b"x").hexdigest()
        out = run([{"file": "A.py", "sha256": h, "bytes": 1},
                   {"file": "a.py", "sha256": h, "bytes": 1}], td)
        assert out["all_valid"] is False and out["files"][1][1] == "MALFORMED"
        out = run([{"file": "link.py", "sha256": h, "bytes": 1}], td)
        assert out["all_valid"] is False and out["files"][0][1] == "MISSING_OR_UNSAFE"
        out = run([{"file": "A.py", "sha256": h, "bytes": 1}], td)
        assert out["all_valid"] is True

def test_payload_validation():
    import tempfile
    from haru_queue_hardening import FencedQueue
    with tempfile.TemporaryDirectory() as td:
        q = FencedQueue(str(Path(td) / "q.db"))
        assert q.enqueue("ok", {"a": [1, "x", None, True, 1.5]}, 1)
        for bad in [{"a": float("nan")}, {1: 2}, {"a": "\ud800"}, {"a": b"x"},
                    {"a": {2: 3}}, {"a": (1, 2)}]:
            try:
                q.enqueue("bad", bad, 1); assert False, bad
            except ValueError as e:
                assert str(e) == "invalid_payload"
        deep = cur = {}
        for _ in range(20):
            cur["a"] = {}; cur = cur["a"]
        try:
            q.enqueue("deep", deep, 1); assert False
        except ValueError:
            pass
