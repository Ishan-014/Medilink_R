"""Ward, scribe, documents, handover, results and payments."""

import hashlib
import hmac
import json


import httpx
import pytest

from backend.agents import approvals, graph, scribe, sentinel
from backend.agents.chat import run_conversation
from backend.db import execute, fetch_all, fetch_one
from backend.mcp.gateway import GATEWAY, CallResult
from backend.services import billing_service, document_service, report_service, vitals_service
from backend.services.vitals_service import NORMAL, SIMULATIONS, news2, reading
from scripts import init_db
from tests.conftest import DOCTOR, RECEPTION
from tests.test_care_team import propose, review

VERY_ILL = SIMULATIONS["worse"][-1]
FAIRLY_ILL = SIMULATIONS["worse"][1]


# ------------------------------------------------------------ early warning score

@pytest.mark.parametrize("field, limits", [  # (value, points) on both sides of every edge of the chart
    ("resp_rate", [(8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2), (24, 2), (25, 3)]),
    ("spo2", [(91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0)]),
    ("systolic", [(90, 3), (91, 2), (100, 2), (101, 1), (110, 1), (111, 0), (219, 0), (220, 3)]),
    ("pulse", [(40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1), (110, 1), (111, 2), (130, 2), (131, 3)]),
    ("temperature", [(35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0), (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2)]),
    ("on_oxygen", [(False, 0), (True, 2)]),
    ("consciousness", [("A", 0), ("C", 3), ("V", 3), ("P", 3), ("U", 3)]),
])
def test_news2_points_at_every_edge(field, limits):
    for value, points in limits:
        assert news2(NORMAL | {field: value})["score"] == points, (field, value)


def test_one_very_abnormal_sign_is_enough_for_an_alert():
    assert news2(reading(25, 97, 126, 76, 36.8))["level"] == "medium"


# ------------------------------------------------------------ ward sentinel

@pytest.fixture
def started(monkeypatch):
    runs = []
    monkeypatch.setattr(graph, "start_review", lambda patient_id, goal, user, wait=False: runs.append((patient_id, goal)) or f"run{len(runs)}")
    return runs


def test_a_quiet_ward_raises_no_alert(started):
    assert sentinel.check_once() == [] and started == []
    assert sentinel.STATUS["ok"] and sentinel.STATUS["watching"] == 4


def test_getting_worse_raises_one_alert_and_starts_one_review(started):
    vitals_service.record("PAT-102", VERY_ILL)
    assert [d["action"] for d in sentinel.check_once()] == ["raised"]
    assert sentinel.check_once() == []
    assert len(started) == 1 and started[0][0] == "PAT-102"
    assert [(a["patient_id"], a["level"], a["status"]) for a in sentinel.alerts()] == [("PAT-102", "high", "open")]


def test_an_acknowledged_alert_opens_again_if_the_patient_gets_worse(started):
    vitals_service.record("PAT-102", FAIRLY_ILL)
    sentinel.check_once()
    alert = sentinel.alerts()[0]
    assert sentinel.acknowledge(alert["id"], DOCTOR) and not sentinel.acknowledge(alert["id"], DOCTOR)
    vitals_service.record("PAT-102", VERY_ILL)
    assert [d["action"] for d in sentinel.check_once()] == ["worse"]
    assert sentinel.alerts()[0]["status"] == "open" and len(started) == 2


def test_recovery_closes_the_alert(started):
    vitals_service.record("PAT-102", VERY_ILL)
    sentinel.check_once()
    vitals_service.record("PAT-102", NORMAL)
    assert [d["action"] for d in sentinel.check_once()] == ["resolved"] and sentinel.alerts() == []


def test_an_old_normal_reading_does_not_close_an_alert(started):
    vitals_service.record("PAT-102", VERY_ILL)
    sentinel.check_once()
    vitals_service.record("PAT-102", NORMAL)
    execute("UPDATE vitals SET taken_at = taken_at - interval '2 days' WHERE patient_id = 'PAT-102'")
    assert sentinel.check_once() == [] and len(sentinel.alerts()) == 1


