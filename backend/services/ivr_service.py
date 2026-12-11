"""The phone line (IVR): MediLink for patients who only have a basic phone.

The caller uses the keypad. Each key press arrives as a new web request (from Twilio, or from the
staff app's simulator), so the state of every call is kept in the ivr_calls table.

Who is calling? The number the call comes from is matched to a patient's phone number, and the
caller goes straight to the menu. Nothing has to be typed. A call from a number the hospital does not
have is put through to reception if a number is set, and otherwise ends. Every call shows in the
patient's app, so a call they did not make can be noticed.

For demos, IVR_DEMO_PATIENT (with demo mode on) answers every unknown number as that patient, so the
line works from any phone. The demo patients are made up.

The caller can hear their next visit, ask for a visit (the same request as in the app,
approved by reception), hear their bills, hear who used their record, turn AI access on or off,
hear their medicines and allergies, or be put through to reception.
"""

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from backend import consent
from backend.db import Json, audit, execute, fetch_one
from backend.services import access_service, billing_service, patient_requests, scheduling_service
from backend.services.safety_service import split_list

MAX_SILENCES = 3          # times in a row nothing was pressed
IST = timezone(timedelta(hours=5, minutes=30))
LINE = "phone line"


@dataclass
class Reply:
    """What the caller hears, and what happens next."""
    say: list[str]
    digits: int | None = None       # keys to wait for; None means no key is expected
    dial: str | None = None         # put the caller through to this number
    end: bool = False               # hang up
    data: dict[str, Any] = field(default_factory=dict)


def reception_number() -> str | None:
    return os.getenv("IVR_RECEPTION_NUMBER", "").strip() or None


def demo_patient() -> dict | None:
    """The patient an unknown caller is answered as, only in demo mode."""
    patient_id = os.getenv("IVR_DEMO_PATIENT", "").strip().upper()
    if not patient_id or os.getenv("MEDILINK_DEMO_LOGIN") != "1":
        return None
    return fetch_one("SELECT id, name FROM patients WHERE id = %s", (patient_id,))


# ------------------------------------------------------------ words

def spoken_time(start_at: str) -> str:
    d = datetime.fromisoformat(start_at).astimezone(IST)
    hour = d.strftime("%I").lstrip("0")
    clock = f"{hour} {d:%p}" if d.minute == 0 else f"{hour}:{d:%M} {d:%p}"
    return f"{d:%A} {d.day} {d:%B} at {clock}"


def spoken_day(iso: str) -> str:
    d = datetime.fromisoformat(iso).astimezone(IST)
    return f"{d.day} {d:%B}"


def rupees(amount: float) -> str:
    return f"{amount:g} rupees"


UNKNOWN = "We do not recognise the number you are calling from."
SHORT_MENU = "Press 9 to hear the menu again, or simply hang up when you are done."


def menu_text() -> str:
    options = ["Press 1 to hear your next visit.", "Press 2 to ask for a visit.", "Press 3 for your bills.",
               "Press 4 to hear who used your record recently.", "Press 5 to allow or stop AI access to your record.",
               "Press 6 to hear your medicines and allergies."]
    if reception_number():
        options.append("Press 0 to talk to the reception desk.")
    return " ".join(options)


def _book_text(options: list[dict]) -> str:
    said = [f"Press {n} for {o['spoken']} with {o['doctor']}." for n, o in enumerate(options, 1)]
    return " ".join(said + ["Press 0 to go back."])


def _ai_text(patient_id: str) -> str:
    if consent.allows_ai(patient_id):
        return "AI agents are allowed to read your record. Every change they suggest still needs a person to approve it. " \
               "Press 1 to stop AI access. Press 0 to go back."
    return "AI access to your record is turned off. Press 1 to allow it again. Press 0 to go back."


