"""Run on the existing credential host. Never print or export credential values."""
import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

REPO = "dmktkbh95-sketch/ai-bus-cloud"
OWNER = "dmktkbh95-sketch"
PROVIDERS = {"gemini": "GEMINI", "claude": "ANTHROPIC",
             "groq": "GROQ", "openrouter": "OPENROUTER", "openai": "OPENAI"}

def gh(*args, payload=None):
    # Never print command output on failure: the CLI may include sensitive data.
    p = subprocess.run(["gh", *args], input=payload, text=True, capture_output=True,
                       timeout=60, env={**os.environ, "GH_PROMPT_DISABLED": "1"})
    if p.returncode:
        raise RuntimeError("github_command_failed")
    return p.stdout

def load_key(provider, prefix):
    value = os.environ.get(prefix + "_API_KEY", "").strip()
    if value:
        return value
    path = Path.home() / ".aibus-ventura" / (provider + ".secret")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_size > 4096:
                return ""
            raw = f.read(4097)
            if len(raw) > 4096:
                return ""
            return raw.decode("utf-8").strip()
    except (OSError, UnicodeError):
        return ""

def names(kind):
    return {x["name"] for x in json.loads(gh(kind, "list", "--repo", REPO, "--json", "name"))}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply", action="store_true", help="Set only missing GitHub secrets and variables")
    a = p.parse_args()
    if json.loads(gh("api", "user"))["login"] != OWNER:
        raise RuntimeError("wrong_github_account")
    repo = json.loads(gh("repo", "view", REPO, "--json", "nameWithOwner,isPrivate,viewerPermission"))
    if repo["nameWithOwner"] != REPO or not repo["isPrivate"] or repo["viewerPermission"] != "ADMIN":
        raise RuntimeError("repository_identity_or_permission_mismatch")
    secrets, variables = names("secret"), names("variable")
    result = {}
    for provider, prefix in PROVIDERS.items():
        secret, variable = prefix + "_API_KEY", prefix + "_MODEL"
        entry = {"secret": "already_present" if secret in secrets else "missing",
                 "model": "already_present" if variable in variables else "missing"}
        if secret not in secrets:
            key = load_key(provider, prefix)
            if key and len(key) <= 4096 and not any(c.isspace() for c in key):
                entry["secret"] = "local_key_found"
                if a.apply:
                    try:
                        gh("secret", "set", secret, "--repo", REPO, payload=key)
                        entry["secret"] = "registered"
                    except Exception:
                        entry["secret"] = "registration_failed"
            del key
        if variable not in variables:
            model = os.environ.get(variable, "").strip()
            if model:
                entry["model"] = "local_model_found"
                if a.apply:
                    try:
                        gh("variable", "set", variable, "--repo", REPO, payload=model)
                        entry["model"] = "registered"
                    except Exception:
                        entry["model"] = "registration_failed"
        result[provider] = entry
    if a.apply:
        after_s, after_v = names("secret"), names("variable")
        for provider, prefix in PROVIDERS.items():
            result[provider]["secret_verified_present"] = prefix + "_API_KEY" in after_s
            result[provider]["model_verified_present"] = prefix + "_MODEL" in after_v
    print(json.dumps({"mode": "apply" if a.apply else "check", "repository": REPO,
                      "providers": result, "live_calls": 0}, indent=2))
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print(json.dumps({"ok": False, "error": "preflight_or_github_command_failed"}))
        sys.exit(1)
