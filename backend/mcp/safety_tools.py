"""MCP server "safety": medicine checks and overdue tests. Fixed rules, no AI."""

from typing import Any, Dict

from mcp.server.fastmcp import FastMCP

from backend.mcp.patient_tools import READ
from backend.services import safety_service

mcp = FastMCP("MediLink Medicine Safety", instructions="Fixed safety rules. Unknown medicines are never called safe.",
              log_level="WARNING")


@mcp.tool(annotations=READ)
def review_medications(patient_id: str) -> Dict[str, Any]:
    """Check all current medicines against allergies, each other, conditions and lab values."""
    return safety_service.review_medications(patient_id)


@mcp.tool(annotations=READ)
def check_new_drug(patient_id: str, drug: str) -> Dict[str, Any]:
    """Check one medicine before it is started for this patient."""
    return safety_service.check_new_drug(patient_id, drug)


@mcp.tool(annotations=READ)
def check_medication_change(patient_id: str, medications: str) -> Dict[str, Any]:
    """Which problems a full new medicine list would add and solve."""
    return safety_service.check_medication_change(patient_id, medications)


@mcp.tool(annotations=READ)
def find_care_gaps(patient_id: str) -> Dict[str, Any]:
    """Tests that are overdue for this patient's conditions and medicines."""
    return safety_service.find_care_gaps(patient_id)


@mcp.resource("medilink://safety/rules")
def rules() -> Dict[str, Any]:
    """The full rule set, so anyone can inspect what is and is not covered."""
    return {"medicines": {k: sorted(v) for k, v in safety_service.DRUGS.items()},
            "interactions": safety_service.INTERACTIONS, "condition_rules": safety_service.CONDITION_RULES,
            "lab_rules": safety_service.LAB_RULES, "care_rules": safety_service.CARE_RULES}


@mcp.prompt()
def medication_review(patient_id: str) -> str:
    """Ask for a medication review."""
    return f"Review the medicines of patient {patient_id}. Use review_medications first and cite what it returns."
