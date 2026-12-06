# APK UI test in isolated Android emulator. No live credentials.
import argparse, json, re, subprocess, time, xml.etree.ElementTree as ET
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument("apk");p.add_argument("--package",default="com.haru.base44.integration");p.add_argument("--out",default="evidence");a=p.parse_args()
out=Path(a.out);out.mkdir(exist_ok=True,parents=True)
checks=[]
def adb(*args, binary=False):
    return subprocess.check_output(["adb",*args],timeout=40,stderr=subprocess.STDOUT,text=not binary)
def nodes():
    for _ in range(4):
        try:
            adb("shell","uiautomator","dump","/sdcard/qa.xml")
            return list(ET.fromstring(adb("shell","cat","/sdcard/qa.xml")).iter("node"))
        except Exception: time.sleep(1)
    raise RuntimeError("UI hierarchy unavailable")
def locate(predicate):
    for _ in range(15):
        for n in nodes():
            if predicate(n.attrib): return n.attrib
        time.sleep(1)
    raise RuntimeError("Expected UI element missing")
def tap(n):
    x,y,X,Y=map(int,re.findall(r"\d+",n["bounds"]))
    adb("shell","input","tap",str((x+X)//2),str((y+Y)//2))
def screen(name):
    (out/(name+".png")).write_bytes(adb("exec-out","screencap","-p",binary=True))
def check(name,fn):
    try: fn();checks.append({"name":name,"status":"pass"})
    except Exception as e: checks.append({"name":name,"status":"fail","error":str(e)[:240]})
def install():
    assert "Success" in adb("install","-r",a.apk)
    adb("shell","pm","clear",a.package)
    adb("shell","svc","wifi","disable")
    adb("shell","svc","data","disable")
    adb("shell","am","start","-W","-n",a.package+"/.MainActivity")
    time.sleep(3);assert adb("shell","pidof",a.package).strip()
def form():
    locate(lambda n:n.get("class","").endswith("EditText") and n.get("password")=="true")
    screen("01-login")
def type_code():
    field=locate(lambda n:n.get("class","").endswith("EditText") and n.get("password")=="true")
    tap(field);adb("shell","input","text","QA_SYNTHETIC_INVALID")
    time.sleep(1)
    screen("02-code-entered")
    adb("shell","input","keyevent","4")
    button=locate(lambda n:any(t in (n.get("text","")+" "+n.get("content-desc","")) for t in ["시작하기","연결","로그인"]) and n.get("clickable")=="true")
    tap(button);time.sleep(4);screen("03-submit-offline")
    locate(lambda n:n.get("class","").endswith("EditText") and n.get("password")=="true")
def relaunch():
    adb("shell","am","force-stop",a.package)
    adb("shell","am","start","-W","-n",a.package+"/.MainActivity")
    locate(lambda n:n.get("class","").endswith("EditText") and n.get("password")=="true")
    screen("04-relaunch")
try:
    check("install and launch exact APK",install)
    if checks[-1]["status"]=="pass":
        check("masked login input renders",form)
        check("tap and type synthetic code; offline submit fails closed",type_code)
        check("relaunch does not bypass login",relaunch)
finally:
    (out/"report.json").write_text(json.dumps({"scope":"Android emulator; network disabled; no live AWS authentication or paid calls","checks":checks},ensure_ascii=False,indent=2))
    subprocess.run(["adb","shell","am","force-stop",a.package],capture_output=True)
print(json.dumps(checks,ensure_ascii=False))
raise SystemExit(any(c["status"]=="fail" for c in checks))
