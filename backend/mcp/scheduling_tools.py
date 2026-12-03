"""MCP server "scheduling": doctor appointments."""

from typing import Any, Dict, List, Optional

from mcp.server.fastmcp import FastMCP

from backend.mcp.patient_tools import READ, WRITE
from backend.services import scheduling_service

mcp = FastMCP("MediLink Scheduling", instructions="Free slots and bookings.", log_level="WARNING")


@mcp.tool(annotations=READ)
def find_slots(department: Optional[str] = None, limit: int = 5) -> List[Dict[str, Any]]:
    """Free future appointment slots, soonest first."""
    return scheduling_service.find_slots(department, limit)


@mcp.tool(annotations=READ)
def list_patient_appointments(patient_id: str) -> List[Dict[str, Any]]:
    """A patient's future booked appointments."""
    return scheduling_service.list_patient_appointments(patient_id)


@mcp.tool(annotations=READ)
def get_slot(slot_id: int) -> Optional[Dict[str, Any]]:
    """One appointment slot and whether it is free."""
    return scheduling_service.get_slot(slot_id)


@mcp.tool(annotations=WRITE)
def book_appointment(patient_id: str, slot_id: int, reason: str, booked_by: str) -> Dict[str, Any]:
    """Book a free slot for a patient."""
    return scheduling_service.book_appointment(patient_id, slot_id, reason, booked_by)
