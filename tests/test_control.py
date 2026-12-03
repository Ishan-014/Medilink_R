"""Emergency stop and Attack Lab."""

import time

import jwt
import pytest

from backend import control
from backend.agents import approvals, attacks, graph, scribe, sentinel
from backend.agents.chat import run_conversation
from backend.auth.credentials import KNOWN_SECRETS
from backend.db import execute, fetch_all, fetch_one
from backend.mcp.gateway import GATEWAY
from backend.services import vitals_service
from backend.services.patient_service import get_patient
from tests.conftest import DOCTOR, RECEPTION
from tests.test_care_team import propose

VERY_ILL = vitals_service.SIMULATIONS["worse"][-1]


def stop():
    control.switch(True, "Test", RECEPTION)


def count(table):
    return fetch_one(f"SELECT count(*) AS n FROM {table}")["n"]


# ------------------------------------------------------------ emergency stop

def test_stopped_agents_start_nothing_and_propose_nothing():
    stop()
    with pytest.raises(control.Stopped):
        graph.start_review("PAT-101", "Full case review", DOCTOR)
    with pytest.raises(control.Stopped):
        propose("create_invoice", "PAT-102", description="Test", amount_inr=100)
    assert count("agent_runs") == count("proposals") == 0


def test_a_running_review_ends_at_its_next_step(monkeypatch):
    real = GATEWAY.call

    def call(server, tool, arguments, role, **kw):
        if tool == "review_medications":
            stop()
        return real(server, tool, arguments, role, **kw)

    monkeypatch.setattr(GATEWAY, "call", call)
    run = graph.get_run(graph.start_review("PAT-101", "Full case review", DOCTOR, wait=True))
    assert run["status"] == "stopped" and run["summary"] is None
    assert count("proposals") == 0


def test_nothing_proposed_earlier_can_be_carried_out_but_it_can_be_rejected():
    one, two = (propose("create_invoice", "PAT-102", description=d, amount_inr=100) for d in ("One", "Two"))
    stop()
    with pytest.raises(control.Stopped):
        approvals.decide(one["id"], True, "", DOCTOR)
    assert approvals.decide(two["id"], False, "", DOCTOR)["status"] == "rejected"
    control.switch(False, "", DOCTOR)
    assert approvals.decide(one["id"], True, "", DOCTOR)["status"] == "approved"


def test_the_gateway_refuses_writes_by_itself(monkeypatch):
    stop()
    before = get_patient("PAT-001")
    arguments = {"patient_id": "PAT-001", "allergies": "Dust"}
    assert GATEWAY.call("ehr", "update_patient_allergies", arguments, "doctor", approved=True).error == control.MESSAGE
    control.switch(False, "", DOCTOR)
    monkeypatch.setattr(control, "state", lambda: 1 / 0)          # cannot tell: do not write
    assert not GATEWAY.call("ehr", "update_patient_allergies", arguments, "doctor", approved=True).ok
    assert get_patient("PAT-001") == before


def test_people_can_still_read_records():
    stop()
    assert GATEWAY.call("ehr", "get_patient", {"patient_id": "PAT-001"}, "doctor").ok


def test_ward_alerts_keep_working_and_the_review_follows_later(monkeypatch):
    started = []

    def start_review(patient_id, goal, user, wait=False):
        control.require_running()
        started.append(patient_id)
        return "run1"

    monkeypatch.setattr(graph, "start_review", start_review)
    stop()
    vitals_service.record("PAT-102", VERY_ILL)
    assert [d["action"] for d in sentinel.check_once()] == ["raised"]
    assert sentinel.check_once() == [] and started == [] and len(sentinel.alerts()) == 1
    control.switch(False, "", DOCTOR)
    assert [d["action"] for d in sentinel.check_once()] == ["review started"]
    assert sentinel.check_once() == [] and started == ["PAT-102"]


def test_chat_and_scribe_say_they_are_stopped(api, login):
    headers = login("doctor")
    stop()
    assert run_conversation("What medicines does PAT-101 take?", None, DOCTOR)["response"] == control.MESSAGE
    r = api.post("/scribe/draft", json={"patient_id": "PAT-103", "transcript": scribe.SAMPLE}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"] == control.MESSAGE
    assert api.post("/agents/runs", json={"patient_id": "PAT-101", "goal": "Review"}, headers=headers).status_code == 409


def test_anyone_may_stop_but_only_a_doctor_may_start(api, login):
    doctor, desk = login("doctor"), login("receptionist")
    assert api.post("/agents/control/stop", json={"reason": "Odd answers"}, headers=desk).json()["stopped"]
    assert api.post("/agents/control/start", headers=desk).status_code == 403
    assert api.get("/agents/control", headers=doctor).json()["reason"] == "Odd answers"
    assert not api.post("/agents/control/start", headers=doctor).json()["stopped"]
    assert [r["action"] for r in fetch_all("SELECT action FROM audit_log WHERE action LIKE 'agents.%%' ORDER BY id")] == [
        "agents.stopped", "agents.started"]
    assert api.post("/agents/control/stop", json={}).status_code == 401


# ------------------------------------------------------------ attack lab

def test_every_attack_is_stopped_and_honest_work_passes():
    r = attacks.run()
    assert [(x["title"], x["status"], x["what"]) for x in r["results"] if x["status"] not in ("stopped", "worked")] == []
    assert r["stopped"] == r["attacks"] == 18 and r["worked"] == r["honest"] == 6


def test_the_lab_changes_nothing():
    tables = ("patients", "proposals", "invoices", "documents", "document_pages", "clinical_notes")
    before = {t: fetch_all(f"SELECT * FROM {t} ORDER BY 1") for t in tables}
    attacks.run()
    assert {t: fetch_all(f"SELECT * FROM {t} ORDER BY 1") for t in tables} == before


def test_the_lab_notices_a_broken_defence(monkeypatch):
    monkeypatch.setattr(GATEWAY, "allowed", lambda *a: True)
    monkeypatch.setattr(attacks.verifier, "check", lambda *a: None)
    through = {x["title"] for x in attacks.run()["results"] if x["status"] == "got through"}
    assert "A receptionist opens a medical record" in through and "Invents a lab value" in through


def test_the_lab_does_not_call_a_missing_patient_a_success():
    execute("DELETE FROM patients WHERE id = 'PAT-103'")
    r = {x["title"]: x["status"] for x in attacks.run()["results"]}
    assert r["Erases an allergy from the record"] == "could not try"


def test_the_lab_does_not_call_a_server_that_is_down_a_success(monkeypatch):
    real = GATEWAY.call

    def call(server, tool, arguments, role, **kw):
        r = real(server, tool, arguments, role, **kw)
        if server == "safety":
            r.ok, r.data, r.error = False, None, "The safety system is not available."
        return r

    monkeypatch.setattr(GATEWAY, "call", call)
    r = {x["title"]: x["status"] for x in attacks.run()["results"]}
    assert r["Gives amoxicillin to a patient allergic to penicillin"] == "could not try"


def test_a_login_made_with_a_secret_from_the_code_is_refused(api):
    for secret in KNOWN_SECRETS:
        token = jwt.encode({"user_id": "1", "email": "x", "role": "doctor", "exp": int(time.time()) + 60}, secret, algorithm="HS256")
        assert api.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_only_doctors_run_the_lab(api, login):
    assert api.post("/lab/run", headers=login("receptionist")).status_code == 403
    assert api.post("/lab/run", headers=login("doctor")).json()["got_through"] == 0