def prompt(call: dict) -> Reply:
    """The question for the step the call is on."""
    step = call["step"]
    if step == "book":
        return Reply([_book_text(call["data"].get("options", []))], 1)
    if step == "ai":
        return Reply([_ai_text(call["patient_id"])], 1)
    return Reply([menu_text()], 1)


# ------------------------------------------------------------ the call's state

def _get(call_sid: str) -> dict | None:
    return fetch_one("SELECT * FROM ivr_calls WHERE call_sid = %s", (call_sid,))


def _set(call: dict, **changes: Any) -> dict:
    sets = ", ".join(f"{k} = %s" for k in changes)
    values = [Json(v) if k == "data" else v for k, v in changes.items()]
    execute(f"UPDATE ivr_calls SET {sets}, updated_at = now() WHERE call_sid = %s", (*values, call["call_sid"]))
    return call | changes


def _end(call: dict, words: str) -> Reply:
    _set(call, step="ended")
    return Reply([words], end=True)


def _patient(call: dict) -> dict:
    return fetch_one("SELECT * FROM patients WHERE id = %s", (call["patient_id"],)) or {}


# ------------------------------------------------------------ steps

def _start(call_sid: str, caller: str, simulated: bool) -> Reply:
    execute("DELETE FROM ivr_calls WHERE updated_at < now() - interval '1 day'")
    patient = patient_requests.find_by_contact(caller) if caller else None
    stand_in = not patient and demo_patient()
    if stand_in:
        patient = stand_in
    execute("INSERT INTO ivr_calls (call_sid, caller, patient_id, verified, step, simulated) VALUES (%s, %s, %s, %s, %s, %s)",
            (call_sid, caller, patient["id"] if patient else None, bool(patient), "menu" if patient else "ended", simulated))
    welcome = "Welcome to MediLink."
    if not patient:
        if reception_number():
            return Reply([welcome, UNKNOWN, "Putting you through to the reception desk."], dial=reception_number(), end=True)
        return Reply([welcome, UNKNOWN, "Please call from the mobile number the hospital has for you, "
                                        "or visit the reception desk. Goodbye."], end=True)
    audit(f"patient:{patient['id']}", "patient", "patient.phone_call", patient["id"], simulated=simulated,
          demo=bool(stand_in))
    first = (patient.get("name") or "").split(" ")[0]
    return Reply([welcome, f"Hello, {first}.", menu_text()], 1)


def _info(words: str | list[str]) -> Reply:
    return Reply(([words] if isinstance(words, str) else words) + [SHORT_MENU], 1)


def _next_visit(call: dict) -> Reply:
    visits = scheduling_service.list_patient_appointments(call["patient_id"])
    waiting = fetch_one("SELECT count(*) AS n FROM proposals WHERE patient_id = %s AND proposed_by = %s AND status = 'pending'",
                        (call["patient_id"], f"patient:{call['patient_id']}"))["n"]
    words = [f"Your next visit is on {spoken_time(visits[0]['start_at'])} with {visits[0]['doctor']}." if visits
             else "You have no visit booked."]
    if waiting:
        words.append(f"You have {waiting} {'request' if waiting == 1 else 'requests'} waiting for reception to confirm.")
    return _info(words)


def _offer_times(call: dict) -> Reply:
    slots = scheduling_service.find_slots(_patient(call).get("department"), limit=3)
    if not slots:
        return _info("There are no free times in the next days. Please call the reception desk.")
    options = [{"slot_id": s["slot_id"], "spoken": spoken_time(s["start_at"]), "doctor": s["doctor"]} for s in slots]
    call = _set(call, step="book", data={"options": options})
    return prompt(call)


def _bills(call: dict) -> Reply:
    owed = billing_service.balance(call["patient_id"])
    if not owed["unpaid_invoices"]:
        return _info("You have nothing to pay.")
    n = owed["unpaid_invoices"]
    return _info(f"You have {n} unpaid {'bill' if n == 1 else 'bills'}, {rupees(owed['owed_inr'])} in all. "
                 "Please pay at the reception desk.")


