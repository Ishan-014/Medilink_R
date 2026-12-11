"""The phone line: Twilio's signature, the call flow, and the staff app's simulator."""

import base64
import hashlib
import hmac
import xml.etree.ElementTree as ET

import pytest

from backend.db import execute, fetch_all, fetch_one
from backend.routers.ivr import signature_ok

TOKEN = "test-auth-token"
PUBLIC = "https://medilink-test.ngrok.app"
MEERA = "+919876500101"
STRANGER = "+911234567890"


def test_signature_matches_twilios_published_example():
    # The worked example on https://www.twilio.com/docs/usage/security
    params = [("Digits", "1234"), ("To", "+18005551212"), ("From", "+14158675310"), ("Caller", "+14158675310"),
              ("CallSid", "CA1234567890ABCDE")]
    url = "https://example.com/myapp.php?foo=1&bar=2"
    assert signature_ok(url, params, "L/OH5YylLD5NRKLltdqwSvS0BnU=", "12345")
    assert not signature_ok(url, params, "L/OH5YylLD5NRKLltdqwSvS0BnU=", "wrong-token")
    assert not signature_ok(url + "&baz=3", params, "L/OH5YylLD5NRKLltdqwSvS0BnU=", "12345")


@pytest.fixture
def phone(api, monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("TWILIO_PUBLIC_URL", PUBLIC)
    monkeypatch.delenv("IVR_RECEPTION_NUMBER", raising=False)
    monkeypatch.delenv("IVR_DEMO_PATIENT", raising=False)

    def turn(sid: str, digits: str | None = None, caller: str = MEERA, sign: bool = True) -> dict:
        form = {"CallSid": sid, "From": caller, "To": "+15005550006"}
        if digits is not None:
            form["Digits"] = digits
        text = f"{PUBLIC}/ivr/voice" + "".join(k + v for k, v in sorted(form.items()))
        signature = base64.b64encode(hmac.new(TOKEN.encode(), text.encode(), hashlib.sha1).digest()).decode()
        r = api.post("/ivr/voice", data=form, headers={"X-Twilio-Signature": signature if sign else "bad"})
        if r.status_code != 200:
            return {"status": r.status_code}
        root = ET.fromstring(r.text)                         # the reply is valid XML
        gather = root.find("Gather")
        said = " ".join(s.text for s in root.iter("Say"))
        return {"status": 200, "said": said, "keys": int(gather.get("numDigits")) if gather is not None else None,
                "action": gather.get("action") if gather is not None else None,
                "hangup": root.find("Hangup") is not None, "dial": (root.find("Dial").text if root.find("Dial") is not None else None)}
    return turn


def test_line_is_off_without_a_token(api, monkeypatch):
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    assert api.post("/ivr/voice", data={"CallSid": "CA1"}).status_code == 503


def test_unsigned_requests_are_refused(phone):
    assert phone("CA-unsigned", sign=False)["status"] == 403
    assert fetch_one("SELECT 1 FROM ivr_calls WHERE call_sid = 'CA-unsigned'") is None


def test_a_known_caller_goes_straight_to_the_menu(phone):
    r = phone("CA-1")
    assert r["said"].startswith("Welcome to MediLink. Hello, Meera. Press 1") and r["keys"] == 1
    assert r["action"] == f"{PUBLIC}/ivr/voice" and "date of birth" not in r["said"]
    call = fetch_one("SELECT action, detail FROM audit_log WHERE action = 'patient.phone_call'")
    assert call["detail"]["simulated"] is False

    assert "nothing to pay" in phone("CA-1", "3")["said"] or "unpaid" in phone("CA-1", "3")["said"]
    meds = phone("CA-1", "6")["said"]
    assert "Sulfa drugs" in meds and "Warfarin 5 mg" in meds
    assert "no visit booked" in phone("CA-1", "1")["said"]

    offer = phone("CA-1", "2")["said"]
    assert offer.startswith("Press 1 for ") and "Dr. Kavya Menon" in offer
    done = phone("CA-1", "1")["said"]
    assert "has been sent" in done
    row = fetch_one("SELECT * FROM proposals WHERE proposed_by = 'patient:PAT-101'")
    assert row["status"] == "pending" and row["tool"] == "book_appointment"
    assert "phone line" in row["reason"]
    assert "1 request waiting" in phone("CA-1", "1")["said"]


def test_ai_access_can_be_turned_off_by_phone(phone):
    phone("CA-2")
    assert "allowed to read your record" in phone("CA-2", "5")["said"]
    assert "may no longer read" in phone("CA-2", "1")["said"]
    assert fetch_one("SELECT ai_access FROM patient_preferences WHERE patient_id = 'PAT-101'")["ai_access"] is False


def test_the_caller_hears_who_used_the_record(phone, api, login):
    api.get("/doctor/patient/PAT-101", headers=login("doctor"))
    phone("CA-3")
    said = phone("CA-3", "4")["said"]
    assert "Dr. Demo (Doctor) opened your record" in said and "@" not in said


def test_an_unknown_number_hears_nothing_about_anyone(phone):
    r = phone("CA-4", caller=STRANGER)
    assert r["hangup"] and "do not recognise" in r["said"] and r["keys"] is None
    assert phone("CA-4", "1")["hangup"]                    # the call is over: no menu, whatever is pressed
    assert fetch_one("SELECT count(*) AS n FROM audit_log WHERE action = 'patient.phone_call'")["n"] == 0


def test_an_unknown_number_is_put_through_to_reception_when_set(phone, monkeypatch):
    monkeypatch.setenv("IVR_RECEPTION_NUMBER", "+914840000000")
    r = phone("CA-5", caller=STRANGER)
    assert r["dial"] == "+914840000000" and "Meera" not in r["said"]


def test_a_withheld_number_is_not_recognised(phone):
    assert "do not recognise" in phone("CA-6", caller="anonymous")["said"]


def test_demo_mode_answers_any_number_as_the_demo_patient(phone, monkeypatch):
    monkeypatch.setenv("IVR_DEMO_PATIENT", "PAT-102")
    monkeypatch.setenv("MEDILINK_DEMO_LOGIN", "1")
    r = phone("CA-13", caller=STRANGER)
    assert "Hello, Rohan." in r["said"] and r["keys"] == 1
    assert phone("CA-14")["said"].startswith("Welcome to MediLink. Hello, Meera.")   # a known number is still its own patient
    detail = fetch_one("SELECT detail FROM audit_log WHERE action = 'patient.phone_call' AND patient_id = 'PAT-102'")["detail"]
    assert detail["demo"] is True


def test_the_demo_patient_is_never_used_outside_demo_mode(phone, monkeypatch):
    monkeypatch.setenv("IVR_DEMO_PATIENT", "PAT-102")
    monkeypatch.setenv("MEDILINK_DEMO_LOGIN", "0")
    assert phone("CA-15", caller=STRANGER)["hangup"]


def test_silence_three_times_ends_the_call(phone):
    phone("CA-11")
    assert "did not get that" in phone("CA-11")["said"]
    phone("CA-11")
    assert phone("CA-11")["hangup"]


def test_press_zero_reaches_reception_only_when_set(phone, monkeypatch):
    phone("CA-12")
    assert "not an option" in phone("CA-12", "0")["said"]
    monkeypatch.setenv("IVR_RECEPTION_NUMBER", "+914840000000")
    assert phone("CA-12", "0")["dial"] == "+914840000000"


def test_simulator_needs_staff_and_demo_mode(api, login, monkeypatch):
    assert api.post("/ivr/simulate", json={"caller": "9876500101"}).status_code in (401, 403)
    doctor = login("doctor")
    r = api.post("/ivr/simulate", headers=doctor, json={"caller": "9876500101"}).json()
    assert r["call_id"].startswith("SIM-") and r["digits"] == 1 and r["say"][1] == "Hello, Meera."
    r = api.post("/ivr/simulate", headers=doctor, json={"call_id": r["call_id"], "digits": "6"}).json()
    assert "Sulfa drugs" in " ".join(r["say"])
    # A simulated call cannot be continued as a real Twilio call, and the other way round.
    assert api.post("/ivr/simulate", headers=doctor, json={"call_id": "CA-real", "digits": "1"}).status_code == 400
    feed = [i for i in fetch_all("SELECT detail FROM audit_log WHERE action = 'patient.phone_call'")]
    assert feed and feed[0]["detail"]["simulated"] is True

    monkeypatch.setenv("MEDILINK_DEMO_LOGIN", "0")
    assert api.post("/ivr/simulate", headers=doctor, json={"caller": "9876500101"}).status_code == 403


def test_setup_reports_what_is_missing(api, login, monkeypatch):
    for key in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER", "TWILIO_PUBLIC_URL"):
        monkeypatch.delenv(key, raising=False)
    s = api.get("/ivr/setup", headers=login("receptionist")).json()
    assert s["ready"] is False and s["webhook"] is None
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("TWILIO_PUBLIC_URL", PUBLIC + "/")
    s = api.get("/ivr/setup", headers=login("receptionist")).json()
    assert s["ready"] is True and s["webhook"] == f"{PUBLIC}/ivr/voice"
    assert "test-auth-token" not in str(s)                 # the token is never sent to the browser
    execute("DELETE FROM ivr_calls")
