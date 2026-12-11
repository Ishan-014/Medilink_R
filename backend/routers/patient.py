"""The patient app: sign-in with a one-time code, the patient's own record, visits, bills,
the AI switch, and a feed of everyone (and every AI agent) that touched the record.

Every endpoint here reads the patient ID from the signed login, never from the request,
so a patient can only ever reach their own record.
"""

import logging
import os
import re
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend import consent, control
from backend.agents import approvals
from backend.auth import patient_codes
from backend.auth.credentials import JWT_ALGORITHM, JWT_SECRET
from backend.auth.session import patient_only
from backend.db import audit, fetch_all, fetch_one
from backend.services import access_service, billing_service, scheduling_service
from backend.services.patient_service import list_clinical_notes
from backend.services.safety_service import lab_results, split_list

router = APIRouter(prefix="/patient", tags=["patient app"])
log = logging.getLogger(__name__)

RESEND_SECONDS = 30
SESSION_HOURS = 24
MAX_OPEN_REQUESTS = 3

# What each test measures, in plain words. Shown next to the patient's own numbers.
LAB_WORDS = {
    "INR": "How long your blood takes to clot. Watched closely on warfarin.",
    "HBA1C": "Your average blood sugar over the last 2 to 3 months.",
    "EGFR": "How well your kidneys filter the blood. Higher is better.",
    "POTASSIUM": "A salt in the blood that keeps the heart beating steadily.",
    "CREATININE": "A waste product the kidneys clear. High can mean the kidneys are struggling.",
    "TSH": "A hormone that shows how your thyroid is working.",
    "LDL": "The 'bad' cholesterol that can block blood vessels.",
    "HEMOGLOBIN": "The part of red blood cells that carries oxygen.",
}


def demo() -> bool:
    return os.getenv("MEDILINK_DEMO_LOGIN") == "1"


# ------------------------------------------------------------ sign-in

class CodeRequest(BaseModel):
    phone_or_email: str = Field(min_length=3, max_length=120)


class CodeCheck(CodeRequest):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


def _find(phone_or_email: str) -> dict | None:
    text = phone_or_email.strip()
    if "@" in text:
        return fetch_one("SELECT id, name, phone, email FROM patients WHERE lower(email) = lower(%s)", (text,))
    digits = re.sub(r"\D", "", text)[-10:]
    if len(digits) < 10:
        return None
    return fetch_one("SELECT id, name, phone, email FROM patients "
                     "WHERE right(regexp_replace(coalesce(phone, ''), '\\D', '', 'g'), 10) = %s", (digits,))


def _masked(p: dict, phone_or_email: str) -> str:
    if "@" in phone_or_email:
        name, _, domain = (p["email"] or "").partition("@")
        return f"{name[:2]}***@{domain}"
    return f"******{(p['phone'] or '')[-4:]}"


@router.post("/login/start")
def login_start(data: CodeRequest):
    """Sends a 6-digit code. There is no SMS service here: the code is written to the server log,
    and in demo mode it is also returned, so the demo can be run on one screen."""
    p = _find(data.phone_or_email)
    if not p:
        if demo():
            raise HTTPException(404, "No patient has that phone number or e-mail.")
        return {"sent": True, "to": "your phone or e-mail"}       # do not tell strangers who is a patient
    since = patient_codes.seconds_since_last(p["id"])
    if since is not None and since < RESEND_SECONDS:
        raise HTTPException(429, f"A code was sent less than {RESEND_SECONDS} seconds ago. Please wait.")
    code = patient_codes.new_code(p["id"])
    log.warning("Patient app sign-in code for %s: %s (valid %s minutes)", p["id"], code, patient_codes.CODE_MINUTES)
    return {"sent": True, "to": _masked(p, data.phone_or_email)} | ({"demo_code": code} if demo() else {})


@router.post("/login/verify")
def login_verify(data: CodeCheck):
    wrong = HTTPException(401, "That code is wrong or has expired. Ask for a new one.")
    p = _find(data.phone_or_email)
    if not p or not patient_codes.check(p["id"], data.code):
        raise wrong
    token = jwt.encode({"user_id": f"patient:{p['id']}", "email": p["email"] or "", "role": "patient",
                        "patient_id": p["id"], "exp": datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)},
                       JWT_SECRET, algorithm=JWT_ALGORITHM)
    audit(f"patient:{p['id']}", "patient", "patient.signed_in", p["id"])
    return {"access_token": token, "token_type": "bearer", "patient": {"patient_id": p["id"], "name": p["name"]}}


# ------------------------------------------------------------ the patient's own data

def _patient(me: dict) -> dict:
    row = fetch_one("SELECT * FROM patients WHERE id = %s", (me["patient_id"],))
    if not row:
        raise HTTPException(404, "Your record was not found.")
    return row


