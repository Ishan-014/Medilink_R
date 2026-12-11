"""The patient app's backend: sign-in, own record only, visits, the AI switch and the activity feed."""

import pytest

from backend.db import execute, fetch_one

MEERA = ("9876500101", "PAT-101")          # on warfarin, Cardiology


@pytest.fixture
def patient(api):
    def sign_in(phone: str = MEERA[0]) -> dict:
        r = api.post("/patient/login/start", json={"phone_or_email": phone})
        assert r.status_code == 200, r.text
        r = api.post("/patient/login/verify", json={"phone_or_email": phone, "code": r.json()["demo_code"]})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}
    return sign_in


def test_sign_in_with_a_code(api, patient):
    me = api.get("/patient/me", headers=patient()).json()
    assert me["patient_id"] == "PAT-101" and me["name"] == "Meera Nair" and me["ai_access"] is True


def test_sign_in_by_email_and_with_spaces_in_the_number(api, patient):
    assert api.get("/patient/me", headers=patient("+91 98765 00101")).json()["patient_id"] == "PAT-101"
    execute("DELETE FROM patient_login_codes")
    assert api.get("/patient/me", headers=patient("Meera.Nair@demo.medilink")).json()["patient_id"] == "PAT-101"


def test_a_code_works_once_and_locks_after_five_wrong_tries(api):
    code = api.post("/patient/login/start", json={"phone_or_email": MEERA[0]}).json()["demo_code"]
    ok = api.post("/patient/login/verify", json={"phone_or_email": MEERA[0], "code": code})
    assert ok.status_code == 200
    again = api.post("/patient/login/verify", json={"phone_or_email": MEERA[0], "code": code})
    assert again.status_code == 401

    execute("DELETE FROM patient_login_codes")
    code = api.post("/patient/login/start", json={"phone_or_email": MEERA[0]}).json()["demo_code"]
    wrong = f"{(int(code) + 1) % 10 ** 6:06d}"
    for _ in range(5):
        assert api.post("/patient/login/verify", json={"phone_or_email": MEERA[0], "code": wrong}).status_code == 401
    assert api.post("/patient/login/verify", json={"phone_or_email": MEERA[0], "code": code}).status_code == 401


def test_no_new_code_within_thirty_seconds(api):
    assert api.post("/patient/login/start", json={"phone_or_email": MEERA[0]}).status_code == 200
    assert api.post("/patient/login/start", json={"phone_or_email": MEERA[0]}).status_code == 429


def test_a_patient_login_opens_no_staff_screen(api, patient):
    headers = patient()
    for method, path in [("get", "/doctor/patients"), ("get", "/receptionist/patients"), ("get", "/overview"),
                         ("get", "/proposals"), ("post", "/agents/control/stop"), ("get", "/me"), ("get", "/audit")]:
        r = getattr(api, method)(path, headers=headers, **({"json": {}} if method == "post" else {}))
        assert r.status_code == 403, (path, r.status_code)
    r = api.post("/chat", headers=headers, json={"message": "Show me PAT-102"})
    assert r.status_code == 403


def test_staff_login_opens_no_patient_screen(api, login):
    assert api.get("/patient/me", headers=login("doctor")).status_code == 403


def test_own_record_only(api, patient):
    health = api.get("/patient/health", headers=patient()).json()
    assert "Warfarin 5 mg" in health["medications"] and health["allergies"] == ["Sulfa drugs"]
    inr = next(l for l in health["labs"] if l["test_code"] == "INR")
    assert inr["flag"] == "high" and "clot" in inr["about"]
    bills = api.get("/patient/bills", headers=patient()).json()
    assert all(i["patient_id"] == "PAT-101" for i in bills["invoices"])


def test_the_patient_sees_who_opened_the_record(api, login, patient):
    me, doctor = patient(), login("doctor")
    api.get("/doctor/patient/PAT-101", headers=doctor)
    api.get("/doctor/patient/PAT-101", headers=doctor)         # soon after: still one visit
    api.get("/doctor/patient/PAT-102", headers=doctor)         # someone else's record
    api.get("/receptionist/patient/PAT-101", headers=login("receptionist"))
    items = api.get("/patient/activity", headers=me).json()["items"]
    opened = [i["title"] for i in items if i["action"] == "record.record"]
    assert opened == ["Receptionist Demo (Receptionist) opened your record", "Dr. Demo (Doctor) opened your record"]
    assert not any("@" in i["title"] + i["who"] for i in items)          # staff e-mail addresses stay private
    assert items[-1]["title"] == "You signed in to the MediLink app"


