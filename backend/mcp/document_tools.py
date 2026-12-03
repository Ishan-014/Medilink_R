"""MCP server "documents": search a person's own uploaded files.

"owner" is filled in by the gateway from the signed-in person. A model never
sees it and cannot set it.
"""

from typing import Any, Dict, List

from mcp.server.fastmcp import FastMCP

from backend.mcp.patient_tools import READ
from backend.services import document_service

mcp = FastMCP("MediLink Documents", instructions="Quotes from uploaded files, with page numbers.", log_level="WARNING")


@mcp.tool(annotations=READ)
def search_documents(query: str, owner: str, limit: int = 4) -> List[Dict[str, Any]]:
    """Find passages in the person's uploaded files. Each has the file name and page."""
    return document_service.search(owner, query, limit)


@mcp.tool(annotations=READ)
def list_documents(owner: str) -> List[Dict[str, Any]]:
    """The person's uploaded files."""
    return document_service.listing(owner)


@mcp.tool(annotations=READ)
def get_document_opening(owner: str) -> List[Dict[str, Any]]:
    """The start of each page of the newest uploaded file, for a summary."""
    return document_service.opening(owner)
