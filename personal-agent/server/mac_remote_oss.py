"""Opt-in local Hammerspoon focus adapter; there is no remote listener.

The local trusted host must verify the installed bundle, bind the owner/device,
supply an administrator-configured allowed application set and consume an
exact, fresh, one-time approval in durable state. A model or LIVE BUS event
cannot act as this host. No generic Lua or shell execution API is exposed.
"""
from pathlib import Path
import hashlib
import json
import os
import platform
import plistlib
import re
import subprocess

OWNER=re.compile(r"token_[0-9a-f]{16}\Z")
IDENT=re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z")
BUNDLE=re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+){1,15}\Z")
CLI_SUFFIX=("Hammerspoon.app","Contents","Frameworks","hs","hs")
VERSION="1.1.1"
TEAM_ID="VQCYSNZB89"
RELEASE_SHA256="11bb1c90faf5427f37c7bd4fe7eab9774ae43e1d5cb020c5b3088dac32849efa"

def capability_inventory():
    return {"active":False,"engine":"Hammerspoon","version":VERSION,
            "app_focus":"adapter_requires_local_setup","screen_stream":"not_implemented",
            "keyboard":"not_implemented","mouse":"not_implemented","file_write":"not_implemented",
            "terminal":"not_implemented","system_settings":"not_implemented"}

def _matches(pattern,value):
    return type(value) is str and pattern.fullmatch(value) is not None

def prepare_focus(owner,device,request,bundle_id,allowed_bundles):
    if (not _matches(OWNER,owner) or not _matches(IDENT,device)
        or not _matches(IDENT,request) or not _matches(BUNDLE,bundle_id)
        or len(bundle_id)>160 or type(allowed_bundles) is not frozenset
        or bundle_id not in allowed_bundles):
        raise ValueError("invalid_or_unlisted_app_target")
    payload={"v":1,"owner":owner,"device":device,"request_id":request,
             "action":"app_focus","bundle_id":bundle_id}
    digest=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return {**payload,"digest":digest}

def verify_hammerspoon_bundle(app):
    """Return a local CLI path only after static verification; never launch it."""
    try:
        app=Path(app)
        if (platform.system()!="Darwin" or platform.machine()!="x86_64"
            or not app.is_absolute() or app.name!="Hammerspoon.app"
            or app.resolve(strict=True)!=app):
            return None
        cli=app/"Contents/Frameworks/hs/hs"
        main=app/"Contents/MacOS/Hammerspoon"
        if cli.resolve(strict=True)!=cli or not cli.is_file() or not os.access(cli,os.X_OK):
            return None
        with (app/"Contents/Info.plist").open("rb") as file:
            info=plistlib.load(file)
        if info.get("CFBundleIdentifier")!="org.hammerspoon.Hammerspoon" or info.get("CFBundleShortVersionString")!=VERSION:
            return None
        def check(argv):
            return subprocess.run(argv,capture_output=True,text=True,timeout=15,shell=False,check=True)
        check(["/usr/bin/codesign","--verify","--deep","--strict",str(app)])
        sig=check(["/usr/bin/codesign","-dv","--verbose=2",str(app)])
        if "TeamIdentifier="+TEAM_ID not in sig.stderr.splitlines():
            return None
        if "x86_64" not in check(["/usr/bin/file",str(main)]).stdout:
            return None
        if "x86_64" not in check(["/usr/bin/file",str(cli)]).stdout:
            return None
        check(["/usr/sbin/spctl","--assess","--type","execute",str(app)])
        return cli
    except (OSError,ValueError,TypeError,subprocess.SubprocessError,plistlib.InvalidFileException):
        return None

def execute_focus(plan,*,local_owner,local_device,allowed_bundles,verified_cli,
                  consume,stop_requested,runner=subprocess.run):
    """Local adapter only. Host must atomically consume exact approval before use."""
    no=lambda state:{"state":state,"external_effect_verified":False}
    try:
        if type(plan) is not dict:return no("invalid_plan")
        expected=prepare_focus(plan.get("owner"),plan.get("device"),plan.get("request_id"),
                               plan.get("bundle_id"),allowed_bundles)
        if plan!=expected:return no("invalid_plan")
        if (local_owner,local_device)!=(plan["owner"],plan["device"]):
            return no("wrong_device_or_owner")
        if stop_requested() is not False:return no("stopped")
        cli=verified_cli()
        if not isinstance(cli,Path) or not cli.is_absolute() or cli.parts[-5:]!=CLI_SUFFIX:
            return no("backend_unavailable")
        # This callback must bind approval to owner, device, request, digest,
        # current policy revision and expiry, atomically consuming once.
        if consume(local_owner,local_device,plan["request_id"],plan["digest"]) is not True:
            return no("approval_required")
        if stop_requested() is not False:return no("stopped")
    except (ValueError,TypeError,KeyError):
        return no("invalid_plan")
    except Exception:
        return no("host_verification_failed")
    def run(expression):
        result=runner([str(cli),"-c",expression],capture_output=True,text=True,shell=False,timeout=5,
                      env={"HOME":str(Path.home()),"PATH":"/usr/bin:/bin"})
        return result.returncode==0 and result.stdout.strip()=="true"
    try:
        if not run("return hs.accessibilityState(false)"):
            return no("accessibility_required")
        if stop_requested() is not False:return no("stopped")
        # The target is an exact local allowlisted, strictly validated bundle ID.
        # Quotes, control characters, whitespace and Lua metacharacters cannot occur.
        result=run('return hs.application.launchOrFocusByBundleID("'+plan["bundle_id"]+'")')
        return no("provider_reported_success" if result else "outcome_unknown")
    except Exception:
        # A timed-out GUI command may already have happened. Never retry or expose output.
        return no("outcome_unknown")
