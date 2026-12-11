"""Ward, scribe, handover, results and billing."""

import logging
import os
import threading
import time
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from backend import consent, control
from backend.agents import ai, scribe, sentinel
from backend.auth.session import doctor_only, get_current_user, receptionist_only
from backend.db import audit, fetch_all, fetch_one
from backend.mcp.gateway import GATEWAY
from backend.services import billing_service, report_service, vitals_service
from backend.services.billing_service import PaymentError

router = APIRouter(tags=["phase 2"])
log = logging.getLogger(__name__)


def demo() -> bool:
    return os.getenv("MEDILINK_DEMO_LOGIN") == "1"


def patient_or_404(patient_id: str) -> str:
    patient_id = patient_id.strip().upper()
    if not fetch_one("SELECT 1 FROM patients WHERE id = %s", (patient_id,)):
        raise HTTPException(404, "Patient not found")
    return patient_id


# ------------------------------------------------------------ ward

@router.get("/ward")
def ward(user=Depends(doctor_only)):
    r = GATEWAY.call("vitals", "get_ward_overview", {}, user["role"])
    rows = r.data if r.ok else []
    names = {p["patient_id"]: p["patient_name"] for p in _report("get_ward_names", {}, user)}
    for row in rows:
        row["name"] = names.get(row["patient_id"], row["patient_id"])
        t = GATEWAY.call("vitals", "get_vitals_trend", {"patient_id": row["patient_id"], "limit": 12}, user["role"])
        row["history"] = [{"score": v["score"], "taken_at": v["taken_at"]} for v in reversed(t.data or [])]
    return {"patients": rows, "alerts": _report("get_open_alerts", {}, user), "sentinel": sentinel.STATUS, "error": r.error, "demo": demo()}


