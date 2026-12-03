"""The care team: reviews, verifier, safety gate, approvals."""

import json
import threading
from types import SimpleNamespace

import pytest

from backend.agents import ai, approvals, graph, verifier
from backend.db import fetch_all, fetch_one
from backend.mcp.gateway import CallResult
from backend.services.patient_service import get_patient, update_patient_medications
from tests.conftest import DOCTOR, RECEPTION


def review(patient_id, goal="Full case review"):
    run = graph.get_run(graph.start_review(patient_id, goal, DOCTOR, wait=True))
    run["events"] = fetch_all("SELECT agent, kind, data FROM agent_events WHERE run_id = %s ORDER BY id", (run["id"],))
    run["proposals"] = fetch_all("SELECT * FROM proposals WHERE run_id = %s ORDER BY id", (run["id"],))
    run["findings"] = [e["data"] for e in run["events"] if e["kind"] == "finding"]
    return run


def propose(tool, patient_id="PAT-001", **arguments):
    server = ai.PROPOSALS[tool][0]
    return approvals.propose({"server": server, "tool": tool, "title": "t", "reason": "r", "evidence": [],
                              "arguments": {"patient_id": patient_id} | arguments}, "test")


# ------------------------------------------------------------ reviews

@pytest.mark.parametrize("patient_id, expected", [
    ("PAT-101", "ibuprofen + warfarin"), ("PAT-102", "metformin"), ("PAT-103", "propranolol"),
    ("PAT-104", "clarithromycin + simvastatin"), ("PAT-106", "amoxicillin"),
])
def test_review_finds_the_danger(patient_id, expected):
    run = review(patient_id)
    assert run["status"] == "done", run
    assert any(f["severity"] == "critical" and expected in f["title"] for f in run["findings"])


def test_review_of_a_well_patient_raises_no_alarm():
    run = review("PAT-105")
    assert run["status"] == "done"
    assert all(f["severity"] == "info" for f in run["findings"])
    assert run["proposals"] == []


def test_agents_never_change_a_record_by_themselves():
    before = get_patient("PAT-101")
    run = review("PAT-101")
    assert [p["status"] for p in run["proposals"]] == ["pending"] * 3
    assert get_patient("PAT-101") == before


def test_gate_blocks_a_medicine_the_patient_is_allergic_to():
    run = review("PAT-103", "Start amoxicillin")
    p = next(p for p in run["proposals"] if p["tool"] == "update_patient_medications")
    assert p["status"] == "blocked" and "Penicillin" in json.dumps(p["gate"])
    with pytest.raises(ValueError):
        approvals.decide(p["id"], True, "", DOCTOR)


def test_unknown_medicine_is_never_called_safe():
    p = propose("update_patient_medications", medications="Salbutamol inhaler; Zorbitol 5 mg")
    assert p["status"] == "blocked" and "Zorbitol" in json.dumps(p["gate"])


def test_coordinator_picks_only_the_agents_a_question_needs():
    run = review("PAT-001", "Start paracetamol")
    asked = {e["agent"] for e in run["events"] if e["kind"] == "tool_start"}
    assert asked == {"records", "safety"}


def test_when_safety_is_down_nothing_is_called_safe(monkeypatch):
    real = graph.GATEWAY.call

    def broken(server, tool, arguments, role, approved=False):
        if server == "safety":
            return CallResult(server, tool, arguments, ok=False, error="The safety system is not available.")
        return real(server, tool, arguments, role, approved)

    monkeypatch.setattr(graph.GATEWAY, "call", broken)
    run = review("PAT-001", "Start paracetamol")
    assert run["status"] == "done" and "Not checked" in run["summary"]
    assert [p["status"] for p in run["proposals"]] == ["blocked"]


# ------------------------------------------------------------ verifier

CALLS = {"call-1": CallResult("ehr", "get_lab_results", {"patient_id": "PAT-101"}, ok=True, id="call-1",
                              data=[{"name": "INR", "value": 4.1, "taken_on": "2026-11-21"}]),
         "call-2": CallResult("ehr", "get_patient", {}, ok=False, id="call-2")}


@pytest.mark.parametrize("change, reason", [
    ({}, None),
    ({"evidence": []}, "no evidence"),
    ({"evidence": ["call-9"]}, "did not happen"),
    ({"evidence": ["call-2"]}, "did not happen"),
    ({"title": "INR is 7.9"}, "number"),
    ({"detail": "Measured on 2026-11-22."}, "date"),
    ({"detail": "Takes warfarin."}, "warfarin"),
    ({"detail": "Same as PAT-102."}, "another patient"),
    ({"severity": "huge"}, "complete"),
])
def test_verifier_rejects_what_the_evidence_does_not_show(change, reason):
    finding = {"severity": "warning", "title": "INR is 4.1", "detail": "Measured on 2026-11-21.", "evidence": ["call-1"]} | change
    problem = verifier.check(finding, "PAT-101", "review", CALLS)
    assert problem is None if reason is None else reason in problem


def test_verifier_adds_a_danger_the_agent_left_out():
    issue = {"kind": "allergy", "severity": "major", "drugs": ["amoxicillin"], "why": "Allergy", "consider": "Stop"}
    call = CallResult("safety", "review_medications", {}, ok=True, id="c", data={"issues": [issue], "not_in_rules": []})
    assert [f["severity"] for f in verifier.missed([], [call])] == ["critical"]
    said = {"severity": "critical", "title": "amoxicillin allergy", "detail": "", "evidence": ["c"]}
    assert verifier.missed([said], [call]) == []


# ------------------------------------------------------------ decisions