def test_the_sentinel_says_so_when_it_cannot_see_the_ward(monkeypatch):
    monkeypatch.setattr(GATEWAY, "call", lambda *a, **k: CallResult("vitals", "get_ward_overview", {}, ok=False, error="It is down."))
    assert sentinel.check_once() == []
    assert sentinel.STATUS["ok"] is False and sentinel.STATUS["error"] == "It is down."


def test_the_review_reports_the_early_warning_score():
    vitals_service.record("PAT-102", VERY_ILL)
    run = review("PAT-102", "Early warning: NEWS2 score 14 (high). Full case review")
    assert any("Early warning score is 14" in json.dumps(e["data"]) and e["data"].get("severity") == "critical"
               for e in fetch_all("SELECT data FROM agent_events WHERE kind = 'finding'")), run


def test_only_doctors_see_the_ward(api, login):
    assert api.get("/ward", headers=login("doctor")).status_code == 200
    assert api.get("/ward", headers=login("receptionist")).status_code == 403
    assert api.get("/ward").status_code == 401


def test_simulation_is_refused_outside_demo_mode(api, login, monkeypatch):
    headers = login("doctor")
    monkeypatch.delenv("MEDILINK_DEMO_LOGIN")
    assert api.post("/ward/simulate", json={"patient_id": "PAT-102", "what": "worse"}, headers=headers).status_code == 403


# ------------------------------------------------------------ scribe

def test_scribe_writes_a_note_where_every_line_has_a_source():
    d = scribe.draft("PAT-103", scribe.SAMPLE, "doctor")
    assert all(d["note"][s] for s in scribe.SECTIONS)
    assert all(e["lines"] for s in scribe.SECTIONS for e in d["note"][s])


def test_scribe_warns_about_the_allergy_before_anything_is_saved():
    d = scribe.draft("PAT-103", scribe.SAMPLE, "doctor")
    checks = {m["drug"]: m for m in d["medicines"]}
    assert checks["amoxicillin"]["checked"] and any(i["severity"] == "major" for i in checks["amoxicillin"]["issues"])
    assert checks["paracetamol"]["issues"] == []
    assert fetch_one("SELECT count(*) AS n FROM proposals")["n"] == 0


@pytest.mark.parametrize("entry", [
    {"text": "Temperature 39.9", "lines": [1]}, {"text": "Start digoxin", "lines": [1]}, {"text": "Fever", "lines": []},
    {"text": "Fever", "lines": [99]}, {"text": "", "lines": [1]}, "Fever", {"text": "Fever", "lines": "1"},
])
def test_scribe_removes_what_was_not_said(entry):
    assert scribe.problem(entry, {1: {"text": "Your temperature is 38.4"}})


@pytest.mark.parametrize("text, found", [
    ("Start amoxicillin", ["amoxicillin"]), ("Do not take ibuprofen", []), ("Avoid aspirin", []), ("Please stop warfarin", []),
])
def test_scribe_does_not_start_a_medicine_the_doctor_forbids(text, found):
    assert scribe.medicines_to_start({"plan": [{"text": text}]}) == found


def test_a_submitted_note_waits_for_approval_and_the_bad_medicine_is_blocked(api, login):
    note = {"subjective": ["Sore throat"], "plan": ["Start amoxicillin"]}
    rows = api.post("/scribe/submit", headers=login("doctor"),
                    json={"patient_id": "PAT-103", "note": note, "medicines": ["amoxicillin"]}).json()
    assert [r["status"] for r in rows] == ["pending", "blocked"]
    assert fetch_one("SELECT count(*) AS n FROM clinical_notes WHERE note LIKE '%%Sore throat%%'")["n"] == 0
    approvals.decide(rows[0]["id"], True, "", DOCTOR)
    assert fetch_one("SELECT count(*) AS n FROM clinical_notes WHERE note LIKE '%%Sore throat%%'")["n"] == 1


