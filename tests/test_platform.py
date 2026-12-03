"""MCP gateway, safety rules, privacy and the HTTP API."""

import asyncio
import json
import os
import sys

import pytest

from backend.agents import ai
from backend.agents.chat import run_conversation
from backend.services import safety_service
from tests.conftest import DOCTOR, ROOT, RECEPTION
from tests.test_care_team import fake_ai, function_call, propose

CLINICAL = ("allergies", "conditions", "medications", "lab_summary", "diagnosis_summary", "blood_group")


# ------------------------------------------------------------ MCP

def test_seven_servers_run_and_tools_are_discovered(gateway):
    servers = {s["name"]: s for s in gateway.describe()}
    assert set(servers) == {"ehr", "safety", "scheduling", "vitals", "documents", "billing", "reports"}
    assert all(s["online"] for s in servers.values())
    assert sum(len(s["tools"]) for s in servers.values()) == 38


def test_a_write_needs_approval_whatever_the_role(gateway):
    for role in ("doctor", "receptionist", "system"):
        r = gateway.call("ehr", "update_patient_allergies", {"patient_id": "PAT-001", "allergies": "None"}, role)
        assert not r.ok and "approves" in r.error


def test_every_tool_that_writes_is_marked(gateway):
    writes = {t["name"] for s in gateway.describe() for t in s["tools"] if not t["read_only"]}
    assert writes == set(ai.PROPOSALS)


def test_receptionist_tools_return_no_clinical_data(gateway):
    for t in gateway.tools("receptionist"):
        arguments = {"query": "Aarav"} if t["name"] == "search_directory" else {"slot_id": 1} if t["name"] == "get_slot" \
            else {"query": "fever"} if t["name"] == "search_documents"             else {} if t["name"] == "find_slots" or t["server"] == "documents" else {"patient_id": "PAT-001"}
        r = gateway.call(t["server"], t["name"], arguments, "receptionist", owner="nobody")
        assert r.ok, (t["name"], r.error)
        assert not any(f in json.dumps(r.data) for f in CLINICAL)
    assert not gateway.call("ehr", "get_patient", {"patient_id": "PAT-001"}, "receptionist").ok


def test_a_stopped_server_is_restarted(gateway):
    gateway.restart("safety")
    assert gateway.call("safety", "find_care_gaps", {"patient_id": "PAT-102"}, "doctor").ok


def test_any_mcp_client_can_use_a_server():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def ask():
        params = StdioServerParameters(command=sys.executable, args=["-m", "backend.mcp.server", "safety"], cwd=str(ROOT),
                                       env=dict(os.environ))
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            rules = await session.read_resource("medilink://safety/rules")
            prompt = await session.get_prompt("medication_review", {"patient_id": "PAT-101"})
            return json.loads(rules.contents[0].text), prompt.messages[0].content.text

    rules, prompt = asyncio.run(ask())
    assert "warfarin" in rules["medicines"] and "PAT-101" in prompt


# ------------------------------------------------------------ safety rules

@pytest.mark.parametrize("drugs, allergies, conditions, expected", [
    (["ibuprofen"], "Aspirin", "", "allergy"),
    (["amoxicillin"], "Penicillin (rash)", "", "allergy"),
    (["co-trimoxazole"], "Sulfa drugs", "", "allergy"),
    (["metformin"], "Metformin", "", "allergy"),
    (["ibuprofen"], "", "Heart failure", "condition"),
    (["apixaban", "naproxen"], "", "", "interaction"),
    (["paracetamol", "warfarin"], "None", "", None),
])
def test_safety_rules(drugs, allergies, conditions, expected):
    found = safety_service.problems(drugs, allergies, conditions, {})
    assert [i["kind"] for i in found] == ([expected] if expected else [])


def test_medicine_names_match_whole_words_only():
    assert safety_service.find_drugs("Aspirinol, warfarin 5mg") == ["warfarin"]


# ------------------------------------------------------------ HTTP and privacy

def test_receptionist_never_sees_clinical_fields(api, login):
    h = login("receptionist")
    one = api.get("/receptionist/patient/PAT-101", headers=h).json()
    many = api.get("/receptionist/patients", headers=h).json()["patients"]
    assert one["name"] == "Meera Nair" and len(many) == 7
    for row in [one, *many]:
        assert not set(CLINICAL) & set(row)


