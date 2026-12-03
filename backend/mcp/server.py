"""Run one MCP server over stdio. Any MCP client can use it.

    python -m backend.mcp.server              # ehr
    python -m backend.mcp.server safety
"""

import importlib
import sys

SERVERS = {
    "ehr": "backend.mcp.patient_tools",
    "safety": "backend.mcp.safety_tools",
    "scheduling": "backend.mcp.scheduling_tools",
    "vitals": "backend.mcp.vitals_tools",
    "documents": "backend.mcp.document_tools",
    "billing": "backend.mcp.billing_tools",
    "reports": "backend.mcp.report_tools",
}

if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "ehr"
    if name not in SERVERS:
        raise SystemExit(f"Unknown server {name!r}. Choose one of: {', '.join(SERVERS)}")
    importlib.import_module(SERVERS[name]).mcp.run(transport="stdio")
