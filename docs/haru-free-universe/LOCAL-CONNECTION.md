# Local connection verification

From the reviewed checkout, run:
```sh
python -B docs/haru-free-universe/mcp_local_client.py
```

The fixed local subprocess initializes the catalog MCP server, enumerates and invokes its three read-only tools, and checks the exact output. It does not connect to any discovered external provider, install packages, or authorize work. No credentials are inherited by the subprocess. The local test is not a production host connection, full MCP conformance, or evidence of 5,200 integrations.

The existing host-specific OSS router (personal-agent/research/oss_tool_router/oss_unified.py) remains authoritative for its 100-component pilot. Do not launch every competing runtime at once. A host operator must review upstream/version/license, egress isolation, account entitlement and the existing quota/approval contract before running external or host-specific integrations. Keep all discovered resources inactive until verified individually.
