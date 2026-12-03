"""MCP server "billing": invoices and balances.

There is no payment tool on purpose: an agent can never take money. A person
pays through Razorpay in the browser.
"""

from typing import Any, Dict, List

from mcp.server.fastmcp import FastMCP

from backend.mcp.patient_tools import READ, WRITE
from backend.services import billing_service

mcp = FastMCP("MediLink Billing", instructions="Invoices and balances. Payments are made by people only.", log_level="WARNING")


@mcp.tool(annotations=READ)
def list_invoices(patient_id: str) -> List[Dict[str, Any]]:
    """A patient's invoices, newest first."""
    return billing_service.list_invoices(patient_id)


@mcp.tool(annotations=READ)
def get_balance(patient_id: str) -> Dict[str, Any]:
    """How much a patient still owes."""
    return billing_service.balance(patient_id)


@mcp.tool(annotations=WRITE)
def create_invoice(patient_id: str, description: str, amount_inr: float, created_by: str) -> Dict[str, Any]:
    """Create an unpaid invoice in rupees."""
    return billing_service.create_invoice(patient_id, description, amount_inr, created_by)
