"""Host-only catalog-to-fixture bridge. Never imported into the model tool router.
Only fixed fixture names are executable; catalog detection never authorizes them.
Use disposable environments. Timeouts are not OS-level sandboxing.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from oss_inventory import catalog
from oss_extended_fixtures import FIXTURES as ORIGINAL
from oss_extra_fixtures import EXTRA
from oss_final_fixtures import FINAL
from oss_local_services import SERVICES

if (set(ORIGINAL) & set(EXTRA) or set(ORIGINAL) & set(FINAL)
        or set(EXTRA) & set(FINAL)):
    raise ValueError('duplicate fixture names')
FIXTURES = {**ORIGINAL, **EXTRA, **FINAL}

HERE = Path(__file__).resolve().parent

def coverage():
    return [
        dict(row, extended_fixture=row["name"] in FIXTURES,
             local_service_adapter=row["name"] in SERVICES, verification="not_run")
        for row in catalog()
    ]

def child(name):
    if name not in FIXTURES:
        return 2
    try:
        result = FIXTURES[name]()
    except ImportError:
        return 3
    except Exception:
        return 4
    return 0 if result is True else 5

def run(name, timeout=60):
    if name not in FIXTURES:
        return {"name": name, "status": "no_extended_fixture"}
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise ValueError("timeout outside 1..120")
    # Avoid inheriting provider keys or personal config. Not a security sandbox.
    with tempfile.TemporaryDirectory(prefix="haru-oss-") as tmp:
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR",
               "LANG", "LC_ALL") if k in os.environ}
        env.update({"HOME": tmp, "USERPROFILE": tmp, "TMPDIR": tmp,
                    "TEMP": tmp, "TMP": tmp, "XDG_CACHE_HOME": tmp,
                    "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                    "TOKENIZERS_PARALLELISM": "false",
                    "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        try:
            proc = subprocess.run(
                [sys.executable, "-B", str(HERE / "oss_batch.py"), "--child", name],
                cwd=tmp, env=env, timeout=timeout, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        except subprocess.TimeoutExpired:
            return {"name": name, "status": "timeout"}
        except OSError:
            return {"name": name, "status": "launch_error"}
    return {"name": name, "status": {0: "fixture_passed", 2: "invalid_fixture",
            3: "dependency_unavailable", 4: "fixture_error",
            5: "assertion_failed"}.get(proc.returncode, "process_failed")}

def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--coverage", action="store_true")
    modes.add_argument("--run", nargs="+", choices=sorted(FIXTURES))
    modes.add_argument("--all-fixtures", action="store_true")
    modes.add_argument("--child", choices=sorted(FIXTURES),
                       help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        return child(args.child)
    if args.coverage:
        print(json.dumps(coverage(), indent=2))
        return 0
    names = sorted(FIXTURES) if args.all_fixtures else list(dict.fromkeys(args.run))
    report = [run(name) for name in names]
    print(json.dumps(report, indent=2))
    return 0 if all(r["status"] == "fixture_passed" for r in report) else 1

if __name__ == "__main__":
    raise SystemExit(main())
