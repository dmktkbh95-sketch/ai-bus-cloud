"""Run fixed offline regression sets in isolated, bounded subprocesses."""
import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
FULL = (
    "test_ux_source_and_style.py",
    "test_haru_queue_hardening.py",
    "test_durable_task_queue.py", "test_autonomous_code_runner.py",
    "test_budgeted_model_patch.py", "test_collab_code_integration.py",
    "test_ux_memory.py", "test_haru_dev_service.py",
    "test_jobs_write_transactions.py",
    "test_development_approval_policy.py", "test_macos_dev_sandbox.py",
    "test_mac_ollama_endpoint.py", "test_chat_action_preview.py",
    "test_haru_tick_backoff.py", "test_workflow_metrics.py",
    "test_ai_team_dispatch.py", "test_ai_team_refill.py",
    "test_ai_team_dispatch_efficiency.py",
    "test_condition_challenge.py",
    "test_drive_ack_observer.py", "test_gmail_history_cursor.py",
    "test_gmail_history_poller.py",
    "test_mac_remote_oss.py",
    "test_local_device_enrollment.py",
    "test_local_pairing_host.py",
    "test_remote_action_grant.py",
    "test_local_focus_dispatch.py",
    "test_handoff_evidence.py",
    "test_exact_local_focus_host.py",
    "test_local_remote_capability_status.py",
    "test_local_monitor_writer.py",
)
FIXED_MODULES = {"test_condition_challenge.py": ("personal-agent/research/multitask_v02", 7)}

SUITES = {
    "full": FULL,
    "team": ("test_ai_team_dispatch.py", "test_ai_team_refill.py",
             "test_ai_team_dispatch_efficiency.py"),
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
    ran: int = 0
    skipped: int = 0
    expected_failures: int = 0


def counts(stderr):
    """Use unittest's final summary; no result may pass with no executed tests."""
    match = re.search(r"(?m)^Ran (\d+) tests? in [0-9.]+s\s*\n(?:\s*\n)?(?:OK|FAILED)(?: \(([^\n]*)\))?\s*$", stderr)
    if match is None:
        return None
    total = int(match.group(1))
    details = match.group(2) or ""
    def value(name):
        found = re.search(r"(?:^|, )" + name + r"=(\d+)(?:,|$)", details)
        return int(found.group(1)) if found else 0
    skipped, expected = value("skipped"), value("expected failures")
    if skipped + expected > total:
        return None
    return total, skipped, expected


def run_one(name):
    started = time.monotonic()
    test_directory, expected_count = FIXED_MODULES.get(name, ("personal-agent/tests", None))
    try:
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "discover",
             "-s", test_directory, "-p", name, "-v"],
            cwd=ROOT, timeout=90, text=True, capture_output=True, check=False,
        )
        code = result.returncode
        output = result.stdout + result.stderr
        observed = counts(result.stderr)
        if code == 0 and (observed is None or observed[0] <= observed[1] + observed[2]):
            code = 65
            output += "\nHARU: no positive executed-test evidence.\n"
        if code == 0 and expected_count is not None and observed != (expected_count, 0, 0):
            code = 65
            output += "\nHARU: fixed denominator collection mismatch.\n"
    except subprocess.TimeoutExpired:
        code, output = 124, "Test module timed out after 90 seconds."
        observed = None
    return Result(name, code, time.monotonic() - started, output, *(observed or (0,0,0)))


def execute(names, workers):
    if type(workers) is not int or not 1 <= workers <= 2:
        raise ValueError("offline CI allows one or two processes")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return tuple(pool.map(run_one, names))


def measured_run(names, workers):
    start = time.monotonic()
    results = execute(names, workers)
    return results, {"workers":workers,"seconds":round(time.monotonic()-start,6),
                     "passed_modules":sum(r.code==0 for r in results),
                     "modules":[{"name":r.name,"exit_code":r.code,
                                 "seconds":round(r.seconds,6),"ran":r.ran,
                                 "skipped":r.skipped,"expected_failures":r.expected_failures}
                                for r in results]}


def compare_runs(serial, parallel):
    """Report speedup only on successful, equal-coverage measurements."""
    def coverage(run):
        return [(m["name"],m["ran"],m["skipped"],m["expected_failures"]) for m in run["modules"]]
    comparable = (bool(serial["modules"]) and coverage(serial)==coverage(parallel)
                  and all(m["exit_code"]==0 and m["ran"]>m["skipped"]+m["expected_failures"]
                          for run in (serial,parallel) for m in run["modules"])
                  and serial["seconds"]>0 and parallel["seconds"]>0)
    return {"comparable":comparable,
            "speedup":round(serial["seconds"]/parallel["seconds"],3) if comparable else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=tuple(SUITES), default="full")
    parser.add_argument("--workers", type=int, choices=(1, 2), default=2)
    parser.add_argument("--json", action="store_true", help="Emit counts and timings without raw test logs")
    parser.add_argument("--benchmark", action="store_true", help="Compare identical suite at 1 and 2 workers")
    args = parser.parse_args()
    if args.benchmark:
        serial_results, serial = measured_run(SUITES[args.suite],1)
        parallel_results, parallel = measured_run(SUITES[args.suite],2)
        comparison = compare_runs(serial,parallel)
        print(json.dumps({"suite":args.suite,"serial":serial,"parallel":parallel,
                          **comparison},sort_keys=True))
        return int(not comparison["comparable"])
    results, report = measured_run(SUITES[args.suite],args.workers)
    if args.json:
        print(json.dumps({"suite":args.suite,**report},sort_keys=True))
    else:
        for result in results:
            print(f"== {result.name} | {result.seconds:.3f}s | exit {result.code} ==")
            print(result.output)
        print(f"{args.suite}: {report['passed_modules']}/{len(results)} modules passed "
              f"with {args.workers} workers in {report['seconds']:.3f}s")
    return int(any(result.code != 0 for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