def _record(api, headers, patient="PAT-103", kind="audio/webm", size=4000):
    return api.post("/scribe/transcribe", headers=headers, data={"patient_id": patient},
                    files={"audio": ("consultation", b"\x1a" * size, kind)})


def test_the_server_writes_down_speech_for_doctors_only(api, login, monkeypatch):
    heard = []
    monkeypatch.setattr(scribe, "transcribe", lambda audio, kind: heard.append((len(audio), kind)) or "Doctor: How are you?")
    doctor = login("doctor")
    assert api.get("/scribe/speech", headers=doctor).json() == {"server": False}       # no AI key in tests
    assert _record(api, doctor).status_code == 503
    monkeypatch.setenv("AI_API_KEY", "sk-test")
    assert api.get("/scribe/speech", headers=doctor).json() == {"server": True}
    r = _record(api, doctor, kind="audio/webm;codecs=opus")
    assert r.status_code == 200 and r.json() == {"text": "Doctor: How are you?"} and heard == [(4000, "audio/webm;codecs=opus")]
    assert _record(api, login("receptionist")).status_code == 403
    assert _record(api, doctor, patient="PAT-999").status_code == 404
    assert _record(api, doctor, size=10).status_code == 400
    assert len(heard) == 1


def test_speech_is_not_sent_when_the_patient_said_no_to_ai(api, login, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "sk-test")
    monkeypatch.setattr(scribe, "transcribe", lambda audio, kind: pytest.fail("the sound must not be sent"))
    from backend import consent
    consent.set_ai_access("PAT-103", False)
    assert _record(api, login("doctor")).status_code == 403


def test_only_sound_files_are_sent_on(api, login, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "sk-test")
    with pytest.raises(ValueError):
        scribe.transcribe(b"x" * 4000, "text/html")
    assert _record(api, login("doctor"), kind="text/html").status_code == 415


def test_a_failing_speech_service_is_reported_plainly(api, login, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "sk-test")
    def broken(audio, kind):
        raise RuntimeError("provider down")
    monkeypatch.setattr(scribe, "transcribe", broken)
    r = _record(api, login("doctor"))
    assert r.status_code == 502 and "did not work" in r.json()["detail"]


# ------------------------------------------------------------ documents

PAGES = ["The patient was admitted on Monday. He had chest pain.", "The ejection fraction was 45 percent. No clot was seen."]


def test_search_finds_the_right_page():
    document_service.save("7", "echo.pdf", PAGES)
    found = document_service.search("7", "What was the ejection fraction?")
    assert found[0]["page"] == 2 and "45 percent" in found[0]["quote"]
    assert document_service.search("7", "zebra") == []


def test_nobody_can_search_another_persons_file(gateway):
    document_service.save("7", "echo.pdf", PAGES)
    assert document_service.search("8", "ejection fraction") == []
    r = gateway.call("documents", "search_documents", {"query": "ejection", "owner": "7"}, "doctor", owner="8")
    assert r.ok and r.data == []                    # the gateway replaces the owner a caller asks for
    assert not gateway.call("documents", "search_documents", {"query": "ejection", "owner": "7"}, "doctor").ok


def test_models_never_see_the_owner_field(gateway):
    tools = [t for role in ("doctor", "receptionist") for t in gateway.tools(role)] + \
            [t for s in gateway.describe() for t in s["tools"]]
    assert not any("owner" in t["schema"].get("properties", {}) or "owner" in t["schema"].get("required", []) for t in tools)


