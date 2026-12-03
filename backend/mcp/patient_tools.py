"""MCP server "ehr": the patient record.

Each tool says whether it only reads (readOnlyHint). The gateway uses this:
tools that change data run only after a person approves.
"""

from typing import Any, Dict, List, Optional

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from backend.services import patient_service as service
from backend.services import safety_service

READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)

mcp = FastMCP("MediLink Patient Records", instructions="Patient records of the hospital.", log_level="WARNING")


@mcp.tool(annotations=READ)
def search_patients(query: str) -> List[Dict[str, Any]]:
    """Search the MediLink patient registry by patient ID, name, phone, email, or condition."""
    return service.search_patients(query)


@mcp.tool(annotations=READ)
def search_directory(query: str) -> List[Dict[str, Any]]:
    """Find patients by ID, name, phone or email. Returns administrative details only."""
    return service.search_directory(query)


@mcp.tool(annotations=READ)
def get_administrative_record(patient_id: str) -> Optional[Dict[str, Any]]:
    """Contact, insurance and appointment details of a patient. No clinical data."""
    return service.administrative_view(service.get_patient(patient_id))


@mcp.tool(annotations=READ)
def get_patient(patient_id: str) -> Optional[Dict[str, Any]]:
    """Retrieve the complete available patient record for a known patient ID."""
    return service.get_patient(patient_id)


@mcp.tool(annotations=READ)
def get_patient_conditions(patient_id: str) -> Optional[Dict[str, Any]]:
    """Return the patient's ID, name, and recorded conditions."""
    return service.get_patient_conditions(patient_id)


@mcp.tool(annotations=READ)
def get_patient_medications(patient_id: str) -> Optional[Dict[str, Any]]:
    """Return the patient's ID, name, and recorded medications."""
    return service.get_patient_medications(patient_id)


@mcp.tool(annotations=READ)
def get_patient_allergies(patient_id: str) -> Optional[Dict[str, Any]]:
    """Return the patient's ID, name, and recorded allergies."""
    return service.get_patient_allergies(patient_id)


@mcp.tool(annotations=READ)
def get_patient_summary(patient_id: str) -> Optional[Dict[str, Any]]:
    """Return the patient summary: identity, allergies, conditions and medications."""
    return service.get_patient_summary(patient_id)


@mcp.tool(annotations=READ)
def get_patient_appointment_info(patient_id: str) -> Optional[Dict[str, Any]]:
    """Return next appointment, last visit, and assigned doctor."""
    return service.get_patient_appointment_info(patient_id)


@mcp.tool(annotations=READ)
def get_patient_lab_summary(patient_id: str) -> Optional[Dict[str, Any]]:
    """Return the patient's written lab summary and related clinical context."""
    return service.get_patient_lab_summary(patient_id)


@mcp.tool(annotations=READ)
def get_lab_results(patient_id: str) -> List[Dict[str, Any]]:
    """Measured lab values, newest first, each marked low, normal or high."""
    return safety_service.lab_results(patient_id)


@mcp.tool(annotations=READ)
def list_clinical_notes(patient_id: str) -> List[Dict[str, Any]]:
    """Clinical notes of a patient, newest first."""
    return service.list_clinical_notes(patient_id)


@mcp.tool(annotations=READ)
def generate_clinical_brief(patient_id: str, focus: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Create a short doctor-facing brief from the patient record."""
    return service.generate_clinical_brief(patient_id, focus=focus)


@mcp.tool(annotations=WRITE)
def update_patient_conditions(patient_id: str, conditions: str) -> Optional[Dict[str, Any]]:
    """Replace the patient's conditions. Send the full new list."""
    return service.update_patient_conditions(patient_id, conditions)


@mcp.tool(annotations=WRITE)
def update_patient_medications(patient_id: str, medications: str) -> Optional[Dict[str, Any]]:
    """Replace the patient's medication list. Send the full new list."""
    return service.update_patient_medications(patient_id, medications)


@mcp.tool(annotations=WRITE)
def update_patient_allergies(patient_id: str, allergies: str) -> Optional[Dict[str, Any]]:
    """Replace the patient's allergies. Send the full new list."""
    return service.update_patient_allergies(patient_id, allergies)


@mcp.tool(annotations=WRITE)
def add_clinical_note(patient_id: str, note: str, author: str) -> Optional[Dict[str, Any]]:
    """Add a note to the patient's record."""
    return service.add_clinical_note(patient_id, note, author)


@mcp.resource("medilink://patients/{patient_id}")
def patient_resource(patient_id: str) -> Dict[str, Any]:
    """A patient record as an MCP resource."""
    return service.get_patient_summary(patient_id) or {}
