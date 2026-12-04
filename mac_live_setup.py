"""One-time Mac live telemetry setup. Existing bridge and GitHub auth required.
Does not read or export credentials, change API policy, or restart the bridge.
Usage: python3 mac_live_setup.py --install (beside mac_live_publisher.py).
"""
import argparse
import fcntl
import hashlib
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import mac_live_publisher as pub

KNOWN={"e2d26da05953a24977c08423cb7b846729d40091218d9eb0a12c51d6e80f9686","1cb95d04e40a9d79b71fcb4c75a006b870295d4c794d99d6d16466a9b5ba47dd"}
ANCHOR=b"                result=safe_execute(job);atomic_json(path,result)\n"
HOOK=b"""                # AI-BUS live telemetry: local event only; failure must not stop work.
                try:
                    live_dir=ROOT/'live-starts'
                    if live_dir.is_dir() and not live_dir.is_symlink() and ID_RE.fullmatch(job['id']):
                        atomic_json(live_dir/(job['id']+'.json'),{'job_id':job['id'],'kind':job.get('kind'),'team_id':job.get('team_id',DEFAULT_TEAMS.get(job.get('kind'))),'started_at_utc':now()})
                except (OSError,ValueError,TypeError,RuntimeError):
                    pass
"""
def sha(data):return hashlib.sha256(data).hexdigest()
def patch_bridge(data,allowed=KNOWN):
    if sha(data) not in allowed:raise ValueError("unrecognized bridge hash")
    if data.count(ANCHOR)!=1:raise ValueError("unexpected compute anchor")
    out=data.replace(ANCHOR,HOOK+ANCHOR,1);compile(out,"bridge.py","exec");return out
def atomic(path,data,mode=0o600):
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,mode);os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)
def install():
    if platform.system()!="Darwin":raise ValueError("macOS only")
    root=pub.ROOT;bridge=root/"bridge.py";backup=root/"bridge.before-live-hook.py";gh=shutil.which("gh")
    if not gh or not bridge.is_file() or bridge.is_symlink():raise ValueError("existing bridge and gh CLI required")
    account=pub.gh(gh,["user"])
    repo=pub.gh(gh,["repos/"+pub.REPO])
    if account.get("login") not in {"dmktkbh95-sketch","dmktkbh-stack"} or repo.get("private") is not True or repo.get("permissions",{}).get("push") is not True:
        raise ValueError("personal GitHub account and private repo write permission required")
    pub.gh(gh,[pub.PATH+"?ref="+pub.BRANCH])
    if (root/"release-trial.json").exists():raise ValueError("release trial active")
    starts=root/"live-starts"
    if starts.is_symlink():raise ValueError("unsafe local path")
    starts.mkdir(mode=0o700,exist_ok=True)
    with (root/"supervisor.lock").open("a") as sup,(root/"poll.lock").open("a") as poll:
        for lock in (sup,poll):fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        before=bridge.read_bytes()
        if backup.exists():
            if backup.is_symlink() or before!=patch_bridge(backup.read_bytes()):raise ValueError("existing backup mismatch")
        else:
            after=patch_bridge(before)
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                candidate=Path(tmp)/"bridge.py";candidate.write_bytes(after)
                subprocess.run([sys.executable,str(candidate),"selftest"],check=True,timeout=90,stdout=subprocess.DEVNULL)
            atomic(backup,before)
            atomic(bridge,after)
            if bridge.read_bytes()!=after:atomic(bridge,before);raise ValueError("bridge readback failed")
    dest=root/"mac_live_publisher.py"
    atomic(dest,Path(pub.__file__).read_bytes())
    # A single real read/optional update, then start the independent watcher.
    subprocess.run([sys.executable,str(dest),"--gh",gh],check=True,timeout=60)
    label="local.aibus.live-publisher"
    plists=Path.home()/"Library"/"LaunchAgents";plists.mkdir(parents=True,exist_ok=True)
    plist=plists/(label+".plist")
    if plist.exists():raise ValueError("publisher already installed; inspect existing LaunchAgent")
    config={"Label":label,"ProgramArguments":[sys.executable,str(dest),"--watch","--gh",gh],
            "RunAtLoad":True,"KeepAlive":True,"ThrottleInterval":60,"WorkingDirectory":str(root),
            "StandardOutPath":str(root/"live-publisher.log"),"StandardErrorPath":str(root/"live-publisher.err")}
    atomic(plist,plistlib.dumps(config))
    subprocess.run(["launchctl","bootstrap","gui/"+str(os.getuid()),str(plist)],check=True,timeout=20)
    print("Publisher installed. Bridge start hook applies on next bridge process invocation. Vercel reader requires separate read-only token.")
def main():
    p=argparse.ArgumentParser();p.add_argument("--install",action="store_true");a=p.parse_args()
    if not a.install:p.error("Explicit --install required")
    try:install()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
        print("Setup incomplete: verify worker idle, known bridge version, existing personal gh login and LaunchAgent. No keys printed.",file=sys.stderr);return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