def test_uploaded_file_is_answered_with_its_source(api, login):
    headers = login("doctor")
    text = "The ejection fraction was 45 percent."
    r = api.post("/chat/upload", files={"file": ("echo.txt", text.encode(), "text/plain")}, headers=headers)
    assert r.status_code == 200 and r.json()["filename"] == "echo.txt"
    answer = api.post("/chat", json={"message": "What does my document say about ejection fraction?"}, headers=headers).json()
    assert answer["sources"] == [{"filename": "echo.txt", "page": 1, "quote": text}]
    assert "45 percent" in answer["response"]


def test_a_file_without_text_is_refused(api, login):
    r = api.post("/chat/upload", files={"file": ("empty.txt", b"  ", "text/plain")}, headers=login("doctor"))
    assert r.status_code == 400


def test_no_match_is_said_plainly():
    answer = run_conversation("What does my document say about zebras?", None, DOCTOR | {"user_id": "none"})
    assert "nothing" in answer["response"] and answer["sources"] == []


# ------------------------------------------------------------ handover and results

def test_handover_lists_the_sickest_patient_first(started):
    vitals_service.record("PAT-104", VERY_ILL)
    sentinel.check_once()
    propose("update_patient_medications", "PAT-001", medications="Paracetamol")
    h = report_service.handover(12)
    assert h["vitals_available"] and h["patients"][0]["patient_id"] == "PAT-104"
    assert h["patients"][0]["alerts"] and any(p["waiting"] or p["blocked"] for p in h["patients"])


def test_the_fixed_test_passes_completely():
    result = report_service.benchmark()
    assert [c["name"] for c in result["cases"] if not c["right"]] == []
    assert report_service.numbers()["benchmark"]["total"] == result["total"]


# ------------------------------------------------------------ payments

ORDER = {"id": "order_T1", "amount": 50000, "currency": "INR"}


@pytest.fixture
def razorpay(monkeypatch):
    """Test keys, and a stand-in for Razorpay's servers."""
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_abc")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "shh")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "hook")
    seen = {"sent": [], "order": dict(ORDER), "down": False, "payment": {
        "id": "pay_1", "order_id": "order_T1", "amount": 50000, "currency": "INR", "status": "captured"}}

    def request(method, url, auth=None, json=None, timeout=None):
        if seen["down"]:
            raise httpx.ConnectError("down")
        seen["sent"].append((method, url, json))
        if url.endswith("/capture"):
            seen["payment"]["status"] = "captured"
        return httpx.Response(200, json=seen["order"] if url.endswith("/orders") else seen["payment"])

    monkeypatch.setattr(billing_service.httpx, "request", request)
    return seen


@pytest.fixture
def simulator(monkeypatch):
    for k in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET"):
        monkeypatch.setenv(k, "")
    monkeypatch.setenv("MEDILINK_DEMO_PAYMENTS", "1")


def invoice():
    return billing_service.create_invoice("PAT-102", "Visit", 500, "test")["invoice_id"]


def sign(message: str, secret: str = "shh") -> str:
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def finish(payment="pay_1", order="order_T1", signature=None):
    return billing_service.finish_payment(order, payment, signature or sign(f"{order}|{payment}"), "test")


def status(i):
    return billing_service.get_invoice(i)["status"]


def test_a_good_razorpay_payment_marks_the_invoice_paid(razorpay):
    i = invoice()
    start = billing_service.start_payment(i)
    assert start["amount_paise"] == 50000 and start["key_id"] == "rzp_test_abc" and "shh" not in json.dumps(start)
    assert finish()["status"] == "paid" and finish()["status"] == "paid"        # twice is harmless
    assert fetch_one("SELECT count(*) AS n FROM audit_log WHERE action = 'payment.paid'")["n"] == 1


def test_no_patient_data_is_sent_to_razorpay(razorpay):
    billing_service.start_payment(invoice())
    sent = json.dumps(razorpay["sent"])
    assert "PAT-" not in sent and "Visit" not in sent


