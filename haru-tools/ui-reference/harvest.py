"""HARU UI review collector: data only, never run or install third-party code."""
import argparse, hashlib, json, os, pathlib, re, subprocess, tempfile, zipfile
from urllib.parse import quote

HERE = pathlib.Path(__file__).resolve().parent
APPROVED = frozenset({"assistant-ui/assistant-ui", "huggingface/chat-ui", "home-assistant/frontend",
                      "louislam/uptime-kuma", "lissy93/dashy", "cosscom/ui"})
SPDX = {"MIT", "Apache-2.0"}
CONTROL = {"GIT_CONFIG_GLOBAL":"/dev/null","GIT_CONFIG_NOSYSTEM":"1","GIT_TERMINAL_PROMPT":"0"}
SECRET = re.compile(rb"-----BEGIN [A-Z ]+PRIVATE KEY-----|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}")
LICENSE_FILE = re.compile(r"^(LICENSE|NOTICE|COPYING)(?:[._-].*)?$",re.I)
def digest(b): return hashlib.sha256(b).hexdigest()
def git(d,*args):
    env={k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(CONTROL)
    return subprocess.check_output(['git','-C',str(d),*args],env=env,timeout=55,stderr=subprocess.DEVNULL)
def safe_path(p):
    if not isinstance(p,str) or not re.fullmatch(r"[a-zA-Z0-9/_.()-]{1,240}",p): return False
    x=pathlib.PurePosixPath(p)
    return not x.is_absolute() and all(v not in {"..","."} and not v.startswith(".") for v in p.split("/")) and x.suffix in {".ts",".tsx",".vue",".svelte"}
def check_config(config):
    if not isinstance(config,list) or len(config)!=6 or {x.get("repo") for x in config}!=APPROVED:
        raise ValueError("invalid source allowlist")
    for x in config:
        if x.get("license") not in SPDX or not re.fullmatch(r"[0-9a-f]{40}",x.get("basis","")):
            raise ValueError("invalid approved baseline")
        names=x.get("licenses",{})
        if not names or not all(isinstance(p,str) and "/" not in p and LICENSE_FILE.fullmatch(p) and re.fullmatch(r"[0-9a-f]{64}",h) for p,h in names.items()):
            raise ValueError("invalid license fingerprints")
        files=x.get("paths",[])
        if not 1<=len(files)<=15 or len(set(files))!=len(files) or not all(safe_path(p) for p in files):
            raise ValueError("invalid path allowlist")

def build(config, base, output, refresh=False):
    check_config(config)
    records, sources, blobs=[],[],{}
    for e in config:
        name=e["repo"].split("/")[-1]; d=base/name
        try:
            if refresh:
                d.mkdir(exist_ok=False)
                git(d,"init","--bare","--quiet")
                git(d,"-c","protocol.file.allow=never","fetch","--quiet","--no-tags","--depth=1","https://github.com/"+e["repo"]+".git","HEAD")
                ref="FETCH_HEAD"
            else: ref="HEAD"
            rev=git(d,"rev-parse",ref).decode().strip()
            tree=git(d,"ls-tree","-r","-z",rev).split(b"\0")
            files={}
            for line in tree:
                if not line:continue
                meta,_,p=line.partition(b"\t")
                files[p.decode("utf-8",errors="replace")]=meta.split()[0]
            top_licenses={p for p in files if "/" not in p and LICENSE_FILE.fullmatch(p)}
            if top_licenses != set(e["licenses"]): raise ValueError("license_set_changed")
            licenses={}
            for p,h in e["licenses"].items():
                b=git(d,"show",rev+":"+p)
                if files[p] not in (b"100644",b"100755") or digest(b)!=h:raise ValueError("license_change_requires_review")
                licenses[p]=b
            local=[]
            for p in e["paths"]:
                if files.get(p) not in (b"100644",b"100755"):continue
                parent=pathlib.PurePosixPath(p).parent
                if any(str(x)!="." and any(str(x/y) in files for y in ("LICENSE","LICENSE.md","LICENSE.txt","NOTICE","NOTICE.md","COPYING","COPYING.md")) for x in [parent,*parent.parents]):
                    continue
                n=int(git(d,"cat-file","-s",rev+":"+p))
                if not 0<n<=80000: continue
                b=git(d,"show",rev+":"+p)
                if SECRET.search(b) or b"\0" in b:continue
                out="sources/"+name+"/"+p
                local.append((out,b,dict(repo=e["repo"],license=e["license"],commit=rev,sha256=digest(b),file=out,bytes=n,url="https://github.com/"+e["repo"]+"/blob/"+rev+"/"+quote(p,safe="/"))))
            if not local: raise ValueError("no_reviewable_sources")
            for p,b in licenses.items():blobs["sources/"+name+"/"+p]=b
            for out,b,row in local: blobs[out]=b;records.append(row)
            sources.append(dict(repo=e["repo"],status="collected",commit=rev,files=len(local)))
        except (OSError,subprocess.SubprocessError,ValueError) as ex:
            code=str(ex) if type(ex) is ValueError and str(ex) in {"license_set_changed","license_change_requires_review","no_reviewable_sources"} else "fetch_or_read_failed"
            sources.append(dict(repo=e["repo"],status=code))
    records.sort(key=lambda r:r["file"])
    fingerprint=digest(json.dumps([[r["file"],r["sha256"]] for r in records],separators=(",",":")).encode())
    blobs.update({"source-manifest.jsonl":"".join(json.dumps(x)+"\n" for x in records).encode(),"report.json":json.dumps({"mode":"review_only","source_content_id":fingerprint,"sources":sources},indent=2).encode()})
    output=pathlib.Path(output)
    with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED) as zp:
        for p,b in sorted(blobs.items()):
            zp.writestr(zipfile.ZipInfo(p),b,compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(output) as zp:
        if zp.testzip() is not None or any(digest(zp.read(r["file"]))!=r["sha256"] for r in records):
            raise ValueError("verification_failed")
    return {"repos":sum(r["status"]=="collected" for r in sources),"files":len(records),"source_content_id":fingerprint,"sources":sources}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--local",type=pathlib.Path,help="existing public read-only clone directory")
    p.add_argument("--output",type=pathlib.Path,required=True)
    a=p.parse_args(); conf=json.loads((HERE/"sources.lock.json").read_text())
    if a.local: report=build(conf,a.local,a.output)
    else:
        with tempfile.TemporaryDirectory(prefix="haru-ux-") as d:report=build(conf,pathlib.Path(d),a.output,refresh=True)
    print(json.dumps(report))
    return 0 if report["repos"]==6 else 2
if __name__=="__main__":raise SystemExit(main())
