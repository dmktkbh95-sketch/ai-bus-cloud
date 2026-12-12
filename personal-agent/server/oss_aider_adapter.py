"""Aider adapter for the existing BudgetedModelPatch scheduler generate port.
The trusted host launcher must enforce local Ollama-only egress, a disposable
workspace, no credentials, no host writes and a pinned Aider installation.
No shell invocation or direct subprocess fallback is provided here.
"""
import ast
import re
from pathlib import PurePosixPath
from budgeted_model_patch import ModelOutput, ModelRoute

MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}")
MAX_FILE = 100000


def make_aider_request(route, task, source):
    if (not isinstance(route, ModelRoute) or route.provider != "ollama"
            or type(route.max_cost_krw) is not int or route.max_cost_krw != 0
            or not MODEL.fullmatch(route.model)):
        raise ValueError("local_zero_cost_route_required")
    if not source or set(source) != set(task.get("paths", ())) or len(source) > 8:
        raise ValueError("source_scope_mismatch")
    for name, content in source.items():
        if (not isinstance(name, str) or name.startswith(("/", "-")) or "\\" in name
                or ":" in name or any(p in ("", ".", "..") or p.casefold() in
                (".git", ".github", "control_plane", "secrets") for p in name.split("/"))
                or not name.endswith(".py")):
            raise ValueError("unsafe_source_path")
        if content is not None and (not isinstance(content, str) or len(content.encode()) > MAX_FILE):
            raise ValueError("invalid_source")
    instruction = task.get("text") or task.get("title")
    if not isinstance(instruction, str) or not instruction.strip() or len(instruction) > 8000:
        raise ValueError("invalid_task_instruction")
    argv = ["aider", "--model", "ollama_chat/" + route.model,
            "--no-git", "--no-auto-commits", "--no-dirty-commits",
            "--no-analytics", "--no-check-update", "--no-auto-lint", "--no-auto-test",
            "--config", "/dev/null", "--env-file", "/dev/null",
            "--message", instruction, "--", *sorted(source)]
    return {"argv": argv, "files": dict(source), "timeout": 180,
            "environment": {"OLLAMA_API_BASE": "http://127.0.0.1:11434"},
            "networkPolicy": "loopback_ollama_only", "credentialsAllowed": False}


class AiderGenerate:
    """Inject as scheduler.generate only after host sandbox verification.
    reserve_free remains the existing scheduler's responsibility.
    """
    def __init__(self, sandbox_launcher):
        self._launch = sandbox_launcher

    def __call__(self, call_id, route, task, source):
        request = make_aider_request(route, task, source)
        # Host returns actual execution output, not a model-declared receipt.
        receipt = self._launch(call_id, request)
        if (not isinstance(receipt, dict) or receipt.get("exit_code") != 0
                or receipt.get("sandbox_verified") is not True
                or receipt.get("call_id") != call_id):
            raise RuntimeError("aider_execution_unverified")
        files = receipt.get("files")
        if not isinstance(files, dict) or set(files) != set(source):
            raise ValueError("aider_output_scope_mismatch")
        for name, content in files.items():
            if not isinstance(content, str) or len(content.encode()) > MAX_FILE:
                raise ValueError("invalid_aider_output")
            ast.parse(content, filename=name)
        response_id = receipt.get("response_id")
        if not isinstance(response_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", response_id):
            raise ValueError("invalid_execution_receipt")
        return ModelOutput(files, route.provider, route.model, response_id)