@router.get("/me")
def me(me=Depends(patient_only)):
    p = _patient(me)
    return {
        "patient_id": p["id"], "name": p["name"], "date_of_birth": p.get("date_of_birth"), "gender": p.get("gender"),
        "blood_group": p.get("blood_group"), "phone": p.get("phone"), "email": p.get("email"),
        "department": p.get("department"), "assigned_doctor": p.get("assigned_doctor"),
        "ai_access": consent.preferences(me["patient_id"])["ai_access"],
        "activity": access_service.summary(me["patient_id"]),
        "next_visit": next(iter(scheduling_service.list_patient_appointments(me["patient_id"])), None),
        "owed_inr": billing_service.balance(me["patient_id"]).get("owed_inr", 0),
    }


@router.get("/health")
def health(me=Depends(patient_only)):
    p = _patient(me)
    labs = [r | {"about": LAB_WORDS.get(r["test_code"], "")} for r in lab_results(me["patient_id"])]
    notes = [{"created_at": n["created_at"], "note": n["note"]} for n in list_clinical_notes(me["patient_id"])]
    return {
        "conditions": split_list(p.get("conditions")), "medications": split_list(p.get("medications")),
        "allergies": split_list(p.get("allergies")), "diagnosis_summary": p.get("diagnosis_summary"),
        "lab_summary": p.get("lab_summary"), "labs": labs, "notes": notes,
        "note": "This is your record as the hospital holds it. If something looks wrong, tell your doctor.",
    }


# ------------------------------------------------------------ visits

class VisitRequest(BaseModel):
    slot_id: int
    reason: str = Field(default="", max_length=200)


def _requests(patient_id: str) -> list[dict]:
    return fetch_all(
        "SELECT id, title, status, created_at, decided_at, decision_note FROM proposals "
        "WHERE patient_id = %s AND proposed_by = %s ORDER BY id DESC LIMIT 20", (patient_id, f"patient:{patient_id}"))


@router.get("/appointments")
def appointments(me=Depends(patient_only)):
    return {"upcoming": scheduling_service.list_patient_appointments(me["patient_id"]),
            "requests": _requests(me["patient_id"])}


@router.get("/slots")
def slots(department: str | None = None, me=Depends(patient_only)):
    department = department or _patient(me).get("department")
    return {"department": department, "slots": scheduling_service.find_slots(department, limit=12)}


@router.post("/appointments")
def request_visit(data: VisitRequest, me=Depends(patient_only)):
    """A request, not a booking: it waits on the staff Approvals screen like any proposal,
    and the same safety gate checks the slot again when reception approves it."""
    patient_id = me["patient_id"]
    slot = scheduling_service.get_slot(data.slot_id)
    if not slot or slot["patient_id"] is not None or not slot["in_future"]:
        raise HTTPException(409, "That slot is no longer free.")
    waiting = fetch_one("SELECT count(*) AS n FROM proposals WHERE patient_id = %s AND proposed_by = %s AND status = 'pending'",
                        (patient_id, me["actor"]))["n"]
    if waiting >= MAX_OPEN_REQUESTS:
        raise HTTPException(409, f"You already have {waiting} requests waiting. Please wait for reception to answer.")
    reason = " ".join(data.reason.split()) or "Asked for in the patient app"
    try:
        row = approvals.propose({
            "server": "scheduling", "tool": "book_appointment",
            "arguments": {"patient_id": patient_id, "slot_id": slot["slot_id"], "reason": reason},
            "title": f"Visit on {slot['when_local']} with {slot['doctor']}",
            "reason": "The patient asked for this visit in the MediLink app.", "evidence": [],
        }, me["actor"])
    except control.Stopped:
        raise HTTPException(409, "New requests are paused by the hospital right now. Please call reception.")
    return {"id": row["id"], "status": row["status"], "title": row["title"]}


# ------------------------------------------------------------ bills

@router.get("/bills")
def bills(me=Depends(patient_only)):
    keep = ("invoice_id", "description", "amount_inr", "status", "created_at", "paid_at")
    invoices = [{k: i[k] for k in keep} for i in billing_service.list_invoices(me["patient_id"])]   # no staff e-mails
    return {"invoices": invoices,
            "owed_inr": sum(i["amount_inr"] for i in invoices if i["status"] == "unpaid"),
            "paid_inr": sum(i["amount_inr"] for i in invoices if i["status"] == "paid")}


# ------------------------------------------------------------ transparency and control

class AiAccess(BaseModel):
    ai_access: bool


@router.get("/activity")
def activity(before: int | None = None, me=Depends(patient_only)):
    return {"items": access_service.feed(me["patient_id"], before=before),
            "summary": access_service.summary(me["patient_id"])}


@router.get("/privacy")
def privacy(me=Depends(patient_only)):
    return consent.preferences(me["patient_id"])


@router.put("/privacy")
def set_privacy(data: AiAccess, me=Depends(patient_only)):
    return consent.set_ai_access(me["patient_id"], data.ai_access)
