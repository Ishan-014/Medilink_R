import operator
from typing import Annotated, Any, TypedDict


class CareState(TypedDict, total=False):
    run_id: str
    patient_id: str
    goal: str
    mode: str                                          # ai or offline
    patient: dict[str, Any]
    team: list[str]
    calls: Annotated[list[Any], operator.add]          # every MCP call made in this review
    findings: Annotated[list[dict], operator.add]      # from the specialists, not yet checked
    missing: Annotated[list[str], operator.add]        # checks that could not run
    verified: list[dict]
    proposals: list[dict]
    summary: str