@router.post("/ward/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: int, user=Depends(doctor_only)):
    if not sentinel.acknowledge(alert_id, user):
        raise HTTPException(409, "This alert is not open any more.")
    return {"ok": True}


class Simulation(BaseModel):
    patient_id: str
    what: Literal["worse", "better"]


_simulating: set[str] = set()
_lock = threading.Lock()


@router.post("/ward/simulate")
def simulate(data: Simulation, user=Depends(doctor_only)):
    """Demo only: plays made-up bedside readings, one every 3 seconds."""
    if not demo():
        raise HTTPException(403, "Simulation is only available in demo mode.")
    patient_id = patient_or_404(data.patient_id)
    with _lock:
        if patient_id in _simulating:
            raise HTTPException(409, "A simulation is already running for this patient.")
        _simulating.add(patient_id)

    def play() -> None:
        try:
            for n, reading in enumerate(vitals_service.SIMULATIONS[data.what]):
                if n:
                    time.sleep(3)
                vitals_service.record(patient_id, reading)
        except Exception:
            log.exception("Simulation stopped")
        finally:
            with _lock:
                _simulating.discard(patient_id)

    audit(user["email"], user["role"], "ward.simulated", patient_id, what=data.what)
    threading.Thread(target=play, daemon=True).start()
    return {"ok": True}


# ------------------------------------------------------------ scribe

class Draft(BaseModel):
    patient_id: str
    transcript: str = Field(min_length=10, max_length=20000)


class Note(BaseModel):
    patient_id: str
    note: dict[Literal["subjective", "objective", "assessment", "plan"], list[str]]
    medicines: list[str] = Field(default=[], max_length=10)


@router.get("/scribe/sample")
def scribe_sample(user=Depends(doctor_only)):
    return {"patient_id": "PAT-103", "transcript": scribe.SAMPLE}


@router.post("/scribe/draft")
def scribe_draft(data: Draft, user=Depends(doctor_only)):
    control.require_running()
    patient_id = patient_or_404(data.patient_id)
    consent.require_ai(patient_id)
    return scribe.draft(patient_id, data.transcript, user["role"])


MAX_AUDIO = 20 * 1024 * 1024     # about 20 minutes of speech; the provider takes up to 25 MB


@router.get("/scribe/speech")
def scribe_speech(user=Depends(doctor_only)):
    """Whether the backend can turn speech into text. Without an AI key the browser's own recognition is used."""
    return {"server": ai.available()}


@router.post("/scribe/transcribe")
async def scribe_transcribe(patient_id: str = Form(...), audio: UploadFile = File(...), user=Depends(doctor_only)):
    control.require_running()
    patient_id = patient_or_404(patient_id)
    consent.require_ai(patient_id)
    if not ai.available():
        raise HTTPException(503, "Speech to text needs an AI key (AI_API_KEY).")
    data = await audio.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO:
        raise HTTPException(413, "The recording is too long. Stop and start again for each part.")
    if len(data) < 1000:
        raise HTTPException(400, "Nothing was recorded.")
    try:
        text = await run_in_threadpool(scribe.transcribe, data, audio.content_type or "")
    except ValueError as exc:
        raise HTTPException(415, str(exc)) from exc
    except Exception as exc:                       # the provider failed; say so plainly
        log.warning("Speech to text failed: %s", type(exc).__name__)
        raise HTTPException(502, "Speech to text did not work. Please try again, or type the conversation.") from exc
    return {"text": text}


@router.post("/scribe/submit")
def scribe_submit(data: Note, user=Depends(doctor_only)):
    note = {s: data.note.get(s, []) for s in scribe.SECTIONS}
    if not any(t.strip() for s in note.values() for t in s):
        raise HTTPException(400, "The note is empty.")
    return scribe.submit(patient_or_404(data.patient_id), note, data.medicines, user)


# ------------------------------------------------------------ handover and results

def _report(tool: str, arguments: dict, user: dict):
    r = GATEWAY.call("reports", tool, arguments, user["role"])
    if not r.ok:
        raise HTTPException(503, r.error)
    return r.data


@router.get("/handover")
def handover(hours: int = 12, user=Depends(doctor_only)):
    return _report("get_handover", {"hours": hours}, user)


@router.get("/results")
def results(user=Depends(doctor_only)):
    return _report("get_results", {}, user)


@router.post("/results/benchmark")
def run_benchmark(user=Depends(doctor_only)):
    return report_service.benchmark()


# ------------------------------------------------------------ billing (Razorpay test mode)

class NewInvoice(BaseModel):
    patient_id: str
    description: str = Field(min_length=2, max_length=200)
    amount_inr: float = Field(gt=0)


class Paid(BaseModel):
    razorpay_order_id: str = Field(max_length=60)
    razorpay_payment_id: str = Field(max_length=60)
    razorpay_signature: str = Field(max_length=200)


class Simulated(BaseModel):
    order_id: str = Field(max_length=60)
    succeed: bool


def _payment(action, *args):
    try:
        return action(*args)
    except PaymentError as exc:
        raise HTTPException(409, str(exc))


@router.get("/billing")
def billing(user=Depends(receptionist_only)):
    invoices = billing_service.list_invoices()
    return {"mode": billing_service.mode(), "invoices": invoices,
            "patients": fetch_all("SELECT id, name FROM patients ORDER BY name"),
            "owed_inr": sum(i["amount_inr"] for i in invoices if i["status"] == "unpaid"),
            "paid_inr": sum(i["amount_inr"] for i in invoices if i["status"] == "paid")}


@router.post("/billing/invoices")
def new_invoice(data: NewInvoice, user=Depends(receptionist_only)):
    try:
        row = billing_service.create_invoice(patient_or_404(data.patient_id), data.description, data.amount_inr, user["email"])
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    audit(user["email"], user["role"], "invoice.created", row["patient_id"], invoice=row["invoice_id"], amount_inr=row["amount_inr"])
    return row


@router.post("/billing/invoices/{invoice_id}/void")
def void(invoice_id: int, user=Depends(receptionist_only)):
    if not billing_service.void_invoice(invoice_id):
        raise HTTPException(409, "Only an unpaid invoice can be cancelled.")
    audit(user["email"], user["role"], "invoice.void", None, invoice=invoice_id)
    return billing_service.get_invoice(invoice_id)


@router.post("/billing/invoices/{invoice_id}/pay")
def pay(invoice_id: int, user=Depends(receptionist_only)):
    return _payment(billing_service.start_payment, invoice_id)


@router.post("/billing/verify")
def verify(data: Paid, user=Depends(receptionist_only)):
    return _payment(billing_service.finish_payment, data.razorpay_order_id, data.razorpay_payment_id,
                    data.razorpay_signature, user["email"])


@router.post("/billing/simulate")
def simulate_payment(data: Simulated, user=Depends(receptionist_only)):
    return _payment(billing_service.simulate_payment, data.order_id, data.succeed, user["email"])


@router.post("/billing/webhook")
async def webhook(request: Request, x_razorpay_signature: str = Header(default="")):
    """Called by Razorpay. The signature proves who sent it, so there is no sign-in."""
    body = await request.body()
    try:
        return {"status": await run_in_threadpool(billing_service.webhook, body, x_razorpay_signature)}
    except PaymentError:
        raise HTTPException(400, "Bad signature")
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "Bad request")


@router.get("/alerts/count")
def alert_count(user=Depends(get_current_user)):
    return {"open": sum(a["status"] == "open" for a in sentinel.alerts()) if user["role"] == "doctor" else 0}