@pytest.mark.parametrize("path", ["/doctor/patients", "/doctor/patient/PAT-001", "/agents/runs", "/audit", "/mcp/servers"])
def test_doctor_pages_are_closed_to_others(api, login, path):
    assert api.get(path, headers=login("receptionist")).status_code == 403
    assert api.get(path).status_code in (401, 403)
    assert api.get(path, headers=login("doctor")).status_code == 200


def test_unfinished_login_token_is_refused(api):
    from backend.auth.credentials import issue_stage_token
    from backend.auth.models import LoginStage
    token = issue_stage_token("1", LoginStage.STAGE3_FACIAL, "n")
    assert api.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_password_only_login_is_off_unless_switched_on(api, monkeypatch):
    monkeypatch.setenv("MEDILINK_DEMO_LOGIN", "0")
    r = api.post("/login", json={"email": "doctor@medilink.demo", "password": "doctor123"})
    assert r.status_code == 403 and api.get("/login/options").json() == {"demo_login": False}


def test_review_streams_to_the_end(api, login):
    h = login("doctor")
    run = api.post("/agents/runs", json={"patient_id": "pat-101", "goal": "Full case review"}, headers=h).json()["run_id"]
    lines = [json.loads(line) for line in api.get(f"/agents/runs/{run}/stream", headers=h).text.splitlines()]
    assert lines[-1]["kind"] == "end" and lines[-1]["status"] == "done"
    assert {"coordinator", "records", "safety", "care_gaps", "scheduling", "verifier", "planner", "gate", "summarizer"} \
        <= {e.get("agent") for e in lines}
    assert api.post("/agents/runs", json={"patient_id": "PAT-999", "goal": "Review"}, headers=h).status_code == 404


def test_decision_over_http(api, login):
    p = propose("add_clinical_note", note="Hello")
    url = f"/proposals/{p['id']}/decide"
    assert api.post(url, json={"approve": True}, headers=login("receptionist")).status_code == 403
    assert api.post(url, json={"approve": True}, headers=login("doctor")).json()["status"] == "approved"
    assert api.post(url, json={"approve": True}, headers=login("doctor")).status_code == 409


def test_explorer_cannot_change_data(api, login):
    r = api.post("/mcp/call", headers=login("doctor"), json={
        "server": "ehr", "tool": "update_patient_allergies", "arguments": {"patient_id": "PAT-001", "allergies": "x"}}).json()
    assert not r["ok"]


# ------------------------------------------------------------ chat

@pytest.mark.parametrize("message, user, expected", [
    ("What medicines does Meera take?", DOCTOR, "Warfarin"),
    ("What allergies does PAT-001 have?", DOCTOR, "Penicillin"),
    ("What medicines does PAT-101 take?", RECEPTION, "doctors only"),
    ("Who is the doctor of PAT-101?", RECEPTION, "Dr. Kavya Menon"),
    ("Show PAT-999", DOCTOR, "no patient"),
    ("hello", DOCTOR, "offline mode"),
])
def test_chat_without_a_key(message, user, expected):
    answer = run_conversation(message, [], user)
    assert expected in answer["response"] and answer["mode"] == "offline"


def test_chat_with_a_model_can_propose_but_not_change(monkeypatch):
    from types import SimpleNamespace

    from backend.services.patient_service import get_patient
    seen = {}

    def answer(input, tools, **_):
        seen["tools"] = {t["name"] for t in tools}
        if len(input) == 1:
            return SimpleNamespace(output=[function_call("propose_change", patient_id="PAT-001", title="Add nuts", reason="asked",
                                                         tool="update_patient_allergies", allergies="Penicillin; Nuts")])
        return SimpleNamespace(output=[], output_text=input[-1]["output"])

    fake_ai(monkeypatch, answer)
    result = run_conversation("Add a nut allergy to PAT-001", [], DOCTOR)
    assert '"pending"' in result["response"] and get_patient("PAT-001")["allergies"] == "Penicillin"
    assert not any("update" in t for t in seen["tools"])
    refused = run_conversation("Add a nut allergy to PAT-001", [], RECEPTION)
    assert "cannot be proposed" in refused["response"] and "ehr__get_patient" not in seen["tools"]


def test_database_connections_are_used_again_and_replaced_when_lost():
    from backend import db

    with db.connect() as first:
        pass
    with db.connect() as again:
        assert again is first
        with db.connect() as other:         # two at once never share one
            assert other is not again
    first.close()                           # as if the database was restarted
    assert db.fetch_one("SELECT 1 AS n") == {"n": 1}
    with pytest.raises(ZeroDivisionError), db.connect() as broken:
        1 / 0
    assert broken.closed
