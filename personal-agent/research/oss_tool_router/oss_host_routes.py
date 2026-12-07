"""Remaining host-specific integration routes.

MCP entries are gateway contracts, NOT claims that upstream projects ship
an MCP server. A separately implemented, reviewed gateway is required.
No model-controlled executable, URL, tool name, credential or arguments.
This probe initializes a host-configured MCP endpoint and lists tool schemas;
it does not invoke tools or read user data. Use an isolated host.
"""
import asyncio
from oss_local_services import probe, request, infer_fixture, ServiceError
from pathlib import Path
import shutil

GATEWAYS = frozenset({"OpenClaw","Hermes Agent","OpenHands","Letta",
                     "Google Workspace MCP","Mem0","PaddleOCR","PyAutoGUI"})
HOST_NAMES = GATEWAYS | {"Qwen","Apache Tika","SearXNG"}

async def mcp_discover(name, port, expected_tools, *, egress_blocked=False):
    if name not in GATEWAYS or egress_blocked is not True:
        raise ValueError("unapproved_gateway")
    if type(port) is not int or not 1<=port<=65535:
        raise ValueError("invalid_port")
    if not isinstance(expected_tools,(tuple,list)) or not expected_tools or len(expected_tools)>32:
        raise ValueError("expected_tools_required")
    if any(type(x) is not str or not x or len(x)>128 for x in expected_tools):
        raise ValueError("invalid_expected_tools")
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    # Host supplies exact loopback port and reviewed gateway. Redirects disabled.
    async with httpx.AsyncClient(timeout=10,follow_redirects=False,trust_env=False) as client:
        async with streamable_http_client(f"http://127.0.0.1:{port}/mcp",
                                          http_client=client) as (read,write,_):
            async with ClientSession(read,write) as session:
                await session.initialize()
                response = await session.list_tools()
                names = {t.name for t in response.tools}
                return {"status":"gateway_schema_match" if set(expected_tools)<=names
                        else "gateway_schema_mismatch",
                        "expected_count":len(set(expected_tools)),
                        "production_enabled":False}

async def gateway_check(name,port,expected_tools,*,egress_blocked=False):
    return await asyncio.wait_for(mcp_discover(name,port,expected_tools,
                                  egress_blocked=egress_blocked),timeout=20)

def local_check(name,port,model=None,*,egress_blocked=False,call=request):
    if egress_blocked is not True:
        raise ValueError("host_confirmation_required")
    if type(port) is not int or not 1<=port<=65535:
        raise ValueError("invalid_port")
    if name=="Qwen":
        if type(model) is not str or "qwen" not in model.lower():
            raise ValueError("explicit_qwen_model_required")
        return {"status":"response_validated",
                "result":infer_fixture("Ollama",port,model,call)}
    if name=="SearXNG":
        # Fixed health/config surface, not search queries or upstream traffic.
        data=call(port,"/config")
        if type(data.get("engines")) is not list:
            raise ServiceError("invalid_config")
        return {"status":"service_config_read","engine_count":len(data["engines"])}
    if name=="Apache Tika":
        # Tika version endpoint is plain text, not JSON. Do not use JSON request().
        import http.client
        conn=http.client.HTTPConnection("127.0.0.1",port,timeout=10)
        try:
            conn.request("GET","/version",headers={"Connection":"close"})
            r=conn.getresponse()
            value=r.read(4097)
            if r.status!=200 or len(value)>4096 or b"tika" not in value.lower():
                raise ServiceError("invalid_tika_version")
            return {"status":"service_version_read"}
        finally:
            conn.close()
    raise ValueError("unsupported_local_route")
