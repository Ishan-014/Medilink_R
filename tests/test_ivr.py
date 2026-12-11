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
MEERA_BORN = "02031959"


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


def test_a_known_caller_signs_in_and_uses_the_menu(phone):
    r = phone("CA-1")
    assert r["keys"] == 8 and "date of birth" in r["said"] and r["action"] == f"{PUBLIC}/ivr/voice"
    r = phone("CA-1", MEERA_BORN)
    assert r["said"].startswith("Thank you, Meera.") and r["keys"] == 1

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
    phone("CA-2", MEERA_BORN)
    assert "allowed to read your record" in phone("CA-2", "5")["said"]
    assert "may no longer read" in phone("CA-2", "1")["said"]
    assert fetch_one("SELECT ai_access FROM patient_preferences WHERE patient_id = 'PAT-101'")["ai_access"] is False


def test_the_caller_hears_who_used_the_record(phone, api, login):
    api.get("/doctor/patient/PAT-101", headers=login("doctor"))
    phone("CA-3")
    phone("CA-3", MEERA_BORN)
    said = phone("CA-3", "4")["said"]
    assert "Dr. Demo (Doctor) opened your record" in said and "@" not in said


def test_unknown_number_must_type_a_registered_number_and_birth_date(phone):
    r = phone("CA-4", caller="+911234567890")
    assert r["keys"] == 10 and "do not recognise" in r["said"]
    assert phone("CA-4", "9876500101")["keys"] == 8
    assert phone("CA-4", MEERA_BORN)["said"].startswith("Thank you, Meera.")


def test_an_unregistered_number_is_not_given_away(phone):
    phone("CA-5", caller="+911234567890")
    r = phone("CA-5", "9999999999")              # nobody has this number, but the line does not say so
    assert r["keys"] == 8 and "date of birth" in r["said"]
    phone("CA-5", "01011990")
    phone("CA-5", "01011990")
    assert phone("CA-5", "01011990")["hangup"]


def test_three_wrong_birth_dates_end_the_call_and_the_patient_is_told(phone, api):
    phone("CA-6")
    assert "does not match" in phone("CA-6", "01011990")["said"]
    phone("CA-6", "01011990")
    r = phone("CA-6", "01011990")
    assert r["hangup"] and "could not confirm" in r["said"]
    assert phone("CA-6", MEERA_BORN)["hangup"]             # the call is over, even with the right answer
    titles = [r["action"] for r in fetch_all("SELECT action FROM audit_log WHERE patient_id = 'PAT-101'")]
    assert "phone.failed" in titles and "patient.phone_call" not in titles


def test_two_failed_calls_pause_phone_sign_in(phone):
    for sid in ("CA-7", "CA-8"):
        phone(sid)
        for _ in range(3):
            phone(sid, "01011990")
    r = phone("CA-9")
    assert r["hangup"] and "paused" in r["said"]
    # Typing the number from another phone does not get around it either.
    phone("CA-10", caller="+911234567890")
    phone("CA-10", "9876500101")
    assert "does not match" in phone("CA-10", MEERA_BORN)["said"]


def test_silence_three_times_ends_the_call(phone):
    phone("CA-11")
    assert "did not get that" in phone("CA-11")["said"]
    phone("CA-11")
    assert phone("CA-11")["hangup"]


def test_press_zero_reaches_reception_only_when_set(phone, monkeypatch):
    phone("CA-12")
    phone("CA-12", MEERA_BORN)
    assert "not an option" in phone("CA-12", "0")["said"]
    monkeypatch.setenv("IVR_RECEPTION_NUMBER", "+914840000000")
    assert phone("CA-12", "0")["dial"] == "+914840000000"


def test_simulator_needs_staff_and_demo_mode(api, login, monkeypatch):
    assert api.post("/ivr/simulate", json={"caller": "9876500101"}).status_code in (401, 403)
    doctor = login("doctor")
    r = api.post("/ivr/simulate", headers=doctor, json={"caller": "9876500101"}).json()
    assert r["call_id"].startswith("SIM-") and r["digits"] == 8
    r = api.post("/ivr/simulate", headers=doctor, json={"call_id": r["call_id"], "digits": MEERA_BORN}).json()
    assert r["say"][0] == "Thank you, Meera."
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
