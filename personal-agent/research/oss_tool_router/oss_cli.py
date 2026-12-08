"""Explicit host-only CLI checks. Fixed commands, synthetic inputs, no shell.
Version checks are discovery, not proof of inference or integration.
Run with reviewed executables on an isolated host; no automatic installation.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

VERSION = {
    "Chromium":("chromium","--version"),
    "whisper.cpp":("whisper-cli","--help"),
    "Piper":("piper","--help"),
    "Tesseract":("tesseract","--version"),
    "Aider":("aider","--version"),
    "Cargo":("cargo","--version"),
    "Semgrep":("semgrep","--version"),
    "Docker":("docker","--version"),
    "Podman":("podman","--version"),
    "Prometheus":("prometheus","--version"),
    "Grafana":("grafana","--version"),
    "Trivy":("trivy","--version"),
    "OSV-Scanner":("osv-scanner","--version"),
}
FUNCTIONAL = {
    "Pandoc":("pandoc",("-f","markdown","-t","plain"),b"# HARU\n",b"HARU"),
    "FFmpeg":("ffmpeg",("-nostdin","-hide_banner","-loglevel","error","-f","lavfi",
              "-i","anullsrc=r=16000:cl=mono","-t","0.05","-f","null","-"),None,None),
    "Ruff":("ruff",("check","--isolated","-"),b"x = 1\n",None),
    "ShellCheck":("shellcheck",("-s","sh","-"),b"#!/bin/sh\nprintf '%s\\n' HARU\n",None),
    "Git":("git",("hash-object","--stdin"),b"HARU",None),
}
CLI_NAMES = frozenset(VERSION) | frozenset(FUNCTIONAL) | {"Rust"}

def check(name, timeout=20):
    if name not in CLI_NAMES:
        return {"status":"unsupported_cli"}
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise ValueError("invalid_timeout")
    functional = name in FUNCTIONAL or name == "Rust"
    if name == "Rust":
        cmd = "rustc"
    elif functional:
        cmd = FUNCTIONAL[name][0]
    else:
        cmd = VERSION[name][0]
    exe = shutil.which(cmd)
    if not exe:
        return {"status":"dependency_unavailable"}
    try:
        with tempfile.TemporaryDirectory(prefix="haru-cli-") as tmp:
            env = {k:os.environ[k] for k in ("PATH","SYSTEMROOT","WINDIR","LANG") if k in os.environ}
            env.update({"HOME":tmp,"USERPROFILE":tmp,"TMPDIR":tmp,
                        "XDG_CONFIG_HOME":tmp,"XDG_CACHE_HOME":tmp,
                        "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":os.devnull,
                        "SEMGREP_SEND_METRICS":"off","DO_NOT_TRACK":"1"})
            if name == "Rust":
                source = Path(tmp)/"fixture.rs"
                source.write_text('fn main() { println!("HARU"); }',encoding="utf-8")
                out = Path(tmp)/"fixture"
                r = subprocess.run([exe,str(source),"-o",str(out)],cwd=tmp,env=env,
                        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,timeout=timeout,check=False)
                if r.returncode:
                    return {"status":"functional_failed"}
                r = subprocess.run([str(out)],cwd=tmp,env=env,stdin=subprocess.DEVNULL,
                        capture_output=True,timeout=timeout,check=False)
                return {"status":"functional_passed" if r.returncode==0 and
                        r.stdout.strip()==b"HARU" else "functional_failed"}
            if functional:
                _, args, data, expected = FUNCTIONAL[name]
            else:
                args, data, expected = VERSION[name][1:],None,None
            # Do not retain potentially identifying version output.
            with tempfile.TemporaryFile() as stdout:
                kwargs = {"input":data} if data is not None else {"stdin":subprocess.DEVNULL}
                r = subprocess.run([exe,*args],cwd=tmp,env=env,stdout=stdout,
                    stderr=subprocess.DEVNULL,timeout=timeout,check=False,**kwargs)
                stdout.seek(0)
                output = stdout.read(65537)
            ok = r.returncode==0 and len(output)<=65536 and (expected is None or expected in output)
            if name == "Git":
                import hashlib
                ok = ok and output.strip() == hashlib.sha1(b"blob 4\\0HARU".replace(b"\\0",b"\0")).hexdigest().encode()
            return {"status":("functional_passed" if ok else "functional_failed") if functional
                    else ("cli_detected" if ok else "cli_check_failed")}
    except subprocess.TimeoutExpired:
        return {"status":"timeout"}
    except OSError:
        return {"status":"launch_error"}
