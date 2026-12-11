"""Run fixed offline regression sets in isolated, bounded subprocesses."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
FULL = (
    "test_durable_task_queue.py", "test_autonomous_code_runner.py",
    "test_budgeted_model_patch.py", "test_collab_code_integration.py",
    "test_ux_memory.py", "test_haru_dev_service.py",
    "test_jobs_write_transactions.py",
    "test_development_approval_policy.py", "test_macos_dev_sandbox.py",
    "test_mac_ollama_endpoint.py", "test_chat_action_preview.py",
    "test_haru_tick_backoff.py", "test_workflow_metrics.py",
    "test_ai_team_dispatch.py",
)
SUITES = {
    "full": FULL,
    "fast": (
        "test_durable_task_queue.py", "test_haru_dev_service.py",
        "test_mac_ollama_endpoint.py", "test_haru_tick_backoff.py",
        "test_ai_team_dispatch.py",
    ),
}


@dataclass(frozen=True)
class Result:
    name: str
    code: int
    seconds: float
    output: str


def run_one(name):
    started = time.monotonic()
    try:
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "discover",
             "-s", "personal-agent/tests", "-p", name, "-v"],
            cwd=ROOT, timeout=90, text=True, capture_output=True, check=False,
        )
        code = result.returncode
        output = result.stdout + result.stderr
    except subprocess.TimeoutExpired:
        code, output = 124, "Test module timed out after 90 seconds."
    return Result(name, code, time.monotonic() - started, output)


def execute(names, workers):
    if type(workers) is not int or not 1 <= workers <= 2:
        raise ValueError("offline CI allows one or two processes")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return tuple(pool.map(run_one, names))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=tuple(SUITES), default="full")
    parser.add_argument("--workers", type=int, choices=(1, 2), default=2)
    args = parser.parse_args()
    start = time.monotonic()
    results = execute(SUITES[args.suite], args.workers)
    for result in results:
        print(f"== {result.name} | {result.seconds:.3f}s | exit {result.code} ==")
        print(result.output)
    failures = sum(result.code != 0 for result in results)
    print(f"{args.suite}: {len(results) - failures}/{len(results)} modules passed "
          f"with {args.workers} workers in {time.monotonic() - start:.3f}s")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