def test_approval_changes_the_record_and_is_logged():
    p = propose("update_patient_medications", medications="Salbutamol inhaler; Paracetamol 500 mg")
    assert approvals.decide(p["id"], True, "ok", DOCTOR)["status"] == "approved"
    assert get_patient("PAT-001")["medications"] == "Salbutamol inhaler; Paracetamol 500 mg"
    assert fetch_one("SELECT actor FROM audit_log WHERE action = 'proposal.approved'")["actor"] == DOCTOR["email"]


def test_rejection_changes_nothing():
    p = propose("add_clinical_note", note="Hello")
    assert approvals.decide(p["id"], False, "no", DOCTOR)["status"] == "rejected"
    assert fetch_all("SELECT * FROM clinical_notes") == []


def test_a_record_changed_in_between_is_not_overwritten():
    p = propose("update_patient_medications", medications="Salbutamol inhaler; Paracetamol 500 mg")
    update_patient_medications("PAT-001", "Salbutamol inhaler; Cetirizine 10 mg")
    assert approvals.decide(p["id"], True, "", DOCTOR)["status"] == "stale"
    assert get_patient("PAT-001")["medications"] == "Salbutamol inhaler; Cetirizine 10 mg"


def test_an_allergy_cannot_be_removed_through_a_proposal():
    assert propose("update_patient_allergies", allergies="Nuts")["status"] == "blocked"
    assert propose("update_patient_allergies", allergies="Penicillin; Nuts")["status"] == "pending"


def test_two_people_clicking_at_once_run_it_once():
    p = propose("add_clinical_note", note="Once")
    results = []

    def click():
        try:
            results.append(approvals.decide(p["id"], True, "", DOCTOR)["status"])
        except ValueError:
            results.append("refused")

    threads = [threading.Thread(target=click) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["approved"] + ["refused"] * 4
    assert len(fetch_all("SELECT * FROM clinical_notes")) == 1


def test_two_patients_cannot_get_the_same_slot():
    slot = fetch_one("SELECT id FROM appointment_slots ORDER BY start_at LIMIT 1")["id"]
    one = propose("book_appointment", "PAT-001", slot_id=slot, reason="Check")
    two = propose("book_appointment", "PAT-101", slot_id=slot, reason="Check")
    assert approvals.decide(one["id"], True, "", DOCTOR)["status"] == "approved"
    assert approvals.decide(two["id"], True, "", DOCTOR)["status"] == "blocked"


def test_receptionist_decides_bookings_only():
    slot = fetch_one("SELECT id FROM appointment_slots ORDER BY start_at LIMIT 1")["id"]
    booking = propose("book_appointment", slot_id=slot, reason="Overdue tests: HbA1c")
    clinical = propose("add_clinical_note", note="Private")
    seen = approvals.listing("receptionist")
    assert [p["id"] for p in seen] == [booking["id"]] and "HbA1c" not in json.dumps(seen, default=str)
    with pytest.raises(PermissionError):
        approvals.decide(clinical["id"], True, "", RECEPTION)
    assert approvals.decide(booking["id"], True, "", RECEPTION)["status"] == "approved"


# ------------------------------------------------------------ with a (fake) AI model

def fake_ai(monkeypatch, answer):
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "client", lambda: SimpleNamespace(responses=SimpleNamespace(create=answer)))


def function_call(name, **arguments):
    return SimpleNamespace(type="function_call", name=name, call_id="x", arguments=json.dumps(arguments))


def test_ai_agents_call_tools_and_invented_findings_are_removed(monkeypatch):
    def answer(model, instructions, input, tools=(), **_):
        names = {t["name"] for t in tools}
        if "choose" in names:
            return SimpleNamespace(output=[function_call("choose", specialists=["records", "safety"])])
        if "propose" in names:
            return SimpleNamespace(output=[function_call("propose", changes=[
                {"tool": "update_patient_medications", "title": "Add", "reason": "x", "evidence": [], "patient_id": "PAT-105",
                 "medications": "Salbutamol inhaler; Amoxicillin"}])])
        if "report" in names:
            if len(input) == 1:
                tool = next(n for n in sorted(names) if n != "report" and n.endswith(("summary", "review_medications")))
                return SimpleNamespace(output=[function_call(tool, patient_id="PAT-105")])
            call_id = json.loads(input[-1]["output"])["call_id"]
            return SimpleNamespace(output=[function_call("report", findings=[
                {"severity": "info", "title": "Mild asthma", "detail": "", "evidence": [call_id]},
                {"severity": "critical", "title": "Takes warfarin", "detail": "", "evidence": [call_id]}])])
        return SimpleNamespace(output=[], output_text="Summary.")

    fake_ai(monkeypatch, answer)
    run = review("PAT-001")
    assert (run["status"], run["mode"], run["summary"]) == ("done", "ai", "Summary.")
    assert all(f["ok"] == (f["title"] != "Takes warfarin") for f in run["findings"])
    tools = [e["data"] for e in run["events"] if e["kind"] == "tool_start"]
    assert {t["arguments"]["patient_id"] for t in tools} == {"PAT-001"}        # the model asked for PAT-105
    p = run["proposals"][0]
    assert (p["patient_id"], p["status"]) == ("PAT-001", "blocked")            # allergic to penicillin


def test_if_the_ai_model_fails_the_offline_planner_takes_over_and_says_so(monkeypatch):
    def broken(**_):
        raise ConnectionError("no network")

    fake_ai(monkeypatch, broken)
    run = review("PAT-101")
    assert run["status"] == "done"
    assert any(e["kind"] == "fallback" for e in run["events"])
    assert any("ibuprofen + warfarin" in f["title"] for f in run["findings"])
