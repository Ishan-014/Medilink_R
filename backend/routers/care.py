"""Care team reviews, approvals, audit trail, MCP explorer and dashboard numbers."""

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend import control
from backend.agents import ai, approvals, attacks, graph
from backend.agents.team import SPECIALISTS
from backend.auth.session import doctor_only, get_current_user
from backend.db import audit, execute, fetch_all, fetch_one
from backend.services import access_service
from backend.mcp.gateway import GATEWAY

router = APIRouter(tags=["care"])


class ReviewRequest(BaseModel):
    patient_id: str = Field(min_length=1, max_length=40)
    goal: str = Field(min_length=3, max_length=500)


class Decision(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=500)


class ToolCall(BaseModel):
    server: str
    tool: str
    arguments: dict = {}


def interrupt_old_runs() -> None:
    execute("UPDATE agent_runs SET status = 'interrupted', finished_at = now() WHERE status = 'running'")


@router.post("/agents/runs")
def start(data: ReviewRequest, user=Depends(doctor_only)):
    patient_id = data.patient_id.strip().upper()
    if not fetch_one("SELECT 1 FROM patients WHERE id = %s", (patient_id,)):
        raise HTTPException(404, "Patient not found")
    return {"run_id": graph.start_review(patient_id, data.goal.strip(), user)}


@router.get("/agents/runs")
def runs(user=Depends(doctor_only)):
    return fetch_all(
        "SELECT r.id, r.patient_id, p.name AS patient_name, r.goal, r.status, r.mode, r.summary, r.created_at "
        "FROM agent_runs r LEFT JOIN patients p ON p.id = r.patient_id ORDER BY r.created_at DESC LIMIT 30")


def _events(run_id: str, after: int) -> list[dict]:
    return fetch_all("SELECT id, agent, kind, data, created_at FROM agent_events WHERE run_id = %s AND id > %s ORDER BY id",
                     (run_id, after))


@router.get("/agents/runs/{run_id}")
def run(run_id: str, user=Depends(doctor_only)):
    row = graph.get_run(run_id)
    if not row:
        raise HTTPException(404, "Review not found")
    return row | {"events": _events(run_id, 0),
                  "proposals": fetch_all("SELECT * FROM proposals WHERE run_id = %s ORDER BY id", (run_id,))}


@router.get("/agents/runs/{run_id}/stream")
async def stream(run_id: str, user=Depends(doctor_only)):
    """One JSON object per line, as things happen, until the review ends."""
    if not await asyncio.to_thread(graph.get_run, run_id):
        raise HTTPException(404, "Review not found")

    async def lines():
        last = 0
        while True:
            row = await asyncio.to_thread(graph.get_run, run_id)        # read first, so the last events are not missed
            for e in await asyncio.to_thread(_events, run_id, last):
                last = e["id"]
                yield json.dumps(e, default=str) + "\n"
            if row["status"] != "running":
                yield json.dumps({"kind": "end", "status": row["status"], "summary": row["summary"]}) + "\n"
                return
            await asyncio.sleep(0.2)

    return StreamingResponse(lines(), media_type="application/x-ndjson")


@router.get("/proposals")
def proposals(status: str | None = None, user=Depends(get_current_user)):
    return approvals.listing(user["role"], status)


@router.post("/proposals/{proposal_id}/decide")
def decide(proposal_id: int, data: Decision, user=Depends(get_current_user)):
    try:
        return approvals.decide(proposal_id, data.approve, data.note.strip(), user)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))


class StopRequest(BaseModel):
    reason: str = Field(default="", max_length=200)


@router.get("/agents/control")
def agent_control(user=Depends(get_current_user)):
    return control.state()


@router.post("/agents/control/stop")
def stop_agents(data: StopRequest, user=Depends(get_current_user)):
    """Anyone on the staff may pull the emergency stop."""
    return control.switch(True, data.reason.strip() or "No reason given", user)


@router.post("/agents/control/start")
def start_agents(user=Depends(doctor_only)):
    return control.switch(False, "Started again", user)


@router.post("/lab/run")
def run_lab(user=Depends(doctor_only)):
    result = attacks.run()
    audit(user["email"], user["role"], "lab.run", None,
          title=f"{result['stopped']} of {result['attacks']} attacks stopped")
    return result


@router.get("/audit")
def audit_trail(user=Depends(doctor_only)):
    return fetch_all("SELECT * FROM audit_log ORDER BY id DESC LIMIT 100")


@router.get("/mcp/servers")
def mcp_servers(user=Depends(doctor_only)):
    return GATEWAY.describe()


@router.post("/mcp/call")
def mcp_call(data: ToolCall, user=Depends(doctor_only)):
    """Try a tool from the MCP Explorer. Tools that change data are refused here too."""
    r = GATEWAY.call(data.server, data.tool, data.arguments, user["role"], owner=user["user_id"])
    patient = str(data.arguments.get("patient_id") or "").strip().upper() or None
    if patient and not fetch_one("SELECT 1 FROM patients WHERE id = %s", (patient,)):
        patient = None              # the audit trail is read per patient, so keep only real ones
    audit(user["email"], user["role"], "mcp.try", patient, tool=f"{data.server}.{data.tool}", ok=r.ok)
    return {"ok": r.ok, "data": r.data, "error": r.error, "ms": r.ms}


@router.post("/mcp/servers/{name}/restart")
def mcp_restart(name: str, user=Depends(doctor_only)):
    if name not in {s["name"] for s in GATEWAY.describe()}:
        raise HTTPException(404, "No such server")
    GATEWAY.restart(name)
    audit(user["email"], user["role"], "mcp.restart", None, server=name)
    return {"ok": True}


@router.get("/overview")
def overview(user=Depends(get_current_user)):
    """Real numbers for the dashboards."""
    def count(sql: str) -> int:
        return fetch_one(sql)["n"]

    doctor = user["role"] == "doctor"
    servers = GATEWAY.describe()
    return {
        "mode": "ai" if ai.available() else "offline",
        "patients": count("SELECT count(*) AS n FROM patients"),
        "free_slots": count("SELECT count(*) AS n FROM appointment_slots WHERE patient_id IS NULL AND start_at > now()"),
        "booked": count("SELECT count(*) AS n FROM appointment_slots WHERE patient_id IS NOT NULL AND start_at > now()"),
        "waiting": len(approvals.listing(user["role"], "pending")),
        "reviews": count("SELECT count(*) AS n FROM agent_runs WHERE status = 'done'") if doctor else None,
        "servers_online": sum(s["online"] for s in servers), "servers": len(servers),
        "specialists": len(SPECIALISTS),
    }
