"""Opt-in, isolated OSS development checks. Never substitutes for full CI."""
import argparse
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from factory_acceleration import capacity

ROOT = Path(__file__).resolve().parents[1]
DISTS = ("pytest", "pytest-xdist", "pytest-split", "pytest-testmon", "ruff",
         "hypothesis", "opentelemetry-sdk", "zizmor")
# Deliberately start with one known isolated unittest module. Broaden only
# after independent collection/coverage parity checks.
TEST = "personal-agent/tests/test_durable_task_queue.py"
PLUGINS = {"xdist": "pytest-xdist", "split": "pytest-split", "testmon": "pytest-testmon"}

def plugin(name):
    entries = [e.value for e in metadata.distribution(PLUGINS[name]).entry_points
               if e.group == "pytest11"]
    if not entries:
        raise RuntimeError("required pytest plugin entry point missing")
    return [x for value in entries for x in ("-p", value)]

def environment():
    # Do not forward provider credentials or external tracing configuration.
    return {**{k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "TMP", "TEMP",
                "LANG", "LC_ALL", "SYSTEMROOT") if k in os.environ},
            "HARU_ALLOW_EXTERNAL": "0", "HARU_ALLOW_PAID": "0",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "OTEL_SDK_DISABLED": "false"}

def run(name, argv):
    started = time.monotonic()
    code = subprocess.run(argv, cwd=ROOT, env=environment(), timeout=180, check=False).returncode
    return {"stage": name, "exit_code": code, "seconds": round(time.monotonic() - started, 3)}

def run_ruff(bins):
    return run("ruff", [str(bins / "ruff"), "check", "--select",
                        "E9,F63,F7,F82", "haru-tools", "personal-agent/server"])


def run_preflight(bins):
    """Fail early on syntax/lint errors, then run the fast serial queue check."""
    rows = [run_ruff(bins)]
    if rows[0]["exit_code"] == 0:
        rows.append(run("serial", [sys.executable, "-m", "pytest", TEST]))
    return rows


def run_queue_coverage():
    with tempfile.TemporaryDirectory(prefix="haru-factory-coverage-") as directory:
        data = str(Path(directory) / ".coverage")
        result = run("coverage-serial", [
            sys.executable, "-m", "coverage", "run", "--branch", "--source",
            "personal-agent/server", "--data-file", data, "-m", "pytest", TEST,
        ])
        if result["exit_code"] == 0:
            report = run("coverage-report", [
                sys.executable, "-m", "coverage", "report", "--data-file", data,
                "--include", "*/durable_task_queue.py,*/durable_worker_adapter.py",
            ])
            result = {**result, "exit_code": report["exit_code"],
                      "seconds": round(result.get("seconds", 0) + report.get("seconds", 0), 3)}
        return result


def emit(rows):
    # Local-only spans. No automatic instrumentation, no external exporter.
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    tracer = provider.get_tracer("haru.factory")
    for row in rows:
        with tracer.start_as_current_span("factory.result") as span:
            span.set_attribute("factory.stage", row["stage"])
            span.set_attribute("factory.duration_seconds", row["seconds"])
            span.set_attribute("factory.exit_code", row["exit_code"])
    provider.shutdown()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("doctor", "lint", "ruff", "preflight", "coverage", "serial", "xdist", "split", "testmon"))
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--telemetry", action="store_true")
    args = parser.parse_args()
    if sys.prefix == sys.base_prefix:
        raise SystemExit("Use the isolated reviewed factory tool venv.")
    bins = Path(sys.executable).parent
    if args.mode == "doctor":
        found = {}
        for dist in DISTS:
            try:
                found[dist] = metadata.version(dist)
            except metadata.PackageNotFoundError:
                found[dist] = None
        found["actionlint"] = (bins / "actionlint").is_file()
        print(json.dumps(found, sort_keys=True))
        return int(not all(found.values()))
    rows = []
    if args.mode == "ruff":
        rows.append(run_ruff(bins))
    elif args.mode == "preflight":
        rows.extend(run_preflight(bins))
    elif args.mode == "coverage":
        rows.append(run_queue_coverage())
    elif args.mode == "serial":
        rows.append(run("serial", [sys.executable, "-m", "pytest", TEST]))
    elif args.mode == "lint":
        rows.append(run_ruff(bins))
        for name, argv in (
            ("actionlint", [str(bins/"actionlint")]),
            ("zizmor", [str(bins/"zizmor"), "--offline", ".github/workflows"]),
        ):
            rows.append(run(name, argv))
    else:
        base = [sys.executable, "-m", "pytest", *plugin(args.mode)]
        if args.mode == "xdist":
            n = capacity(args.workers)
            if n < 1:
                raise SystemExit("insufficient host capacity")
            rows.append(run("xdist", base + ["-n", str(n), "--dist", "loadfile", TEST]))
        elif args.mode == "split":
            # Use every shard, never treat one shard as full coverage.
            for group in (1, 2):
                rows.append(run("split-" + str(group), base + ["--splits", "2", "--group", str(group), TEST]))
        else:
            rows.append(run("testmon-author-only", base + ["--testmon", TEST]))
    if args.telemetry:
        emit(rows)
    print(json.dumps({"results": rows, "merge_authorized": False}, sort_keys=True))
    return int(any(r["exit_code"] for r in rows))

if __name__ == "__main__":
    raise SystemExit(main())