def test_the_same_order_is_used_again(razorpay):
    i = invoice()
    assert billing_service.start_payment(i)["order_id"] == billing_service.start_payment(i)["order_id"]
    assert len(razorpay["sent"]) == 1


def test_live_keys_are_refused(razorpay, monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_abc")
    with pytest.raises(billing_service.PaymentError, match="test keys"):
        billing_service.start_payment(invoice())
    assert razorpay["sent"] == []


def test_a_forged_signature_is_refused(razorpay):
    i = invoice()
    billing_service.start_payment(i)
    for bad in ("0" * 64, "é", sign("order_T1|pay_1", "wrong")):
        with pytest.raises(billing_service.PaymentError):
            finish(signature=bad)
    assert status(i) == "unpaid"


@pytest.mark.parametrize("change", [{"amount": 100}, {"order_id": "order_X"}, {"currency": "USD"}, {"status": "failed"}])
def test_razorpays_own_record_must_agree(razorpay, change):
    i = invoice()
    billing_service.start_payment(i)
    razorpay["payment"] |= change
    with pytest.raises(billing_service.PaymentError):
        finish()
    assert status(i) == "unpaid"


def test_an_authorized_payment_is_captured(razorpay):
    i = invoice()
    billing_service.start_payment(i)
    razorpay["payment"]["status"] = "authorized"
    assert finish()["status"] == "paid"
    assert razorpay["sent"][-1][2] == {"amount": 50000, "currency": "INR"}


def test_razorpay_being_down_does_not_mark_anything_paid(razorpay):
    i = invoice()
    billing_service.start_payment(i)
    razorpay["down"] = True
    with pytest.raises(billing_service.PaymentError, match="reached"):
        finish()
    assert status(i) == "unpaid"


def event(payment_id="pay_1", amount=50000):
    return json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": payment_id, "order_id": "order_T1", "amount": amount, "currency": "INR"}}}})


def test_webhook_needs_the_right_signature(razorpay, api):
    i = invoice()
    billing_service.start_payment(i)
    assert api.post("/billing/webhook", content=event(), headers={"X-Razorpay-Signature": "bad"}).status_code == 400
    assert status(i) == "unpaid"
    for _ in range(2):                              # Razorpay may call more than once
        r = api.post("/billing/webhook", content=event(), headers={"X-Razorpay-Signature": sign(event(), "hook")})
        assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert status(i) == "paid"


def test_webhook_with_another_amount_changes_nothing(razorpay):
    i = invoice()
    billing_service.start_payment(i)
    assert billing_service.webhook(event(amount=1).encode(), sign(event(amount=1), "hook")) == "ignored"
    assert status(i) == "unpaid"


def test_a_second_payment_for_the_same_invoice_is_marked_extra(razorpay):
    i = invoice()
    billing_service.start_payment(i)
    execute("UPDATE invoices SET status = 'void' WHERE id = %s", (i,))          # cancelled while the person was paying
    finish()
    assert status(i) == "void" and billing_service.get_invoice(i)["extra_payments"] == 1


def test_simulator_can_succeed_and_fail(simulator):
    i = invoice()
    order = billing_service.start_payment(i)
    assert order["provider"] == "simulator" and order["order_id"].startswith("sim_")
    assert billing_service.simulate_payment(order["order_id"], False, "test")["status"] == "unpaid"
    order = billing_service.start_payment(i)
    assert billing_service.simulate_payment(order["order_id"], True, "test")["status"] == "paid"


def test_the_simulator_is_off_when_razorpay_keys_exist(razorpay):
    i = invoice()
    order = billing_service.start_payment(i)
    with pytest.raises(billing_service.PaymentError, match="off"):
        billing_service.simulate_payment(order["order_id"], True, "test")


def test_without_keys_or_demo_mode_nothing_can_be_paid(simulator, monkeypatch):
    monkeypatch.setenv("MEDILINK_DEMO_PAYMENTS", "0")
    with pytest.raises(billing_service.PaymentError, match="not set up"):
        billing_service.start_payment(invoice())


@pytest.mark.parametrize("amount", [0, -5, 0.5, 100001, "x", float("nan")])
def test_bad_amounts_are_refused(amount):
    with pytest.raises(ValueError):
        billing_service.create_invoice("PAT-102", "Visit", amount, "test")


def test_billing_is_for_the_reception(api, login, simulator):
    doctor, desk = login("doctor"), login("receptionist")
    assert api.get("/billing", headers=doctor).status_code == 403 and api.get("/billing").status_code == 401
    b = api.get("/billing", headers=desk).json()
    assert b["mode"] == "simulator" and b["owed_inr"] == 1350
    i = b["invoices"][0]["invoice_id"]
    order = api.post(f"/billing/invoices/{i}/pay", headers=desk).json()
    paid = api.post("/billing/simulate", json={"order_id": order["order_id"], "succeed": True}, headers=desk)
    assert paid.json()["status"] == "paid"
    assert api.post(f"/billing/invoices/{i}/pay", headers=desk).status_code == 409
    assert api.post(f"/billing/invoices/{i}/void", headers=desk).status_code == 409


def test_agents_cannot_take_money(gateway):
    tools = {t["name"] for s in gateway.describe() if s["name"] == "billing" for t in s["tools"]}
    assert tools == {"list_invoices", "get_balance", "create_invoice"}


def test_an_agent_can_propose_an_invoice_and_reception_approves_it():
    row = propose("create_invoice", "PAT-102", description="Blood test", amount_inr=300)
    assert row["status"] == "pending"
    assert approvals.decide(row["id"], True, "", RECEPTION)["status"] == "approved"
    made = billing_service.list_invoices("PAT-102")[0]
    assert made["amount_inr"] == 300 and made["created_by"] == RECEPTION["email"]
    assert propose("create_invoice", "PAT-102", description="Blood test", amount_inr=-1)["status"] == "blocked"


def test_an_approved_booking_makes_an_invoice():
    slot = GATEWAY.call("scheduling", "find_slots", {}, "doctor").data[0]["slot_id"]
    row = propose("book_appointment", "PAT-102", slot_id=slot, reason="Follow-up")
    approvals.decide(row["id"], True, "", RECEPTION)
    made = billing_service.list_invoices("PAT-102")[0]
    assert made["status"] == "unpaid" and made["amount_inr"] == 500 and made["description"].startswith("Visit with")


def test_the_same_change_waits_only_once():
    one, two = (propose("create_invoice", "PAT-102", description="Blood test", amount_inr=300) for _ in range(2))
    states = {r["id"]: r["status"] for r in fetch_all("SELECT id, status FROM proposals")}
    assert states == {one["id"]: "stale", two["id"]: "pending"}


def test_safe_medicines_from_one_consultation_are_one_change():
    rows = scribe.submit("PAT-103", {s: ["x"] for s in scribe.SECTIONS}, ["paracetamol", "amoxicillin", "cetirizine"], DOCTOR)
    assert [(r["status"], r["title"]) for r in rows[1:]] == [
        ("pending", "Add paracetamol and cetirizine to the medicines"), ("blocked", "Add amoxicillin to the medicines")]


def test_document_tools_work_in_the_mcp_explorer(api, login):
    r = api.post("/mcp/call", json={"server": "documents", "tool": "list_documents", "arguments": {}}, headers=login("doctor"))
    assert r.json()["ok"] and r.json()["data"] == []


def test_a_demo_start_gives_fresh_readings_only_when_they_are_old():
    count = lambda: fetch_one("SELECT count(*) AS n FROM vitals")["n"]
    init_db.add_demo()
    assert count() == 24
    execute("UPDATE vitals SET taken_at = taken_at - interval '1 day'")
    init_db.add_demo()
    assert count() == 48 and not any(p["stale"] for p in vitals_service.ward())
