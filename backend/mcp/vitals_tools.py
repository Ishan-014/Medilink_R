"""MCP server "vitals": bedside readings and the NEWS2 early warning score. Read only."""

from typing import Any, Dict, List

from mcp.server.fastmcp import FastMCP

from backend.mcp.patient_tools import READ
from backend.services import vitals_service

mcp = FastMCP("MediLink Vital Signs", instructions="Bedside readings with NEWS2 scores.", log_level="WARNING")


@mcp.tool(annotations=READ)
def get_vitals_trend(patient_id: str, limit: int = 8) -> List[Dict[str, Any]]:
    """A patient's readings, newest first, each with its NEWS2 score and level."""
    return vitals_service.trend(patient_id, limit)


@mcp.tool(annotations=READ)
def get_ward_overview() -> List[Dict[str, Any]]:
    """The latest reading of every monitored patient, worst first."""
    return vitals_service.ward()