def _who_used(call: dict) -> Reply:
    items = [i for i in access_service.feed(call["patient_id"], limit=40) if i["kind"] != "you"][:3]
    if not items:
        return _info("Nobody has used your record recently.")
    said = [f"On {spoken_day(i['at'])}: {i['title']}." for i in items]
    return _info(["Here is the latest."] + said + ["The MediLink app shows the full list."])


def _medicines(call: dict) -> Reply:
    p = _patient(call)
    allergies, medicines = split_list(p.get("allergies")), split_list(p.get("medications"))
    return _info([
        f"Your allergies: {', '.join(allergies)}." if allergies else "You have no known allergies.",
        f"Your medicines: {', '.join(medicines)}." if medicines else "You have no medicines on record.",
        "Do not stop or change a medicine without talking to your doctor.",
    ])


def _menu(call: dict, digits: str) -> Reply:
    key = digits[:1]
    choices: dict[str, Callable[[dict], Reply]] = {
        "1": _next_visit, "2": _offer_times, "3": _bills, "4": _who_used, "6": _medicines,
        "5": lambda c: prompt(_set(c, step="ai")),
        "9": lambda c: prompt(c),
    }
    if key == "0" and reception_number():
        return Reply(["Putting you through to the reception desk."], dial=reception_number(), end=True)
    if key not in choices:
        return Reply(["That is not an option.", menu_text()], 1)
    return choices[key](call)


def _book(call: dict, digits: str) -> Reply:
    options = call["data"].get("options", [])
    if digits[:1] == "0":
        return prompt(_set(call, step="menu"))
    n = int(digits[:1]) if digits[:1].isdigit() else 0
    if not 1 <= n <= len(options):
        again = prompt(call)
        return Reply(["That is not an option."] + again.say, 1)
    chosen = options[n - 1]
    call = _set(call, step="menu", data={})
    try:
        patient_requests.request_visit(call["patient_id"], chosen["slot_id"], "", "the phone line")
    except patient_requests.RequestRefused as exc:
        return _info(str(exc))
    return _info(f"Your request for {chosen['spoken']} with {chosen['doctor']} has been sent. "
                 "The reception desk will confirm it. Call again later to hear if it is booked.")


def _ai(call: dict, digits: str) -> Reply:
    if digits[:1] == "0":
        return prompt(_set(call, step="menu"))
    if digits[:1] != "1":
        return Reply(["That is not an option.", _ai_text(call["patient_id"])], 1)
    allowed = not consent.allows_ai(call["patient_id"])
    consent.set_ai_access(call["patient_id"], allowed)
    _set(call, step="menu")
    return _info("Done. AI agents may read your record again." if allowed
                 else "Done. AI agents may no longer read your record. Your doctors still can.")


STEPS: dict[str, Callable[[dict, str], Reply]] = {"menu": _menu, "book": _book, "ai": _ai}


def handle(call_sid: str, caller: str | None, digits: str | None, simulated: bool = False) -> Reply:
    """One turn of a call: the caller pressed keys (digits), or pressed nothing (None)."""
    call = _get(call_sid)
    if call is None:
        return _start(call_sid, caller or "", simulated)
    if call["simulated"] != simulated or call["step"] == "ended":
        return Reply(["This call has ended. Goodbye."], end=True)
    if call["step"] not in STEPS or not call["verified"]:              # never expected; refuse rather than guess
        return _end(call, "Sorry, something went wrong. Goodbye.")
    keys = "".join(ch for ch in (digits or "") if ch.isdigit())
    if not keys:
        call = _set(call, silences=call["silences"] + 1)
        if call["silences"] >= MAX_SILENCES:
            return _end(call, "We did not hear from you. Goodbye.")
        again = prompt(call)
        return Reply(["Sorry, I did not get that."] + again.say, again.digits)
    if call["silences"]:
        call = _set(call, silences=0)
    return STEPS[call["step"]](call, keys)
