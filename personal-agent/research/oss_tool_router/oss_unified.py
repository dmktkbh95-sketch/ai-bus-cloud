"""Single host-side entrypoint for the entire HARU OSS catalog.

Coverage means a registered check or gateway contract, not production readiness.
Explicit operator selection only. Never grant these routes to model proposals.
"""
import argparse
import asyncio
import json

from oss_inventory import catalog, FIXTURE
from oss_batch import FIXTURES, run
from oss_cli import CLI_NAMES, VERSION, check
from oss_local_services import SERVICES, probe, infer_fixture
from oss_host_routes import GATEWAYS, HOST_NAMES, gateway_check, local_check
from oss_native_agents import SERVICES as NATIVE_SERVICES, inspect as native_inspect

ROUTER_NAMES = {
    "Playwright":"read_browser_fixture", "eSpeak":"speak_fixture",
    "pypdf":"smoke_pypdf", "openpyxl":"smoke_openpyxl",
    "python-docx":"smoke_docx", "python-pptx":"smoke_pptx",
    "Beautiful Soup":"smoke_beautifulsoup", "Pillow":"smoke_pillow",
    "SQLite":"smoke_sqlite", "NetworkX":"smoke_networkx",
}

def registry():
    rows=[]
    for row in catalog():
        n=row["name"]
        modes=[]
        if n in ROUTER_NAMES: modes.append("router_fixture")
        if n in FIXTURES: modes.append("library_fixture")
        if n in CLI_NAMES: modes.append("cli_discovery" if n in VERSION else "cli_fixture")
        if n in SERVICES: modes.append("local_service")
        if n in NATIVE_SERVICES: modes.append("native_inspection")
        if n in HOST_NAMES: modes.append("gateway_contract" if n in GATEWAYS else "host_service")
        if not modes:
            raise ValueError("missing_route:"+n)
        rows.append(dict(row, modes=modes, verification="not_run", production_enabled=False))
    return rows

def router_fixture(name):
    from engine import Router, Grant
    from oss_smoke import expanded_capabilities
    tool=ROUTER_NAMES[name]
    resource="demo_event" if name in {"Playwright","eSpeak"} else "oss_smoke"
    router=Router(expanded_capabilities())
    grant=Grant("synthetic","synthetic",frozenset({resource}),frozenset({tool}))
    result=router.route(json.dumps({"tool":tool,"arguments":{"resource_id":resource}}),grant)
    if result.get("status")!="ok":
        return {"status":"router_fixture_failed","code":result.get("code")}
    return {"status":"router_response_validated"}

def execute(name,mode,*,port=None,model=None,tools=(),egress_blocked=False):
    row=next((r for r in registry() if r["name"]==name),None)
    if row is None or mode not in row["modes"]:
        raise ValueError("unsupported_route")
    if egress_blocked is not True:
        raise ValueError("host_confirmation_required")
    if mode=="library_fixture": return run(name)
    if mode=="router_fixture": return router_fixture(name)
    if mode in {"cli_fixture","cli_discovery"}: return check(name)
    if mode=="local_service":
        result=infer_fixture(name,port,model) if model else probe(name,port)
        return {"status":"response_validated","result":result}
    if mode=="native_inspection": return native_inspect(name,port,isolated=True)
    if mode=="host_service": return local_check(name,port,model,egress_blocked=True)
    if mode=="gateway_contract":
        return asyncio.run(gateway_check(name,port,tools,egress_blocked=True))
    raise ValueError("unsupported_route")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--catalog",action="store_true")
    p.add_argument("--name")
    p.add_argument("--mode")
    p.add_argument("--port",type=int)
    p.add_argument("--model")
    p.add_argument("--expected-tool",action="append",default=[])
    p.add_argument("--confirm-local-egress-blocked",action="store_true")
    a=p.parse_args()
    if a.catalog:
        if a.name or a.mode: p.error("catalog cannot execute")
        print(json.dumps(registry(),ensure_ascii=False,indent=2))
        return 0
    if not a.name or not a.mode: p.error("name and mode required")
    try:
        result=execute(a.name,a.mode,port=a.port,model=a.model,
            tools=a.expected_tool,egress_blocked=a.confirm_local_egress_blocked)
    except Exception:
        result={"status":"blocked_or_failed"}
    print(json.dumps({"name":a.name,"mode":a.mode,"result":result,"production_enabled":False}))
    return 0 if result.get("status") in {"fixture_passed","functional_passed",
        "router_response_validated","cli_detected","response_validated",
        "service_config_read","service_version_read","gateway_schema_match",
        "native_response_validated","native_schema_validated"} else 1

if __name__=="__main__":
    raise SystemExit(main())
