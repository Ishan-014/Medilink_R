"""What a patient may do for themselves, from the app or the phone line, with the same rules for both."""

import re

from backend import control
from backend.agents import approvals
from backend.db import fetch_one
from backend.services import scheduling_service

MAX_OPEN_REQUESTS = 3


class RequestRefused(Exception):
    """The request was not made. The message can be shown or read to the patient."""


def find_by_contact(phone_or_email: str) -> dict | None:
    """The patient with this phone number (any format, last 10 digits) or e-mail address."""
    text = (phone_or_email or "").strip()
    if "@" in text:
        return fetch_one("SELECT id, name, phone, email, date_of_birth, department FROM patients "
                         "WHERE lower(email) = lower(%s)", (text,))
    digits = re.sub(r"\D", "", text)[-10:]
    if len(digits) < 10:
        return None
    return fetch_one("SELECT id, name, phone, email, date_of_birth, department FROM patients "
                     "WHERE right(regexp_replace(coalesce(phone, ''), '\\D', '', 'g'), 10) = %s", (digits,))


def request_visit(patient_id: str, slot_id: int, reason: str, channel: str) -> dict:
    """A request, not a booking: it waits on the staff Approvals screen like any proposal,
    and the same safety gate checks the slot again when reception approves it.
    channel is said in the proposal: "the MediLink app" or "the phone line"."""
    actor = f"patient:{patient_id}"
    slot = scheduling_service.get_slot(slot_id)
    if not slot or slot["patient_id"] is not None or not slot["in_future"]:
        raise RequestRefused("That time is no longer free.")
    waiting = fetch_one("SELECT count(*) AS n FROM proposals WHERE patient_id = %s AND proposed_by = %s AND status = 'pending'",
                        (patient_id, actor))["n"]
    if waiting >= MAX_OPEN_REQUESTS:
        raise RequestRefused(f"You already have {waiting} requests waiting. Please wait for reception to answer.")
    reason = " ".join((reason or "").split())[:200] or f"Asked for on {channel}"
    try:
        row = approvals.propose({
            "server": "scheduling", "tool": "book_appointment",
            "arguments": {"patient_id": patient_id, "slot_id": slot["slot_id"], "reason": reason},
            "title": f"Visit on {slot['when_local']} with {slot['doctor']}",
            "reason": f"The patient asked for this visit on {channel}.", "evidence": [],
        }, actor)
    except control.Stopped:
        raise RequestRefused("New requests are paused by the hospital right now. Please call reception.")
    return {"id": row["id"], "status": row["status"], "title": row["title"], "slot": slot}
