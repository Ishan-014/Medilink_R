"""MCP server "reports": alerts, reviews, shift handover and results. Read only, doctors only."""

from typing import Any, Dict, List

from mcp.server.fastmcp import FastMCP

from backend.mcp.patient_tools import READ
from backend.services import report_service, vitals_service

mcp = FastMCP("MediLink Reports", instructions="Alerts, reviews, handover and results.", log_level="WARNING")


@mcp.tool(annotations=READ)
def get_open_alerts() -> List[Dict[str, Any]]:
    """Ward alerts that are not resolved, worst first. Use this for who is getting worse now."""
    return vitals_service.alerts()


@mcp.tool(annotations=READ)
def get_ward_names() -> List[Dict[str, Any]]:
    """The names of the monitored patients."""
    return vitals_service.names()


@mcp.tool(annotations=READ)
def list_recent_reviews() -> List[Dict[str, Any]]:
    """The latest care team reviews with their summaries."""
    return report_service.recent_reviews()


@mcp.tool(annotations=READ)
def get_handover(hours: int = 12) -> Dict[str, Any]:
    """What the next shift must know, most urgent patient first."""
    return report_service.handover(max(1, min(hours, 72)))


@mcp.tool(annotations=READ)
def get_results() -> Dict[str, Any]:
    """How many reviews, findings, calls and proposals there were."""
    return report_service.numbers()