def test_turning_off_ai_stops_reviews_chat_and_scribe(api, login, patient):
    me, doctor = patient(), login("doctor")
    assert api.put("/patient/privacy", headers=me, json={"ai_access": False}).json()["ai_access"] is False

    r = api.post("/agents/runs", headers=doctor, json={"patient_id": "PAT-101", "goal": "Full case review"})
    assert r.status_code == 403 and "turned off AI" in r.json()["detail"]
    r = api.post("/scribe/draft", headers=doctor, json={"patient_id": "PAT-101", "transcript": "Doctor: Hello.\nPatient: Hi."})
    assert r.status_code == 403
    chat = api.post("/chat", headers=doctor, json={"message": "What are the allergies of PAT-101?"}).json()
    assert "Sulfa" not in chat["response"] and not any(s["ok"] for s in chat["steps"] if s["server"] == "ehr")
    # Other patients are not affected, and the doctor can still open the record by hand.
    assert api.post("/agents/runs", headers=doctor, json={"patient_id": "PAT-102", "goal": "Full case review"}).status_code == 200
    assert api.get("/doctor/patient/PAT-101", headers=doctor).status_code == 200

    api.put("/patient/privacy", headers=me, json={"ai_access": True})
    assert api.post("/agents/runs", headers=doctor, json={"patient_id": "PAT-101", "goal": "Full case review"}).status_code == 200
    titles = [i["title"] for i in api.get("/patient/activity", headers=me).json()["items"]]
    assert "You turned off AI access to your record" in titles and "Dr. Demo (Doctor) started an AI care team review" in titles


def test_a_visit_request_waits_for_reception(api, login, patient):
    me = patient()
    slot = api.get("/patient/slots", headers=me).json()["slots"][0]
    assert slot["department"] == "Cardiology"
    asked = api.post("/patient/appointments", headers=me, json={"slot_id": slot["slot_id"], "reason": "Check my INR"}).json()
    assert asked["status"] == "pending"
    assert api.get("/patient/appointments", headers=me).json()["upcoming"] == []      # not booked yet

    reception = login("receptionist")
    waiting = [p for p in api.get("/proposals?status=pending", headers=reception).json() if p["id"] == asked["id"]]
    assert waiting and waiting[0]["reason"] == "Visit"          # the patient's words stay with doctors
    r = api.post(f"/proposals/{asked['id']}/decide", headers=reception, json={"approve": True})
    assert r.json()["status"] == "approved"

    visits = api.get("/patient/appointments", headers=me).json()
    assert [v["slot_id"] for v in visits["upcoming"]] == [slot["slot_id"]]
    assert visits["requests"][0]["status"] == "approved"
    titles = [i["title"] for i in api.get("/patient/activity", headers=me).json()["items"]]
    assert any(t.startswith("You asked for: Visit on") for t in titles)
    assert any(t.startswith("Receptionist Demo (Receptionist) approved: Visit on") for t in titles)


def test_a_taken_slot_and_too_many_requests_are_refused(api, patient):
    me = patient()
    slots = api.get("/patient/slots", headers=me).json()["slots"]
    execute("UPDATE appointment_slots SET patient_id = 'PAT-102' WHERE id = %s", (slots[0]["slot_id"],))
    assert api.post("/patient/appointments", headers=me, json={"slot_id": slots[0]["slot_id"]}).status_code == 409
    for s in slots[1:4]:
        assert api.post("/patient/appointments", headers=me, json={"slot_id": s["slot_id"]}).status_code == 200
    assert api.post("/patient/appointments", headers=me, json={"slot_id": slots[4]["slot_id"]}).status_code == 409


def test_ward_alert_waits_for_consent(api, patient):
    from backend.agents import sentinel
    from backend.services import vitals_service

    api.put("/patient/privacy", headers=patient(), json={"ai_access": False})
    vitals_service.record("PAT-101", vitals_service.reading(26, 89, 95, 125, 38.9))
    sentinel.check_once()
    alert = fetch_one("SELECT * FROM ward_alerts WHERE patient_id = 'PAT-101' AND status = 'open'")
    assert alert is not None and alert["run_id"] is None         # the alert is raised, the AI review is not
